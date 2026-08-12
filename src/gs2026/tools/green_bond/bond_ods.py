# -*- coding: utf-8 -*-
"""
可转债日行情 ODS 构建器（data_bond_daily -> data_bond_daily_ods）

纯 pandas 复刻 Spark 作业 `spark.bus.bond.Bond2mysql` 的逻辑：
    读原始日行情 data_bond_daily
    -> 按 bond_code 分组、date 升序，计算技术指标（涨幅/涨跌停/均线等）
    -> 全量覆盖写入 data_bond_daily_ods

设计要点（与 Scala 精确对齐）：
  1. 先把 OHLC 四舍五入到 2 位小数、volume 转 int，再算指标
     （因为 pre_close=lag(close) 依赖转换后的值）
  2. 四舍五入统一用 HALF_UP（对齐 Spark round，而非 Python 默认的 HALF_EVEN）
  3. 均线 min_periods=1（对齐 Spark rowsBetween 在数据不足时取可用行）
  4. pre_close 为空/0 时：涨幅类 -> NaN，涨跌停布尔 -> False
  5. 全量覆盖用 TRUNCATE + 批量 INSERT（保留目标表结构与精度，不重建表）

扩展字段：只需在 INDICATOR 计算区新增一列 + 在 OUTPUT_COLUMNS 末尾登记列名，
主流程/写库/校验自动生效，无需改动其他地方。

用法：
    # 全量重算 -> 影子表（验证用，不动正式表）
    python -m gs2026.tools.green_bond.bond_ods --dry-run

    # 对拍验证（pandas 影子表 vs 现有正式表）
    python -m gs2026.tools.green_bond.bond_ods --verify

    # 全量重算 -> 正式覆盖 data_bond_daily_ods
    python -m gs2026.tools.green_bond.bond_ods --mode full
"""
import argparse
import math
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

import numpy as np
import pandas as pd
from sqlalchemy import text

from gs2026.utils import config_util, log_util

logger = log_util.setup_logger(__file__)

# ==================== 常量（对齐 Scala）====================
DEFAULT_LIMIT_UP_RATIO = 1.20      # 债券涨停：前收 × 1.20
DEFAULT_LIMIT_DOWN_RATIO = 0.80    # 债券跌停：前收 × 0.80
SRC_TABLE = "data_bond_daily"          # 原始日行情
DST_TABLE = "data_bond_daily_ods"      # ODS 产出表
SHADOW_TABLE = "data_bond_daily_ods_py"  # 影子表（dry-run / verify 用）

# 输出列顺序（严格对齐现有 data_bond_daily_ods 表结构）
# 【扩展点】新增字段时在此登记列名（决定写库列与顺序）
OUTPUT_COLUMNS = [
    "date", "open", "close", "high", "low", "volume",
    "bond_code", "stock_code", "bond_code_2",
    "pre_close",
    "sfzt", "cjzt", "sfdt", "cjdt",
    "kpzf", "spzf", "zgzf", "zdzf", "qjzf", "stzf",
    "zf", "turnover",
    "ma5", "ma10", "ma20", "ma60", "ma120",
    "limit_up_price", "limit_down_price",
    "consecutive_up_limit", "consecutive_down_limit",
]

# 布尔列（写库时 bool -> 0/1，对齐 MySQL bit(1)）
BOOL_COLUMNS = ["sfzt", "cjzt", "sfdt", "cjdt", "consecutive_up_limit", "consecutive_down_limit"]

# 均线窗口配置：{输出列名: 窗口天数}
# 【扩展点】增删均线只需改这里
MA_WINDOWS = {"ma5": 5, "ma10": 10, "ma20": 20, "ma60": 60, "ma120": 120}


# ==================== 工具函数 ====================
def _round_half_up(series: pd.Series, ndigits: int) -> pd.Series:
    """对齐 Spark round 的 HALF_UP 四舍五入（Python 默认是 HALF_EVEN 银行家舍入）。

    对 NaN 原样保留 NaN。用于 double 语义的列（OHLC 2 位 / 均线 / 涨跌停价）。
    """
    quant = Decimal("1").scaleb(-ndigits)  # 例 ndigits=2 -> Decimal('0.01')

    def _r(x):
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return np.nan
        return float(Decimal(str(x)).quantize(quant, rounding=ROUND_HALF_UP))

    return series.map(_r)


