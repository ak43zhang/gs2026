"""
OKX 合约监控 — SQLAlchemy ORM 模型

表设计遵循项目现有规范：
- 日表：okx_futures_tick_{yyyyMMdd}  — 实时快照（每秒N条）
- 静态表：okx_instrument             — 合约元信息（每日刷新）
- 日表：okx_funding_rate_{yyyyMMdd}  — 资金费率历史
"""
import json
from datetime import datetime, date
from sqlalchemy import (
    Column, String, Integer, BigInteger, Float, Boolean,
    DateTime, Date, Text, Index, UniqueConstraint, Numeric
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.dialects.mysql import JSON, TINYINT

Base = declarative_base()


# ================================================================
# 静态表：合约元信息
# ================================================================
class OKXInstrument(Base):
    __tablename__ = 'okx_instrument'

    id                  = Column(Integer, primary_key=True, autoincrement=True)
    inst_id             = Column(String(64), unique=True, nullable=False, index=True,
                                 comment='OKX 合约ID，如 BTC-USDT-SWAP')
    inst_type           = Column(String(16), nullable=False, index=True,
                                 comment='SPOT/SWAP/FUTURES/OPTION')
    uly                 = Column(String(32), index=True, comment='标的，如 BTC-USDT')
    settle_ccy          = Column(String(16), comment='结算币种，如 USDT')
    ccy                 = Column(String(16), comment='币种')
    tick_sz             = Column(String(32), comment='最小价格变动单位')
    lot_sz              = Column(String(32), comment='最小交易单位（张）')
    min_sz              = Column(String(32), comment='最小交易数量')
    ct_type             = Column(String(16), comment='合约类型：linear/inverse')
    ct_val              = Column(String(32), comment='合约面值')
    opt_type            = Column(String(8), comment='期权类型：C/P')
    stk                 = Column(String(32), comment='行权价')
    list_time           = Column(BigInteger, comment='上线时间戳(ms)')
    expire_time         = Column(BigInteger, comment='到期时间戳(ms)')
    lever               = Column(String(32), comment='最大杠杆倍数')
    inst_state          = Column(String(16), default='live', index=True,
                                 comment='状态：live/suspend')
    vol_24h             = Column(Numeric(30, 8), comment='24h成交量（张）')
    turnover_24h        = Column(Numeric(30, 8), comment='24h成交额')
    open_interest       = Column(Numeric(30, 8), comment='持仓量')
    funding_rate        = Column(Float, comment='资金费率')
    next_funding_time   = Column(BigInteger, comment='下次结算时间戳(ms)')
    mark_px             = Column(Numeric(20, 8), comment='标记价格')
    last_sz             = Column(Numeric(20, 8), comment='最新成交数量')
    category            = Column(String(32), comment='分类：加密货币/外汇等')
    raw_data            = Column(JSON, comment='原始API响应')
    first_seen          = Column(DateTime, default=datetime.utcnow, comment='首次发现时间')
    last_updated        = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow,
                                 comment='最后更新时间')
    is_monitored        = Column(Boolean, default=True, index=True, comment='是否监控')

    __table_args__ = (
        Index('idx_inst_type_state', 'inst_type', 'inst_state'),
        Index('idx_last_updated', 'last_updated'),
    )


# ================================================================
# 日表基类（带日期分区）
# ================================================================
def make_daily_tick_table(table_date: date):
    """动态创建当日 ticker 快照表"""
    table_name = f"okx_futures_tick_{table_date.strftime('%Y%m%d')}"

    class OKXFuturesTick(Base):
        __tablename__ = table_name

        id              = Column(BigInteger, primary_key=True, autoincrement=True)
        inst_id         = Column(String(64), nullable=False, index=True, comment='合约ID')
        ts              = Column(BigInteger, nullable=False, index=True, comment='系统时间戳(ms)')
        exchange_ts     = Column(BigInteger, nullable=False, index=True, comment='交易所时间戳(ms)')
        # --- 价格 ---
        last            = Column(Numeric(20, 8), nullable=False, comment='最新价')
        last_sz         = Column(Numeric(20, 8), comment='最新成交数量')
        open_24h        = Column(Numeric(20, 8), comment='24h开盘')
        high_24h        = Column(Numeric(20, 8), comment='24h最高')
        low_24h         = Column(Numeric(20, 8), comment='24h最低')
        bid_px          = Column(Numeric(20, 8), comment='买一价')
        bid_sz          = Column(Numeric(20, 8), comment='买一量')
        ask_px          = Column(Numeric(20, 8), comment='卖一价')
        ask_sz          = Column(Numeric(20, 8), comment='卖一量')
        # --- 统计 ---
        volume_24h      = Column(Numeric(24, 8), comment='24h成交量（张）')
        volume_ccy_24h  = Column(Numeric(24, 8), comment='24h成交额（币）')
        open_24h_pct    = Column(Float, comment='24h涨跌幅%')
        # --- 持仓 ---
        oi              = Column(Numeric(24, 8), comment='持仓量')
        oi_24h_pct      = Column(Float, comment='24h持仓变化%')
        # --- 标记价格 ---
        mark_px         = Column(Numeric(20, 8), comment='标记价格')
        mark_px_24h_pct = Column(Float, comment='标记价格24h涨跌幅%')
        # --- 资金费率 ---
        funding_rate    = Column(Float, comment='资金费率')
        next_funding_ts = Column(BigInteger, comment='下次结算时间戳(ms)')
        # --- 元数据 ---
        raw_data        = Column(JSON, comment='原始API响应')

        __table_args__ = (
            Index('idx_inst_ts', 'inst_id', 'ts'),
            Index('idx_ts', 'ts'),
            {'mysql_engine': 'InnoDB', 'mysql_charset': 'utf8mb4',
             'mysql_row_format': 'COMPRESSED'},
        )

    return OKXFuturesTick


