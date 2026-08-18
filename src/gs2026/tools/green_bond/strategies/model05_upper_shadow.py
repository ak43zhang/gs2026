"""
模式5：顶点上引线（窗口最高价格日为长上影线）

取前N个交易日窗口，找出窗口内"最高价格"那一天（high 最大，即价格顶点），判断该日是否满足：
1. 最高涨幅 zgzf > 5%（门槛，过滤小波动）
2. 长上影线形态（口径B）：上引线幅度 > 实体大小
   - 红K(close>=open): 实体顶=close, 上引线=(high-close)/pre = zgzf - spzf
   - 绿K(close<open):  实体顶=open,  上引线=(high-open)/pre = zgzf - kpzf
   - 实体大小 = |spzf - kpzf|
   - 判定: 上引线 > 实体大小
3. 该最高价格日距分析日 < 4 个交易日（0/1/2/3 命中，即近期刚冲高）

即：近期窗口内价格冲出最高点(涨幅>5%)但收盘大幅回落形成长上影线 → 顶点上引线预警。
注意：顶点按"最高价格 high"判定（绝对价格最高的那天），而非涨幅 zgzf 最大的那天。
trigger_date = 分析日（窗口最后一天），buy_date = 下一交易日（框架统一映射）。
"""
import pandas as pd
from gs2026.tools.green_bond.base import GreenBondStrategy
from gs2026.tools.green_bond.registry import register


@register
class Model05UpperShadow(GreenBondStrategy):
    model = "5"
    name = "顶点上引线（窗口最高价格日为长上影线）"
    params = {
        "lookback_days": 10,       # 回看交易日窗口（可配，默认10）
        "max_days_to_peak": 4,     # 最高价格日距分析日 < 4 个交易日（0/1/2/3 命中）
        "min_zgzf": 5.0,           # 最高涨幅门槛：zgzf > 5%
        "_full_mode_behavior": "rebuild",  # 全量重算清空重建（与 model1/2/4 一致）
    }

    def evaluate(self, ctx):
        df = ctx.bond_daily.sort_values(["code", "trade_date"]).copy()
        lookback = self.params["lookback_days"]
        max_days = self.params["max_days_to_peak"]
        min_zgzf = self.params["min_zgzf"]

        results = []
        for code, group in df.groupby("code", sort=False):
            group = group.reset_index(drop=True)
            if len(group) < lookback:
                continue

            # 滑动窗口：每个分析日(窗口末尾 i)向前取 lookback 个交易日
            for i in range(lookback - 1, len(group)):
                window = group.iloc[i - lookback + 1 : i + 1]
                analyze_row = group.iloc[i]  # 分析日 = 窗口最后一天

                # 窗口内"最高价格"那天（high 最大 = 价格顶点）
                peak_pos = int(window["high"].values.argmax())  # 窗口内相对位置
                peak = window.iloc[peak_pos]

                # 距分析日的交易日数：窗口末尾是分析日
                days_to_peak = (lookback - 1) - peak_pos  # 0=分析日当天

                # 条件1：最高价格那天距分析日 < 4 个交易日
                if days_to_peak >= max_days:
                    continue

                # 条件2：最高涨幅门槛 zgzf > 5%（价格顶点那天的涨幅）
                zgzf = peak["zgzf"]
                if pd.isna(zgzf) or zgzf <= min_zgzf:
                    continue

                # 条件3：长上影线形态（口径B：上引线 > 实体大小）
                spzf, kpzf = peak["spzf"], peak["kpzf"]
                if pd.isna(spzf) or pd.isna(kpzf):
                    continue
                is_red = peak["close"] >= peak["open"]
                body_top_zf = spzf if is_red else kpzf   # 实体顶部相对昨收涨幅
                upper_shadow = zgzf - body_top_zf         # 上引线幅度
                body_size = abs(spzf - kpzf)              # 实体大小
                if upper_shadow > body_size:
                    results.append({
                        "code": code,
                        "trigger_date": analyze_row["trade_date"],
                    })

        if not results:
            return pd.DataFrame(columns=["code", "trigger_date"])

        # 同 code 同 trigger_date 去重（多窗口可能重复命中同一分析日）
        return pd.DataFrame(results).drop_duplicates()[["code", "trigger_date"]].copy()

