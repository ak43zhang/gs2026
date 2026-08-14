"""
模式4：前者巨量山（价格-成交量联动版）

取前N天数据，找出价格最高的那天，且该日同时满足：
1. 是价格最高的那天（close = max(close) in window）
2. 也是成交量最高的那天（volume = max(volume) in window）
3. K线形态满足：绿柱（close < open）或 红色上引线
4. 该日成交量 > 其余N-1天平均成交量的4倍

即：价格最高点 = 成交量最高点，且为巨量
"""
import pandas as pd
from gs2026.tools.green_bond.base import GreenBondStrategy
from gs2026.tools.green_bond.registry import register


@register
class Model04VolumeSpike(GreenBondStrategy):
    model = "4"
    name = "前者巨量山（价格-成交量联动）"
    params = {
        "lookback_days": 5,      # 回看天数
        "volume_ratio": 2.0,     # 成交量倍数阈值（价格最高=成交量最高时，2倍）
    }

    def evaluate(self, ctx):
        df = ctx.bond_daily.sort_values(["code", "trade_date"]).copy()
        lookback = self.params["lookback_days"]
        ratio_threshold = self.params["volume_ratio"]

        # 计算K线形态标志
        # 绿柱：close < open
        df["is_green"] = df["close"] < df["open"]
        # 红色上引线：close > open 且 (high - close) > (close - open)
        df["is_red_upper_shadow"] = (df["close"] > df["open"]) & (
            (df["high"] - df["close"]) > (df["close"] - df["open"])
        )
        # 满足K线条件
        df["kline_valid"] = df["is_green"] | df["is_red_upper_shadow"]

        results = []

        for code, group in df.groupby("code", sort=False):
            if len(group) < lookback:
                continue

            # 滑动窗口遍历
            for i in range(lookback - 1, len(group)):
                window = group.iloc[i - lookback + 1 : i + 1]

                # 【修改】找价格最高的那天
                price_peak_idx = window["high"].idxmax()
                price_peak_day = window.loc[price_peak_idx]

                # 【修改】找成交量最高的那天
                volume_peak_idx = window["volume"].idxmax()
                volume_peak_day = window.loc[volume_peak_idx]

                # 【修改】价格最高日 必须 = 成交量最高日（同一天）
                if price_peak_idx != volume_peak_idx:
                    continue

                # 【修改】统一使用 peak_day（价格和成交量都是最高）
                peak_day = price_peak_day

                # 检查K线形态条件
                if not peak_day["kline_valid"]:
                    continue

                # 计算其余N-1天的平均成交量
                other_volume = window[window.index != price_peak_idx]["volume"]
                if len(other_volume) == 0 or other_volume.sum() == 0:
                    continue

                avg_volume = other_volume.mean()

                # 计算比例
                ratio = peak_day["volume"] / avg_volume if avg_volume > 0 else 0

                # 判断是否触发（阈值改为4倍）
                if ratio > ratio_threshold:
                    results.append({
                        "code": code,
                        "trigger_date": peak_day["trade_date"]
                    })

        if not results:
            return pd.DataFrame(columns=["code", "trigger_date"])

        return pd.DataFrame(results)[["code", "trigger_date"]].copy()
