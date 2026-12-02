"""
OKX 合约监控 — MySQL 表初始化脚本

创建以下表：
  - okx_instrument           — 合约元信息（静态表）
  - okx_alert_log            — 异常告警记录（静态表）
  - okx_futures_tick_*       — 日表：ticker 快照
  - okx_futures_book_*       — 日表：深度快照
  - okx_futures_trade_*      — 日表：成交记录
  - okx_funding_rate_*       — 日表：资金费率

注意：带 * 的表是日表，需要每日自动创建（可通过调度任务或程序启动时自动创建）
"""
from sqlalchemy import create_engine, text
from datetime import date

from gs2026.monitor.okx.constants import MYSQL_URL
from gs2026.monitor.okx.models import OKXInstrument
from gs2026.monitor.okx.data_writer import get_today_tables, ensure_tables


def create_static_tables(engine):
    """创建静态表"""
    tables = [OKXInstrument.__table__]

    # okx_alert_log
    from sqlalchemy import (Column, Integer, String, Float, DateTime, Text,
                            Index, JSON as MySQLJSON)
    from sqlalchemy.ext.declarative import declarative_base

    Base = declarative_base()

    class OKXAlertLog(Base):
        __tablename__ = 'okx_alert_log'
        id          = Column(Integer, primary_key=True, autoincrement=True)
        inst_id     = Column(String(64), nullable=False, index=True)
        alert_type  = Column(String(32), nullable=False, index=True)
        alert_level = Column(String(16), nullable=False, index=True)
        alert_ts    = Column(DateTime, nullable=False, index=True)
        payload     = Column(Text)
        created_at  = Column(DateTime, default='CURRENT_TIMESTAMP', index=True)

        __table_args__ = (
            Index('idx_type_level_ts', 'alert_type', 'alert_level', 'alert_ts'),
        )

    tables.append(OKXAlertLog.__table__)
    Base.metadata.create_all(bind=engine, checkfirst=True)
    return [t.name for t in tables]


def create_daily_tables(engine, target_date: date = None):
    """创建指定日期的日表（默认今天）"""
    if target_date is None:
        target_date = date.today()
    created = ensure_tables(engine)
    return created


def main():
    engine = create_engine(MYSQL_URL, pool_recycle=3600)

    print("Creating static tables...")
    static = create_static_tables(engine)
    print(f"  OK: {static}")

    print("\nCreating daily tables (today)...")
    daily = create_daily_tables(engine)
    print(f"  OK: {daily}")

    print("\n✅ OKX monitoring tables initialized.")


if __name__ == '__main__':
    main()
