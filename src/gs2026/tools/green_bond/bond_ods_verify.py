# -*- coding: utf-8 -*-
"""
ODS 对拍验证：pandas 影子表 data_bond_daily_ods_py vs 现有正式表 data_bond_daily_ods

比对策略：
  - 主键对齐：(bond_code, date)
  - 布尔/位列：精确比对（0/1）
  - 数值列：容差 |a-b| <= 1e-4（涨幅类 4 位小数；均线放宽到 1e-4）
  - 报告：总行数、每列匹配率、抽样差异

用途：Scala 产出的现有 data_bond_daily_ods 视为"标准答案"，
      pandas 版必须逐列对齐（或差异可解释）才允许覆盖正式表。
"""
import numpy as np
import pandas as pd
from sqlalchemy import text

from gs2026.utils import config_util, log_util

logger = log_util.setup_logger(__file__)

DST_TABLE = "data_bond_daily_ods"
SHADOW_TABLE = "data_bond_daily_ods_py"

KEY_COLS = ["bond_code", "date"]
BOOL_COLS = ["sfzt", "cjzt", "sfdt", "cjdt", "consecutive_up_limit", "consecutive_down_limit"]
NUMERIC_COLS = [
    "open", "close", "high", "low", "pre_close",
    "kpzf", "spzf", "zgzf", "zdzf", "qjzf", "stzf", "zf",
    "ma5", "ma10", "ma20", "ma60", "ma120",
    "limit_up_price", "limit_down_price",
    "volume", "turnover",
]
NUMERIC_TOL = 1e-4


def _load(table: str) -> pd.DataFrame:
    eng = config_util.get_engine()
    with eng.connect() as conn:
        df = pd.read_sql(text(f"SELECT * FROM {table}"), conn)
    df["bond_code"] = df["bond_code"].astype(str).str.strip()
    df["date"] = pd.to_datetime(df["date"]).dt.date
    # bit(1) 可能读成 bytes b'\x00'/b'\x01'，统一转 0/1
    for col in BOOL_COLS:
        if col in df.columns:
            df[col] = df[col].map(_to_int01)
    return df.sort_values(KEY_COLS).reset_index(drop=True)


def _to_int01(v):
    if isinstance(v, (bytes, bytearray)):
        return int.from_bytes(v, "little") & 1
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return 0
    return int(v)


def run_verify() -> dict:
    logger.info("=" * 70)
    logger.info(f"ODS 对拍验证: {SHADOW_TABLE} (pandas) vs {DST_TABLE} (Scala 基准)")
    logger.info("=" * 70)

    base = _load(DST_TABLE)      # 标准答案
    cand = _load(SHADOW_TABLE)   # pandas 产出

    report = {"base_rows": len(base), "cand_rows": len(cand), "columns": {}}
    logger.info(f"行数: 基准={len(base)}, pandas={len(cand)}, 差={len(cand) - len(base)}")

    # 主键对齐
    merged = base.merge(cand, on=KEY_COLS, how="outer", suffixes=("_base", "_cand"), indicator=True)
    only_base = int((merged["_merge"] == "left_only").sum())
    only_cand = int((merged["_merge"] == "right_only").sum())
    both = int((merged["_merge"] == "both").sum())
    report["only_base"] = only_base
    report["only_cand"] = only_cand
    report["both"] = both
    logger.info(f"主键对齐: 共有={both}, 仅基准={only_base}, 仅pandas={only_cand}")

    both_df = merged[merged["_merge"] == "both"]

    all_pass = (only_base == 0 and only_cand == 0)

    # 布尔列精确比对
    for col in BOOL_COLS:
        b, c = f"{col}_base", f"{col}_cand"
        if b not in merged.columns or c not in merged.columns:
            continue
        mismatch = int((both_df[b].astype(int) != both_df[c].astype(int)).sum())
        match_rate = 1 - mismatch / both if both else 0
        report["columns"][col] = {"type": "bool", "mismatch": mismatch, "match_rate": round(match_rate, 6)}
        flag = "OK " if mismatch == 0 else "XX "
        if mismatch > 0:
            all_pass = False
        logger.info(f"  {flag}{col:24} mismatch={mismatch} match_rate={match_rate:.6f}")

    # 数值列容差比对
    for col in NUMERIC_COLS:
        b, c = f"{col}_base", f"{col}_cand"
        if b not in merged.columns or c not in merged.columns:
            continue
        vb = pd.to_numeric(both_df[b], errors="coerce")
        vc = pd.to_numeric(both_df[c], errors="coerce")
        both_nan = vb.isna() & vc.isna()
        one_nan = vb.isna() ^ vc.isna()
        diff = (vb - vc).abs()
        over_tol = (diff > NUMERIC_TOL) & ~both_nan & ~one_nan
        mismatch = int(over_tol.sum() + one_nan.sum())
        match_rate = 1 - mismatch / both if both else 0
        max_diff = float(diff[~both_nan & ~one_nan].max()) if (~both_nan & ~one_nan).any() else 0.0
        report["columns"][col] = {
            "type": "numeric", "mismatch": mismatch,
            "nan_mismatch": int(one_nan.sum()), "max_diff": max_diff,
            "match_rate": round(match_rate, 6),
        }
        flag = "OK " if mismatch == 0 else "XX "
        if mismatch > 0:
            all_pass = False
        logger.info(f"  {flag}{col:24} mismatch={mismatch} (nan差={int(one_nan.sum())}) max_diff={max_diff:.6g} match_rate={match_rate:.6f}")

        # 抽样打印前几条差异
        if mismatch > 0:
            sample = both_df[over_tol | one_nan][KEY_COLS + [b, c]].head(5)
            for _, r in sample.iterrows():
                logger.info(f"       diff: {r[KEY_COLS[0]]} {r[KEY_COLS[1]]} base={r[b]} cand={r[c]}")

    report["all_pass"] = all_pass
    logger.info("-" * 70)
    logger.info(f"对拍结论: {'✅ 全部通过' if all_pass else '❌ 存在差异，需排查'}")
    logger.info("=" * 70)
    return report


if __name__ == "__main__":
    run_verify()
