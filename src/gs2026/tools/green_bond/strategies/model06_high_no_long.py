"""
模式6：高点不做多（近N日振幅大且刚到高点）

取前N个交易日窗口，计算窗口内"最低点→最高点"的总涨跌幅（振幅），判断是否满足：
1. 振幅门槛：(最高价 - 最低价) / 最低价 > 20%（默认，可配）
2. 时间约束：最高点(high最大那天)距分析日 < 2 个交易日（0/1 命中，即刚到高点）
3. 顺序约束：最低点在最高点之前（先跌/筑底 → 后拉升到高点，完整的上冲过程）

即：近期从低点大幅拉升到高点、且刚到高点的债券 → 见顶回落风险高 → 标记"高点不做多"预警。
trigger_date = 分析日（窗口最后一天），buy_date = 下一交易日（框架统一映射）。
"""
import pandas as pd
from gs2026.tools.green_bond.base import GreenBondStrategy
from gs2026.tools.green_bond.registry import register


@register
class Model06HighNoLong(GreenBondStrategy):
    model = "6"
    name = "高点不做多（近N日振幅大且刚到高点）"
    params = {
        "lookback_days": 10,             # 回看交易日窗口（可配，默认10）
        "max_days_to_high": 2,           # 最高点距分析日 < 2 个交易日（0/1 命中）
        "min_amplitude": 20.0,           # 振幅门槛：(high-low)/low > 20%
        "require_low_before_high": True, # 要求最低点在最高点之前
        "_full_mode_behavior": "rebuild",
    }

    def evaluate(self, ctx):
        df = ctx.bond_daily.sort_values(["code", "trade_date"]).copy()
        lookback = self.params["lookback_days"]
        max_days = self.params["max_days_to_high"]
        min_amp = self.params["min_amplitude"]
        require_order = self.params["require_low_before_high"]

        results = []
        for code, group in df.groupby("code", sort=False):
            group = group.reset_index(drop=True)
            if len(group) < lookback:
                continue

            # 滑动窗口：每个分析日(窗口末尾 i)向前取 lookback 个交易日
            for i in range(lookback - 1, len(group)):
                window = group.iloc[i - lookback + 1 : i + 1]
                analyze_row = group.iloc[i]  # 分析日 = 窗口最后一天

                # 窗口内最高点(high最大)、最低点(low最小)的位置
                hi_pos = int(window["high"].values.argmax())
                lo_pos = int(window["low"].values.argmin())
                high_val = window.iloc[hi_pos]["high"]
                low_val = window.iloc[lo_pos]["low"]

                # 条件1：最高点距分析日 < 2 交易日
                days_to_high = (lookback - 1) - hi_pos
                if days_to_high >= max_days:
                    continue

                # 条件2：振幅门槛 (high-low)/low > 20%
                if pd.isna(high_val) or pd.isna(low_val) or low_val <= 0:
                    continue
                amplitude = (high_val - low_val) / low_val * 100
                if amplitude <= min_amp:
                    continue

                # 条件3：最低点在最高点之前（先筑底后拉升到高点）
                if require_order and lo_pos >= hi_pos:
                    continue

                results.append({
                    "code": code,
                    "trigger_date": analyze_row["trade_date"],
                })

        if not results:
            return pd.DataFrame(columns=["code", "trigger_date"])

        # 同 code 同 trigger_date 去重（多窗口可能重复命中同一分析日）
        return pd.DataFrame(results).drop_duplicates()[["code", "trigger_date"]].copy()