def _pct_change(minuend: pd.Series, subtrahend: pd.Series, base: pd.Series, ndigits: int = 4) -> pd.Series:
    """精确百分比：(minuend - subtrahend) / base * 100，HALF_UP 到 ndigits 位。

    全程 Decimal 运算（操作数经 str() 转精确 Decimal），对齐 Scala DecimalType 语义，
    避免 float64 精度丢失导致 .xxxx5 边界舍入方向错误
    （如 0.03125 在 float 里是 0.031249999… 会误入 0.0312，Decimal 精确则得 0.0313）。
    base 为 NaN/None/0 时结果 NaN。返回 float Series（配合 MySQL decimal 列存储）。

    通过三个操作数解耦分子与基准，可表达所有涨幅口径：
      kpzf=(open-pre)/pre  spzf=(close-pre)/pre  zgzf=(high-pre)/pre  zdzf=(low-pre)/pre
      qjzf=(close-open)/open  stzf=(close-open)/pre  zf=(high-low)/pre
    """
    quant = Decimal("1").scaleb(-ndigits)

    def _is_na(v):
        return v is None or (isinstance(v, float) and math.isnan(v))

    def _calc(m, s, b):
        if _is_na(m) or _is_na(s) or _is_na(b):
            return np.nan
        b_d = Decimal(str(b))
        if b_d == 0:
            return np.nan
        val = (Decimal(str(m)) - Decimal(str(s))) / b_d * Decimal("100")
        return float(val.quantize(quant, rounding=ROUND_HALF_UP))

    return pd.Series(
        [_calc(m, s, b) for m, s, b in zip(minuend, subtrahend, base)],
        index=minuend.index,
    )


# ==================== 计算层（纯函数，无 IO）====================
def _cast_source(df: pd.DataFrame) -> pd.DataFrame:
    """类型转换（对齐 Scala updateBond 的 cast）：
       volume -> int32，OHLC -> 四舍五入 2 位小数（HALF_UP）。

    必须在计算指标前执行，因为 pre_close=lag(close) 依赖转换后的收盘价。
    OHLC 存 float（2 位），涨幅类计算时再经 _pct_decimal 转精确 Decimal 运算。
    """
    out = df.copy()
    for col in ("open", "close", "high", "low"):
        out[col] = _round_half_up(pd.to_numeric(out[col], errors="coerce"), 2)
    # volume -> int32（对齐 Spark IntegerType）；先转数值，NaN 暂留待写库转 None
    out["volume"] = pd.to_numeric(out["volume"], errors="coerce")
    # 溢出告警（int32 上限约 21.4 亿）
    overflow = out["volume"].dropna().abs() > 2_147_483_647
    if overflow.any():
        logger.warning(f"volume 超出 int32 范围的行数: {int(overflow.sum())}（将按溢出处理，与 Spark IntegerType 行为一致）")
    return out


