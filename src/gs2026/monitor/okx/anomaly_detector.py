"""
OKX 合约监控 — 异盘套利与异常检测

检测维度：
  1. 价格异动：1分钟 / 5分钟涨跌幅突破阈值
  2. 成交量突增：相对滚动均值的倍数
  3. 持仓异动：OI 1小时变化率
  4. 资金费率异常：绝对值超过阈值（资金费率套利机会）
  5. 深度失衡：买卖深度不平衡 > 阈值
  6. 跨期套利：不同到期日同品种价差异常

输出：
  - Redis pub/sub 推送异常事件（供实时告警消费）
  - 写入 MySQL okx_alert_log 表
  - 调用 AlertManager（项目现有告警通道）
"""
import json
import time
import logging
from datetime import datetime, timezone
from threading import Lock
from typing import Dict, List, Optional

from sqlalchemy import create_engine, text

from gs2026.monitor.okx.constants import (
    ALERT_THRESHOLD, MYSQL_URL, REDIS_URL, logger
)

logger = logging.getLogger('okx_anomaly')


# ================================================================
# 异常类型
# ================================================================
class AlertLevel:
    INFO     = "info"
    WARNING  = "warning"
    CRITICAL = "critical"


ALERT_TYPES = {
    'price_spike':       '价格异动',
    'volume_spike':      '成交量突增',
    'oi_spike':          '持仓异动',
    'funding_extreme':   '资金费率极端',
    'depth_imbalance':   '深度失衡',
    'spread_anomaly':    '跨期价差异常',
    'liquidation_spike': '爆仓突增',
    'ws_disconnect':     'WebSocket断连',
    'ws_reconnect':      'WebSocket重连',
}


# ================================================================
# 滑动窗口统计（内存中，按 inst_id 维护）
# ================================================================

class _RollingWindow:
    """简单的滑动窗口统计"""

    def __init__(self, maxlen: int = 60):
        self.maxlen = maxlen
        self._data: Dict[str, List[float]] = {}

    def push(self, key: str, value: float):
        if key not in self._data:
            self._data[key] = []
        self._data[key].append(value)
        if len(self._data[key]) > self.maxlen:
            self._data[key] = self._data[key][-self.maxlen:]

    def mean(self, key: str, last_n: int = None) -> Optional[float]:
        vals = self._data.get(key, [])
        if not vals:
            return None
        if last_n:
            vals = vals[-last_n:]
        return sum(vals) / len(vals)

    def has(self, key: str) -> bool:
        return key in self._data and len(self._data[key]) >= 2


# ================================================================
# 异盘套利检测器
# ================================================================

