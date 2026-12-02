"""
OKX 合约监控 — 主监控模块

整合：
  - OKXWebSocketManager（多分片 WebSocket）
  - 数据写入器（Tick/Book/Trade/Funding）
  - 异常检测器
  - 合约列表自动刷新（每6小时）
  - 与项目现有调度中心/告警系统集成

用法：
    python -m gs2026.monitor.okx.monitor

或作为调度任务注册到 sys_scheduler_task：
    id: monitor_okx_futures
    script_path: src/gs2026/monitor/okx/monitor.py
    module_name: gs2026.monitor.okx.monitor
"""
import json
import os
import sys
import time
import signal
import logging
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path

from sqlalchemy import create_engine, text

# 项目根目录入栈
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gs2026.monitor.okx.constants import (
    MYSQL_URL, REDIS_URL, DEFAULT_CHANNELS,
    OKX_PID_DIR, logger, PROJECT_ROOT
)
from gs2026.monitor.okx.okx_client import (
    OKXWebSocketManager, fetch_all_derivatives
)
from gs2026.monitor.okx.data_writer import (
    get_today_tables, ensure_tables, OKXTickWriter, OKXBookWriter,
    OKXTradeWriter, OKXFundingWriter, parse_ticker, parse_book,
    parse_trade, parse_funding
)
from gs2026.monitor.okx.anomaly_detector import OKXAnomalyDetector, AlertLevel

logging.basicConfig(
    format='%(asctime)s [%(name)s] %(levelname)s: %(message)s',
    level=logging.INFO,
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(
            OKX_PID_DIR.parent / 'logs' / f'okx_monitor_{datetime.now():%Y%m%d}.log',
            encoding='utf-8'
        )
    ]
)
logger = logging.getLogger('okx_monitor')


# ================================================================
# 主监控器
# ================================================================