def calculate_indicators(
    df: pd.DataFrame,
    limit_up_ratio: float = DEFAULT_LIMIT_UP_RATIO,
    limit_down_ratio: float = DEFAULT_LIMIT_DOWN_RATIO,
) -> pd.DataFrame:
    """基础指标（对齐 Scala calculateIndicatorsWithCustomLimit）。

    输入需含列：date, open, close, high, low, volume, bond_code, stock_code, bond_code_2
    按 bond_code 分组、date 升序计算：
      pre_close, 涨幅类(kpzf/spzf/zgzf/zdzf/qjzf/stzf), 涨跌停布尔(sfzt/cjzt/sfdt/cjdt)
    """
    out = df.sort_values(["bond_code", "date"]).reset_index(drop=True)
    g = out.groupby("bond_code", sort=False)

    # 前收盘价 = lag(close, 1)
    out["pre_close"] = g["close"].shift(1)

    pre = out["pre_close"]

    # 涨幅类（基准 = pre_close），Decimal 精确运算对齐 Scala DecimalType
    out["kpzf"] = _pct_change(out["open"], pre, pre)
    out["spzf"] = _pct_change(out["close"], pre, pre)
    out["zgzf"] = _pct_change(out["high"], pre, pre)
    out["zdzf"] = _pct_change(out["low"], pre, pre)

    # 区间涨幅 qjzf = (close-open)/open*100（基准 = open）
    out["qjzf"] = _pct_change(out["close"], out["open"], out["open"])

    # 实体涨幅 stzf = (close-open)/pre_close*100（分子 close-open，基准 pre_close）
    out["stzf"] = _pct_change(out["close"], out["open"], pre)

    # 涨跌停布尔（pre 无效处 -> False）
    pre_valid = pre.notna() & (pre != 0)  # pre_close 有效（非空且非0）
    out["sfzt"] = (out["close"] >= pre * limit_up_ratio).where(pre_valid, False).astype(bool)
    out["cjzt"] = (out["high"] >= pre * limit_up_ratio).where(pre_valid, False).astype(bool)
    out["sfdt"] = (out["close"] <= pre * limit_down_ratio).where(pre_valid, False).astype(bool)
    out["cjdt"] = (out["low"] <= pre * limit_down_ratio).where(pre_valid, False).astype(bool)

    return out


def calculate_enhanced_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """增强指标（对齐 Scala calculateEnhancedIndicators）：
       在基础指标上追加 zf/turnover/均线/涨跌停价/连续涨跌停。
    """
    out = calculate_indicators(df)
    g = out.groupby("bond_code", sort=False)
    pre = out["pre_close"]

    # 振幅 zf = (high-low)/pre_close*100（Decimal 精确，分子 high-low，基准 pre）
    out["zf"] = _pct_change(out["high"], out["low"], pre)

    # 换手率占位（Scala: turnover = volume）
    out["turnover"] = out["volume"]

    # 均线（min_periods=1 对齐 Spark rowsBetween 数据不足取可用行）
    for col, win in MA_WINDOWS.items():
        out[col] = g["close"].transform(lambda s, w=win: s.rolling(w, min_periods=1).mean())

    # 涨跌停价（pre_close 非空即计算，HALF_UP 2 位）
    out["limit_up_price"] = _round_half_up(
        (pre * DEFAULT_LIMIT_UP_RATIO).where(pre.notna(), np.nan), 2)
    out["limit_down_price"] = _round_half_up(
        (pre * DEFAULT_LIMIT_DOWN_RATIO).where(pre.notna(), np.nan), 2)

    # 连续涨跌停 = 当日 AND 前一日（首行 lag 为空 -> False，实务等价：首行不可能连板）
    prev_sfzt = g["sfzt"].shift(1).eq(True)   # NaN -> False，避免 fillna 降级告警
    prev_sfdt = g["sfdt"].shift(1).eq(True)
    out["consecutive_up_limit"] = (out["sfzt"] & prev_sfzt).astype(bool)
    out["consecutive_down_limit"] = (out["sfdt"] & prev_sfdt).astype(bool)

    return out


