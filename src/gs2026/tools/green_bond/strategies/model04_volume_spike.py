"""
模式4：前者巨量山

取前N天数据，找出成交量最高的"山峰"日，且该日K线形态满足：
- 绿柱（close < open）
- 或 红色上引线（close > open 且 high - close > close - open）

计算该日成交量与其余N-1天平均成交量的比值，超过阈值则触发。
"""
import pandas as pd
from gs2026.tools.green_bond.base import GreenBondStrategy
from gs2026.tools.green_bond.registry import register


@register
class Model04VolumeSpike(GreenBondStrategy):
    model = "4"
    name = "前者巨量山"
    params = {
        "lookback_days": 5,      # 回看天数
        "volume_ratio": 2.0,     # 成交量倍数阈值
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

                # 找成交量最高的那天（山峰）
                peak_idx = window["volume"].idxmax()
                peak_day = window.loc[peak_idx]

                # 检查K线形态条件
                if not peak_day["kline_valid"]:
                    continue

                # 计算其余N-1天的平均成交量
                other_volume = window[window.index != peak_idx]["volume"]
                if len(other_volume) == 0 or other_volume.sum() == 0:
                    continue

                avg_volume = other_volume.mean()

                # 计算比例
                ratio = peak_day["volume"] / avg_volume if avg_volume > 0 else 0

                # 判断是否触发
                if ratio > ratio_threshold:
                    results.append({
                        "code": code,
                        "trigger_date": peak_day["trade_date"]
                    })

        if not results:
            return pd.DataFrame(columns=["code", "trigger_date"])

        return pd.DataFrame(results)[["code", "trigger_date"]].copy()