class OKXFuturesMonitor:
    """OKX 全合约实时监控器

    生命周期：
      1. __init__()    — 初始化 DB/Redis/写入器/检测器
      2. start()       — 获取合约列表 → 建表 → 启动 WS
      3. run_forever() — 主循环（刷新合约列表 + 健康检查）
      4. stop()        — 优雅关闭
    """

    def __init__(self, db_url: str = MYSQL_URL, redis_url: str = None,
                 channels: list = None, instrument_refresh_hours: int = 6):
        self.db_url   = db_url
        self.channels = channels or DEFAULT_CHANNELS
        self._instr_refresh_hours = instrument_refresh_hours

        # 数据库引擎
        self._engine = create_engine(db_url, pool_recycle=3600, pool_pre_ping=True)

        # Redis
        self._redis = None
        if redis_url:
            try:
                import redis as redis_lib
                self._redis = redis_lib.from_url(redis_url, decode_responses=True)
                self._redis.ping()
                logger.info("Redis connected")
            except Exception as e:
                logger.warning(f"Redis unavailable: {e}")

        # 数据写入器
        ensure_tables(self._engine)
        self._tick_writer  = OKXTickWriter(self._engine)
        self._book_writer  = OKXBookWriter(self._engine)
        self._trade_writer = OKXTradeWriter(self._engine)
        self._fund_writer  = OKXFundingWriter(self._engine)

        # 异常检测器
        self._detector = OKXAnomalyDetector(
            on_alert=self._on_alert,
            redis_client=self._redis,
            engine=self._engine,
        )

        # WebSocket 管理器
        self._ws_mgr = OKXWebSocketManager(
            channels=self.channels,
            on_ticker=self._on_ticker,
            on_book=self._on_book,
            on_trade=self._on_trade,
            on_funding=self._on_funding,
            on_error=self._on_ws_error,
        )

        # 运行时状态
        self._running       = False
        self._stop_evt      = threading.Event()
        self._instruments   = []
        self._last_instr_refresh = 0
        self._health_thread = None
        self._pid_file      = OKX_PID_DIR / 'okx_monitor.pid'

        # 统计
        self._stats = {
            'ticker_count': 0,
            'book_count':   0,
            'trade_count':  0,
            'fund_count':   0,
            'alert_count':  0,
            'start_time':   None,
        }
        self._stats_lock = threading.Lock()

    # ---- 启动 / 停止 ----

    def start(self):
        """启动监控"""
        logger.info("=" * 60)
        logger.info("OKX Futures Monitor starting...")
        logger.info(f"Channels: {self.channels}")
        logger.info(f"MySQL: {self.db_url}")

        self._write_pid()
        self._running = True
        self._stats['start_time'] = datetime.now(timezone.utc).isoformat()

        # 1. 获取合约列表
        self._refresh_instruments(force=True)

        # 2. 启动 WebSocket
        self._ws_mgr.set_instruments(self._instruments)
        self._ws_mgr.start()
        logger.info(f"Subscribed to {len(self._instruments)} instruments")

        # 3. 启动健康检查线程
        self._health_thread = threading.Thread(target=self._health_loop, daemon=True,
                                                name="okx-health")
        self._health_thread.start()

        # 4. 主循环（刷新合约列表 + 定时 flush）
        try:
            self._main_loop()
        except KeyboardInterrupt:
            logger.info("KeyboardInterrupt received")
        finally:
            self.stop()

    def stop(self):
        """优雅停止"""
        logger.info("Stopping OKX Futures Monitor...")
        self._running = False
        self._stop_evt.set()

        self._ws_mgr.stop()
        self._tick_writer.force_flush()
        self._book_writer.force_flush()
        self._trade_writer.force_flush()

        self._remove_pid()
        self._log_summary()
        logger.info("Stopped.")

    # ---- 数据回调 ----

    def _on_ticker(self, inst_id: str, raw: dict):
        try:
            record = parse_ticker(inst_id, raw)
            if record:
                self._tick_writer.add(record)
                self._detector.on_ticker(inst_id, raw)
                with self._stats_lock:
                    self._stats['ticker_count'] += 1
        except Exception as e:
            logger.error(f"Ticker callback error [{inst_id}]: {e}")

    def _on_book(self, inst_id: str, raw: dict, channel: str):
        try:
            records = parse_book(inst_id, raw, channel)
            if records:
                self._book_writer.add_batch(records)
                self._detector.on_book(inst_id, raw, channel)
                with self._stats_lock:
                    self._stats['book_count'] += len(records)
        except Exception as e:
            logger.error(f"Book callback error [{inst_id}]: {e}")

    def _on_trade(self, inst_id: str, raw: dict):
        try:
            record = parse_trade(inst_id, raw)
            if record:
                self._trade_writer.add(record)
                with self._stats_lock:
                    self._stats['trade_count'] += 1
        except Exception as e:
            logger.error(f"Trade callback error [{inst_id}]: {e}")

    def _on_funding(self, inst_id: str, raw: dict):
        try:
            record = parse_funding(inst_id, raw)
            if record:
                self._fund_writer.write(record)
                with self._stats_lock:
                    self._stats['fund_count'] += 1
        except Exception as e:
            logger.error(f"Funding callback error [{inst_id}]: {e}")

    def _on_ws_error(self, shard_id: int, error: str):
        logger.error(f"WS Shard {shard_id} error: {error}")
        # 写入告警表
        self._emit_internal_alert('ws_disconnect', shard_id, error)

    def _on_alert(self, alert: dict):
        with self._stats_lock:
            self._stats['alert_count'] += 1
        # 推送 Redis
        if self._redis:
            try:
                self._redis.publish('okx:alerts', json.dumps(alert, ensure_ascii=False))
            except Exception:
                pass

    def _emit_internal_alert(self, alert_type: str, shard_id: int, error: str):
        alert = {
            'type': alert_type,
            'type_cn': ALERT_TYPES.get(alert_type, alert_type),
            'inst_id': f'shard_{shard_id}',
            'ts': int(time.time() * 1000),
            'datetime': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S'),
            'level': 'warning',
            'payload': {'error': error, 'shard_id': shard_id},
        }
        self._on_alert(alert)

    # ---- 合约列表刷新 ----

    def _refresh_instruments(self, force: bool = False):
        """刷新合约列表（每 N 小时）"""
        now = time.time()
        if not force and (now - self._last_instr_refresh) < self._instr_refresh_hours * 3600:
            return

        logger.info("Refreshing OKX instrument list...")
        instruments = fetch_all_derivatives()

        if not instruments:
            logger.error("No instruments fetched! Keeping existing list.")
            return

        # 过滤：只保留活跃的
        active = [i for i in instruments if i.get('instState') == 'live']
        inst_ids = sorted(i['instId'] for i in active)

        # 检查是否有变化
        if set(inst_ids) != set(self._instruments):
            old_count = len(self._instruments)
            self._instruments = inst_ids
            self._ws_mgr.set_instruments(inst_ids)
            self._ws_mgr.start()
            logger.info(f"Instrument list updated: {old_count} → {len(inst_ids)}")
        else:
            logger.info(f"Instrument list unchanged: {len(inst_ids)} instruments")

        self._last_instr_refresh = now

        # 缓存到 Redis
        if self._redis:
            try:
                self._redis.setex('okx:instruments', 21600,
                                  json.dumps(inst_ids))  # 6h TTL
            except Exception:
                pass

    # ---- 健康检查 ----

    def _health_loop(self):
        """后台健康检查线程"""
        while self._running:
            time.sleep(30)

            # 检查 WS 连接状态
            stats = self._ws_mgr.get_stats()
            dead_shards = [s for s in stats.get('shards', []) if not s.get('connected')]
            if dead_shards:
                logger.warning(f"Dead shards detected: {[s['shard_id'] for s in dead_shards]}")

            # 定期刷新合约列表
            self._refresh_instruments()

    # ---- 主循环 ----

    def _main_loop(self):
        """主循环：定时刷新合约 + 定时 flush + 日志统计"""
        while self._running:
            time.sleep(60)
            self._refresh_instruments()

            # 日志统计
            with self._stats_lock:
                stats = dict(self._stats)

            pending = self._tick_writer.pending_count + self._book_writer.pending_count
            logger.info(
                f"OKX Monitor — tickers={stats['ticker_count']}, "
                f"books={stats['book_count']}, trades={stats['trade_count']}, "
                f"funding={stats['fund_count']}, alerts={stats['alert_count']}, "
                f"pending={pending}, instruments={len(self._instruments)}"
            )

    # ---- PID 管理 ----

    def _write_pid(self):
        try:
            self._pid_file.write_text(str(os.getpid()), encoding='utf-8')
        except Exception:
            pass

    def _remove_pid(self):
        try:
            self._pid_file.unlink(missing_ok=True)
        except Exception:
            pass

    @staticmethod
    def is_running() -> bool:
        pid_file = OKX_PID_DIR / 'okx_monitor.pid'
        if not pid_file.exists():
            return False
        try:
            pid = int(pid_file.read_text(encoding='utf-8').strip())
            # Windows: 用 tasklist 检查
            import subprocess
            result = subprocess.run(['tasklist', '/FI', f'PID eq {pid}'],
                                    capture_output=True, text=True, timeout=5)
            return str(pid) in result.stdout
        except Exception:
            return False

    # ---- 统计 ----

    def _log_summary(self):
        with self._stats_lock:
            stats = dict(self._stats)
        elapsed = (datetime.now(timezone.utc) -
                   datetime.fromisoformat(stats['start_time'])).total_seconds() if stats['start_time'] else 0
        logger.info(f"Session summary — duration={elapsed:.0f}s, "
                     f"tickers={stats['ticker_count']}, books={stats['book_count']}, "
                     f"trades={stats['trade_count']}, funding={stats['fund_count']}, "
                     f"alerts={stats['alert_count']}")

    def get_status(self) -> dict:
        with self._stats_lock:
            stats = dict(self._stats)
        ws_stats = self._ws_mgr.get_stats()
        return {
            'running': self._running,
            'instruments': len(self._instruments),
            'pending_writes': {
                'tick':  self._tick_writer.pending_count,
                'book':  self._book_writer.pending_count,
                'trade': self._trade_writer.pending_count,
            },
            'total_writes': {
                'tick':  self._tick_writer.total_written,
                'book':  self._book_writer.total_written,
                'trade': self._trade_writer.total_written,
                'fund':  self._fund_writer.total_written,
            },
            'alerts': stats.get('alert_count', 0),
            'websocket': ws_stats,
            'start_time': stats.get('start_time'),
        }


# ================================================================
# 入口
# ================================================================

def main():
    monitor = OKXFuturesMonitor()

    # 信号处理（优雅退出）
    def _sig_handler(signum, frame):
        logger.info(f"Signal {signum} received, stopping...")
        monitor.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT,  _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)

    monitor.start()


if __name__ == '__main__':
    main()