# ================================================================
# 日表：深度快照（50档）
# ================================================================
def make_daily_book_table(table_date: date):
    table_name = f"okx_futures_book_{table_date.strftime('%Y%m%d')}"

    class OKXFuturesBook(Base):
        __tablename__ = table_name

        id          = Column(BigInteger, primary_key=True, autoincrement=True)
        inst_id     = Column(String(64), nullable=False, index=True)
        ts          = Column(BigInteger, nullable=False, index=True, comment='交易所时间戳(ms)')
        side        = Column(String(8), nullable=False, comment='bid/ask')
        px          = Column(Numeric(20, 8), nullable=False, comment='价格')
        sz          = Column(Numeric(20, 8), nullable=False, comment='数量（张）')
        level       = Column(Integer, comment='档位（1=最优）')
        raw_data    = Column(JSON)

        __table_args__ = (
            Index('idx_inst_ts', 'inst_id', 'ts'),
            {'mysql_engine': 'InnoDB', 'mysql_charset': 'utf8mb4'},
        )

    return OKXFuturesBook


# ================================================================
# 日表：成交记录
# ================================================================
def make_daily_trade_table(table_date: date):
    table_name = f"okx_futures_trade_{table_date.strftime('%Y%m%d')}"

    class OKXFuturesTrade(Base):
        __tablename__ = table_name

        id          = Column(BigInteger, primary_key=True, autoincrement=True)
        inst_id     = Column(String(64), nullable=False, index=True)
        trade_id    = Column(String(64), nullable=False, index=True, comment='成交ID')
        ts          = Column(BigInteger, nullable=False, index=True, comment='成交时间戳(ms)')
        px          = Column(Numeric(20, 8), nullable=False, comment='成交价')
        sz          = Column(Numeric(20, 8), nullable=False, comment='成交数量（张）')
        side        = Column(String(8), nullable=False, comment='buy/sell')
        open        = Column(String(8), comment='开平：open/close/unknown')
        raw_data    = Column(JSON)

        __table_args__ = (
            UniqueConstraint('inst_id', 'trade_id', name='uq_inst_trade'),
            Index('idx_inst_ts', 'inst_id', 'ts'),
            {'mysql_engine': 'InnoDB', 'mysql_charset': 'utf8mb4'},
        )

    return OKXFuturesTrade


# ================================================================
# 日表：资金费率
# ================================================================
def make_daily_funding_table(table_date: date):
    table_name = f"okx_funding_rate_{table_date.strftime('%Y%m%d')}"

    class OKXFundingRate(Base):
        __tablename__ = table_name

        id              = Column(BigInteger, primary_key=True, autoincrement=True)
        inst_id         = Column(String(64), nullable=False, index=True)
        funding_rate    = Column(Float, nullable=False, comment='资金费率')
        realized_rate   = Column(Float, comment='已实现利率')
        funding_time    = Column(BigInteger, nullable=False, index=True, comment='结算时间戳(ms)')
        next_funding_time = Column(BigInteger, comment='下次结算时间戳(ms)')
        raw_data        = Column(JSON)

        __table_args__ = (
            UniqueConstraint('inst_id', 'funding_time', name='uq_inst_funding'),
            Index('idx_inst_funding', 'inst_id', 'funding_time'),
            {'mysql_engine': 'InnoDB', 'mysql_charset': 'utf8mb4'},
        )

    return OKXFundingRate