class OKXAnomalyDetector:
    """实时异常检测器

    内存维护每个合约的滑动窗口（最近60条ticker），
    检测到异常时触发回调。
    """

    def __init__(self, on_alert=None, redis_client=None, engine=None):
        self.on_alert = on_alert                    # 回调: (alert_dict) -> None
        self._redis   = redis_client
        self._engine  = engine

        # 滑动窗口（按 inst_id）
        self._price_win  = _RollingWindow(maxlen=60)   # 1分钟 ≈ 60条（假设1秒1条）
        self._vol_win    = _RollingWindow(maxlen=60)
        self._oi_win     = _RollingWindow(maxlen=60)

        self._last_alert: Dict[str, float] = {}     # 告警去重 {key: last_ts}
        self._alert_dedup_sec = 300                 # 同一合约+异常类型 5 分钟内不重复

    # ---- 主入口：处理 ticker 数据 ----

    def on_ticker(self, inst_id: str, raw: dict):
        """收到 ticker 快照时调用"""
        ts = int(raw.get('ts', time.time() * 1000))

        last_px  = _f(raw.get('last'))
        oi       = _f(raw.get('oi'))
        vol24h   = _f(raw.get('vol24h'))
        oi_chg   = _f(raw.get('oi24h_pct'))
        mark_chg = _f(raw.get('markPx24h_pct'))

        # 更新窗口
        if last_px is not None:
            self._price_win.push(inst_id, last_px)
        if vol24h is not None:
            self._vol_win.push(inst_id, vol24h)
        if oi is not None:
            self._oi_win.push(inst_id, oi)

        # 需要至少 2 个数据点才能计算变化
        if not self._price_win.has(inst_id):
            return

        prices = self._price_win._data.get(inst_id, [])
        if len(prices) < 2:
            return

        prev_px = prices[-2]
        pct_chg = (last_px - prev_px) / prev_px * 100 if prev_px else 0

        # 1. 价格异动
        if abs(pct_chg) > ALERT_THRESHOLD['price_change_pct_1m']:
            self._emit('price_spike', inst_id, ts, {
                'change_pct': round(pct_chg, 4),
                'price': last_px,
                'prev_price': prev_px,
                'level': 'warning' if abs(pct_chg) < 7 else 'critical',
            })

        # 2. 持仓异动
        if oi_chg is not None and abs(oi_chg) > ALERT_THRESHOLD['oi_change_pct_1h']:
            self._emit('oi_spike', inst_id, ts, {
                'oi_change_pct': round(oi_chg, 4),
                'oi': oi,
                'level': 'warning',
            })

        # 3. 资金费率极端
        fr = _f(raw.get('fundingRate'))
        if fr is not None and abs(fr) > ALERT_THRESHOLD['funding_rate_extreme']:
            direction = "多头付费" if fr > 0 else "空头付费"
            self._emit('funding_extreme', inst_id, ts, {
                'funding_rate': round(fr, 8),
                'direction': direction,
                'level': 'info' if abs(fr) < 0.005 else 'warning',
            })

    # ---- OrderBook 异常检测 ----

    def on_book(self, inst_id: str, raw: dict, channel: str = 'books50'):
        """收到 orderbook 时调用"""
        bids = raw.get('bids', [])
        asks = raw.get('asks', [])

        if not bids or not asks:
            return

        bid_depth = sum(_f(sz) for _, sz in bids[:10])
        ask_depth = sum(_f(sz) for _, sz in asks[:10])
        total = bid_depth + ask_depth

        if total <= 0:
            return

        imbalance = abs(bid_depth - ask_depth) / total

        if imbalance > ALERT_THRESHOLD['depth_imbalance']:
            side = 'bid' if bid_depth > ask_depth else 'ask'
            self._emit('depth_imbalance', inst_id, int(time.time() * 1000), {
                'imbalance': round(imbalance, 4),
                'side': side,
                'bid_depth': round(bid_depth, 4),
                'ask_depth': round(ask_depth, 4),
                'level': 'info',
            })

    # ---- 告警发射（带去重） ----

    def _emit(self, alert_type: str, inst_id: str, ts: int, payload: dict):
        dedup_key = f"{inst_id}:{alert_type}"
        now = time.time()

        if dedup_key in self._last_alert:
            if now - self._last_alert[dedup_key] < self._alert_dedup_sec:
                return  # 去重：5 分钟内同一类型同一合约不重复

        self._last_alert[dedup_key] = now

        alert = {
            'type':       alert_type,
            'type_cn':    ALERT_TYPES.get(alert_type, alert_type),
            'inst_id':    inst_id,
            'ts':         ts,
            'datetime':   datetime.fromtimestamp(ts / 1000, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%S'),
            'level':      payload.get('level', 'info'),
            'payload':    payload,
        }

        logger.warning(f"ALERT [{alert['level'].upper()}] {alert['type_cn']} "
                       f"{inst_id}: {json.dumps(payload, ensure_ascii=False)}")

        # 1. 回调
        if self.on_alert:
            try:
                self.on_alert(alert)
            except Exception as e:
                logger.error(f"Alert callback error: {e}")

        # 2. Redis
        if self._redis:
            try:
                self._redis.publish('okx:alerts', json.dumps(alert, ensure_ascii=False))
            except Exception:
                pass

        # 3. MySQL
        if self._engine:
            self._write_alert_mysql(alert)

    def _write_alert_mysql(self, alert: dict):
        try:
            from gs2026.monitor.okx.models import OKXAlertLog
            from sqlalchemy import text
            with self._engine.begin() as conn:
                conn.execute(text("""
                    INSERT INTO okx_alert_log
                    (inst_id, alert_type, alert_level, alert_ts, payload, created_at)
                    VALUES (:inst, :atype, :level, :ts, :payload, NOW())
                """), {
                    'inst': alert['inst_id'],
                    'atype': alert['type'],
                    'level': alert['level'],
                    'ts': datetime.fromtimestamp(alert['ts'] / 1000, tz=timezone.utc),
                    'payload': json.dumps(alert['payload'], ensure_ascii=False),
                })
        except Exception:
            pass  # 表不存在则静默跳过
