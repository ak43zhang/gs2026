"""
OKX 合约实时监控 — 核心数据结构与常量

支持的合约类型：
  - SWAP:   USDT 永续合约 (如 BTC-USDT-SWAP)
  - FUTURES: USDT 交割合约 (如 BTC-USDT-250328)
  - OPTION: USDT 期权 (如 BTC-USD-250328-50000-C)

数据源：OKX WebSocket Public API (无需 API Key)
  WS URL:  wss://ws.okx.com:8443/public
  REST:    https://www.okx.com/api/v5/public/instruments
"""
import os
import logging
from enum import Enum
from pathlib import Path

logger = logging.getLogger('okx_monitor')

# ================================================================
# OKX API 端点
# ================================================================
OKX_WS_PUBLIC      = "wss://ws.okx.com:8443/public"
OKX_WS_PUBLIC_ALT  = "wss://wsaws.okx.com:8443/public"   # AWS 备用节点
OKX_REST_BASE      = "https://www.okx.com"
OKX_REST_INSTRUMENTS = OKX_REST_BASE + "/api/v5/public/instruments"

# ================================================================
# OKX 合约类型
# ================================================================
class InstType(str, Enum):
    SPOT    = "SPOT"
    SWAP    = "SWAP"     # 永续合约
    FUTURES = "FUTURES"  # 交割合约
    OPTION  = "OPTION"   # 期权
    MARGIN  = "MARGIN"

# 监控的合约类型（只监控衍生品）
MONITORED_INST_TYPES = {InstType.SWAP, InstType.FUTURES, InstType.OPTION}

# ================================================================
# WebSocket 频道（OKX Public API）
# ================================================================
class Channel:
    TICKERS    = "tickers"      # 24h 行情快照（100ms）
    BOOKS      = "books"        # 400 档深度（100ms）
    BOOKS50    = "books50"      # 50 档深度（100ms）
    TRADES     = "trades"       # 最近成交（实时的）
    CANDLE_1M  = "candle1m"     # 1分钟K线
    CANDLE_3M  = "candle3m"
    CANDLE_5M  = "candle5m"
    CANDLE_15M = "candle15m"
    CANDLE_30M = "candle30m"
    CANDLE_1H  = "candle1H"
    CANDLE_4H  = "candle4H"
    CANDLE_1D  = "candle1D"
    FUNDING    = "funding-rate" # 资金费率（SWAP only, 每8小时）

# 默认订阅频道
DEFAULT_CHANNELS = [Channel.TICKERS, Channel.BOOKS50, Channel.TRADES]

# ================================================================
# WebSocket 连接限制
# ================================================================
MAX_CHANNELS_PER_CONN = 100   # OKX 单连接最多 100 个订阅频道
WS_PING_INTERVAL      = 15    # 心跳间隔（秒）
WS_RECONNECT_DELAY    = 5     # 重连延迟（秒）
WS_MAX_RECONNECT      = 10    # 最大重连次数

# ================================================================
# 项目路径
# ================================================================
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent  # → F:/pyworkspace2026/gs2026
OKX_DATA_DIR = PROJECT_ROOT / "data" / "okx"
OKX_LOG_DIR  = PROJECT_ROOT / "scripts" / "logs" / "okx"
OKX_PID_DIR  = PROJECT_ROOT / "scripts" / "pids"

for d in [OKX_DATA_DIR, OKX_LOG_DIR, OKX_PID_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# ================================================================
# 数据库配置（复用项目 MySQL）
# ================================================================
MYSQL_URL = os.environ.get(
    "OKX_MYSQL_URL",
    "mysql+pymysql://root:123456@192.168.0.103:3306/gs?connect_timeout=10"
)

# Redis 配置（复用项目 Redis）
REDIS_URL = os.environ.get(
    "OKX_REDIS_URL",
    "redis://localhost:6379/0"
)
REDIS_TICKER_KEY_PREFIX = "okx:ticker"       # okx:ticker:BTC-USDT-SWAP
REDIS_BOOK_KEY_PREFIX   = "okx:book"         # okx:book:BTC-USDT-SWAP
REDIS_INST_KEY          = "okx:instruments"   # 合约列表缓存
REDIS_TICKER_TTL        = 60                 # ticker 缓存 60 秒
REDIS_BOOK_TTL          = 10                 # orderbook 缓存 10 秒

# ================================================================
# 监控配置
# ================================================================
# 异盘套利监控（跨交易所价差）
CROSS_EX_SPOT = "https://www.okx.com"   # 后续可扩展 Binance/Bybit

# 异常告警阈值
ALERT_THRESHOLD = {
    "price_change_pct_5m": 5.0,    # 5分钟涨跌幅 > ±5%
    "price_change_pct_1m": 3.0,    # 1分钟涨跌幅 > ±3%
    "volume_spike_ratio":  5.0,    # 成交量突增 > 5倍均值
    "oi_change_pct_1h":    10.0,   # 1小时持仓变化 > ±10%
    "funding_rate_extreme": 0.01,  # 资金费率绝对值 > 1%
    "liquidation_spike":   3.0,    # 爆仓量突增 > 3倍
    "depth_imbalance":     0.7,    # 买卖深度不平衡 > 70%
}

# ================================================================
# 日志配置
# ================================================================
LOG_FORMAT = "%(asctime)s [%(name)s] %(levelname)s: %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
LOG_LEVEL = os.environ.get("OKX_LOG_LEVEL", "INFO")

# ================================================================
# 交易时段（用于数据质量控制）
# ================================================================
from datetime import time
OKX_TRADING_START_UTC = time(0, 0)   # UTC 00:00（加密货币 24h 交易）
OKX_TRADING_END_UTC   = time(23, 59, 59)