# ==================== IO 层 ====================
class BondOdsRepository:
    """ODS 构建的数据访问层（读原始行情 + 覆盖写 ODS）。"""

    def __init__(self):
        self.engine = config_util.get_engine()

    def load_raw_bond_daily(self) -> pd.DataFrame:
        """读取原始日行情 data_bond_daily（全量）。"""
        sql = f"""
            SELECT `date`, `open`, `close`, `high`, `low`, `volume`,
                   bond_code, stock_code, bond_code_2
            FROM {SRC_TABLE}
        """
        with self.engine.connect() as conn:
            df = pd.read_sql(text(sql), conn)
        df["date"] = pd.to_datetime(df["date"]).dt.date
        logger.info(f"加载原始日行情 {SRC_TABLE}: {len(df)} 条")
        return df

    def write_ods(self, df: pd.DataFrame, table: str, chunksize: int = 5000) -> int:
        """全量覆盖写入（TRUNCATE + 参数化批量 INSERT，保留目标表结构/精度）。

        自行处理 NaN->None、bool->int(0/1)，绕开通用 escape 工具对 NaN/bool 的坑。
        """
        if df is None or df.empty:
            logger.warning("待写入数据为空，跳过写库")
            return 0

        out = df[OUTPUT_COLUMNS].copy()
        # bool -> 0/1（对齐 MySQL bit(1)）
        for col in BOOL_COLUMNS:
            out[col] = out[col].astype(bool).astype(int)
        # NaN/NaT -> None（参数化写 NULL）
        out = out.astype(object).where(pd.notna(out), None)

        cols_sql = ", ".join(f"`{c}`" for c in OUTPUT_COLUMNS)
        placeholders = ", ".join(["%s"] * len(OUTPUT_COLUMNS))
        insert_sql = f"INSERT INTO `{table}` ({cols_sql}) VALUES ({placeholders})"

        records = list(out.itertuples(index=False, name=None))
        total = 0
        # 用底层 DBAPI 连接 executemany，享受 pymysql 批量拼接
        raw = self.engine.raw_connection()
        try:
            cur = raw.cursor()
            cur.execute(f"TRUNCATE TABLE `{table}`")
            for i in range(0, len(records), chunksize):
                batch = records[i:i + chunksize]
                cur.executemany(insert_sql, batch)
                total += len(batch)
            raw.commit()
            cur.close()
            logger.info(f"覆盖写入 {table}: {total} 行")
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()
        return total

    def ensure_shadow_table(self):
        """创建/重置影子表（结构与正式表一致）。"""
        with self.engine.begin() as conn:
            conn.execute(text(f"DROP TABLE IF EXISTS {SHADOW_TABLE}"))
            conn.execute(text(f"CREATE TABLE {SHADOW_TABLE} LIKE {DST_TABLE}"))
        logger.info(f"影子表已重建: {SHADOW_TABLE}（结构复制自 {DST_TABLE}）")


# ==================== 编排层 ====================
def build_ods_dataframe() -> pd.DataFrame:
    """完整构建 ODS DataFrame（读源 -> 类型转换 -> 算指标 -> 选列）。"""
    repo = BondOdsRepository()
    raw = repo.load_raw_bond_daily()
    if raw.empty:
        logger.warning("原始日行情为空")
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    casted = _cast_source(raw)
    enriched = calculate_enhanced_indicators(casted)
    result = enriched[OUTPUT_COLUMNS].copy()
    logger.info(f"ODS 计算完成: {len(result)} 行 x {len(OUTPUT_COLUMNS)} 列")
    return result


def build(mode: str = "full", dry_run: bool = False) -> dict:
    """主流程：构建并写库。

    Args:
        mode: 目前仅支持 'full'（全量覆盖）
        dry_run: True -> 写影子表 SHADOW_TABLE；False -> 写正式表 DST_TABLE
    """
    if mode != "full":
        raise ValueError(f"暂仅支持 mode=full（数据量小，不做增量）, got: {mode}")

    logger.info("=" * 70)
    logger.info(f"ODS 构建开始: mode={mode}, dry_run={dry_run}")
    logger.info("=" * 70)

    repo = BondOdsRepository()
    df = build_ods_dataframe()
    if df.empty:
        return {"success": False, "reason": "no source data"}

    if dry_run:
        repo.ensure_shadow_table()
        rows = repo.write_ods(df, SHADOW_TABLE)
        target = SHADOW_TABLE
    else:
        rows = repo.write_ods(df, DST_TABLE)
        target = DST_TABLE

    result = {"success": True, "mode": mode, "target": target, "rows": rows}
    logger.info(f"ODS 构建完成: {result}")
    return result


def main():
    parser = argparse.ArgumentParser(description="可转债日行情 ODS 构建（data_bond_daily -> data_bond_daily_ods）")
    parser.add_argument("--mode", choices=["full"], default="full",
                        help="full=全量覆盖（默认，暂不支持增量）")
    parser.add_argument("--dry-run", action="store_true",
                        help="写影子表 data_bond_daily_ods_py，不动正式表")
    parser.add_argument("--verify", action="store_true",
                        help="对拍验证：先写影子表，再与正式表逐列比对")
    args = parser.parse_args()

    if args.verify:
        from gs2026.tools.green_bond.bond_ods_verify import run_verify
        build(mode="full", dry_run=True)
        run_verify()
    else:
        build(mode=args.mode, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
