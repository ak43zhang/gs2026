"""
OKX 合约监控 — OKX API 客户端

功能：
1. fetch_instruments()     — REST 获取全量合约列表
2. subscribe_tickers()     — 订阅 tickers 频道
3. subscribe_books()       — 订阅 books50 频道
4. subscribe_trades()      — 订阅 trades 频道
5. subscribe_funding()     — 订阅 funding-rate 频道

OKX WebSocket 订阅格式（每连接最多100频道）：
    {"op": "subscribe", "args": [{"channel": "tickers", "instId": "BTC-USDT-SWAP"}]}

批次规则：
    OKX 单连接最多 100 个频道，超过则自动拆分到多连接
"""
import json
import time
import hmac
import hashlib
import base64
import logging
from datetime import datetime, timezone
from threading import Thread, Event, Lock
from typing import Dict, List, Optional, Callable

import requests
import pandas as pd
from websocket import WebSocketApp, enableTrace

from gs2026.monitor.okx.constants import (
    OKX_REST_INSTRUMENTS, OKX_WS_PUBLIC, OKX_WS_PUBLIC_ALT,
    InstType, MONITORED_INST_TYPES, DEFAULT_CHANNELS,
    MAX_CHANNELS_PER_CONN, WS_PING_INTERVAL, WS_MAX_RECONNECT,
    logger, OKX_DATA_DIR
)

# 开发阶段可开启 WebSocket 调试
# enableTrace(True)


# ================================================================
# REST 客户端：获取合约列表
# ================================================================

def fetch_instruments(inst_type: str = None, uly: str = None,
                      timeout: int = 15) -> list:
    """从 OKX REST API 获取合约列表

    Args:
        inst_type: 合约类型过滤 (SWAP/FUTURES/OPTION/SPOT)，None=全部
        uly:      标的过滤，如 "BTC-USDT"
        timeout:   请求超时秒数

    Returns:
        list[dict] — 每项为 OKX 原始 instrument 对象
    """
    params = {}
    if inst_type:
        params['instType'] = inst_type
    if uly:
        params['uly'] = uly

    headers = {
        'User-Agent': 'gs2026-okx-monitor/1.0',
        'Accept': 'application/json',
    }

    try:
        resp = requests.get(
            OKX_REST_INSTRUMENTS,
            params=params,
            headers=headers,
            timeout=timeout
        )
        resp.raise_for_status()
        data = resp.json()

        if data.get('code') != '0':
            logger.error(f"OKX API error: {data.get('msg')}")
            return []

        instruments = data.get('data', [])
        logger.info(f"Fetched {len(instruments)} instruments (instType={inst_type})")
        return instruments

    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to fetch instruments: {e}")
        return []


def fetch_all_derivatives() -> list:
    """获取所有衍生品合约（SWAP + FUTURES + OPTION）"""
    all_inst = []
    for inst_type in [InstType.SWAP, InstType.FUTURES, InstType.OPTION]:
        insts = fetch_instruments(inst_type=inst_type.value)
        all_inst.extend(insts)
        time.sleep(0.3)  # 礼貌间隔

    # 去重（按 instId）
    seen = set()
    unique = []
    for inst in all_inst:
        iid = inst.get('instId')
        if iid and iid not in seen:
            seen.add(iid)
            unique.append(inst)

    logger.info(f"Total unique derivatives: {len(unique)} "
                f"(SWAP={sum(1 for i in unique if i.get('instType')=='SWAP')}, "
                f"FUTURES={sum(1 for i in unique if i.get('instType')=='FUTURES')}, "
                f"OPTION={sum(1 for i in unique if i.get('instType')=='OPTION')})")
    return unique


def instruments_to_dataframe(instruments: list) -> pd.DataFrame:
    """将 OKX instrument 列表转为 DataFrame（便于存储分析）"""
    if not instruments:
        return pd.DataFrame()

    df = pd.DataFrame(instruments)
    # 标准化列名
    col_map = {
        'instId': 'inst_id',
        'instType': 'inst_type',
        'uly': 'uly',
        'settleCcy': 'settle_ccy',
        'ccy': 'ccy',
        'tickSz': 'tick_sz',
        'lotSz': 'lot_sz',
        'minSz': 'min_sz',
        'ctType': 'ct_type',
        'ctVal': 'ct_val',
        'optType': 'opt_type',
        'stk': 'stk',
        'listTime': 'list_time',
        'expTime': 'expire_time',
        'lever': 'lever',
        'instState': 'inst_state',
        'vol24h': 'vol_24h',
        'vol24h_quote': 'turnover_24h',
        'oi': 'open_interest',
        'fundingRate': 'funding_rate',
        'nextFundingTime': 'next_funding_time',
        'markPx': 'mark_px',
        'lastSz': 'last_sz',
    }
    df = df.rename(columns=col_map)
    return df


# ================================================================
# WebSocket 客户端
# ================================================================

class OKXWebSocketClient:
    """OKX WebSocket 公共频道客户端

    一个客户端实例管理一条 WebSocket 连接（最多100个订阅频道）
    当订阅数超过 100 时，自动创建多个连接（分片）

    Usage:
        client = OKXWebSocketClient(channels=["tickers", "books50"])
        client.set_instruments(["BTC-USDT-SWAP", "ETH-USDT-SWAP", ...])
        client.on_ticker = callback_fn   # 注册 ticker 回调
        client.on_book   = callback_fn   # 注册 orderbook 回调
        client.start()                   # 连接 + 订阅
    """

    def __init__(self, shard_id: int, channels: List[str],
                 on_ticker: Callable = None,
                 on_book: Callable = None,
                 on_trade: Callable = None,
                 on_funding: Callable = None,
                 on_error: Callable = None):
        self.shard_id      = shard_id
        self.channels      = channels
        self.instruments   = []
        self._subscribed   = set()

        # 回调
        self.on_ticker  = on_ticker
        self.on_book    = on_book
        self.on_trade   = on_trade
        self.on_funding = on_funding
        self.on_error   = on_error

        # WebSocket 对象
        self._ws        = None
        self._running   = False
        self._stop_evt  = Event()
        self._lock      = Lock()

        # 统计
        self._msg_count  = 0
        self._last_pong  = time.time()
        self._connected  = False

    def set_instruments(self, instruments: List[str]):
        """设置订阅的合约列表"""
        with self._lock:
            self.instruments = list(instruments)

    @property
    def ws_url(self) -> str:
        return OKX_WS_PUBLIC

    def _on_open(self, ws):
        logger.info(f"[Shard {self.shard_id}] WebSocket connected")
        self._connected = True
        self._do_subscribe()

    def _on_message(self, ws, raw_msg: str):
        try:
            msg = json.loads(raw_msg)
        except json.JSONDecodeError:
            logger.warning(f"[Shard {self.shard_id}] Non-JSON message: {raw_msg[:200]}")
            return

        self._msg_count += 1

        # 订阅确认
        if msg.get('event') == 'subscribe':
            logger.debug(f"[Shard {self.shard_id}] Subscribed: {msg.get('arg')}")
            return

        # 错误消息
        if msg.get('event') == 'error':
            err_msg = msg.get('msg', 'unknown error')
            logger.error(f"[Shard {self.shard_id}] WS error: {err_msg}")
            if self.on_error:
                self.on_error(self.shard_id, err_msg)
            return

        # 心跳响应
        if msg.get('event') == 'pong':
            self._last_pong = time.time()
            return

        # 数据消息 — 按 arg.channel 分发
        arg   = msg.get('arg', {})
        chan  = arg.get('channel', '')
        inst  = arg.get('instId', '')
        data  = msg.get('data', [])

        if not data:
            return

        try:
            if chan == 'tickers':
                if self.on_ticker:
                    for item in data:
                        self.on_ticker(inst, item)
            elif chan in ('books', 'books50'):
                if self.on_book:
                    for item in data:
                        self.on_book(inst, item, chan)
            elif chan == 'trades':
                if self.on_trade:
                    for item in data:
                        self.on_trade(inst, item)
            elif chan == 'funding-rate':
                if self.on_funding:
                    for item in data:
                        self.on_funding(inst, item)
        except Exception as e:
            logger.error(f"[Shard {self.shard_id}] Callback error [{chan}/{inst}]: {e}")

    def _on_error(self, ws, error):
        logger.error(f"[Shard {self.shard_id}] WS error: {error}")
        if self.on_error:
            self.on_error(self.shard_id, str(error))

    def _on_close(self, ws, code, reason):
        logger.warning(f"[Shard {self.shard_id}] WS closed: code={code}, reason={reason}")
        self._connected = False
        if self._running and not self._stop_evt.is_set():
            logger.info(f"[Shard {self.shard_id}] Reconnecting in {WS_RECONNECT_DELAY}s...")
            time.sleep(WS_RECONNECT_DELAY)
            if not self._stop_evt.is_set():
                self._connect()

    def _on_ping(self, ws, data):
        # OKX 要求收到 ping 后回复 pong
        ws.send(json.dumps({"pong": int(time.time() * 1000)}))

    def _do_subscribe(self):
        """批量订阅所有频道+合约"""
        with self._lock:
            insts = list(self.instruments)

        if not insts:
            logger.warning(f"[Shard {self.shard_id}] No instruments to subscribe")
            return

        # OKX 单连接最多 100 个订阅
        # 每个 channel × instId 算一个订阅
        total_subs = len(self.channels) * len(insts)
        if total_subs > MAX_CHANNELS_PER_CONN:
            logger.warning(
                f"[Shard {self.shard_id}] {total_subs} subscriptions > {MAX_CHANNELS_PER_CONN} "
                f"per connection limit. Please split instruments."
            )

        args = []
        for inst in insts:
            for chan in self.channels:
                args.append({"channel": chan, "instId": inst})

        sub_msg = {"op": "subscribe", "args": args}
        self._ws.send(json.dumps(sub_msg))
        self._subscribed = set(insts)
        logger.info(f"[Shard {self.shard_id}] Subscribed {len(args)} channel×instrument pairs")

    def _connect(self):
        self._ws = WebSocketApp(
            self.ws_url,
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close,
            on_ping=self._on_ping,
        )
        self._ws.run_forever(
            ping_interval=WS_PING_INTERVAL,
            ping_timeout=10,
        )

    def start(self):
        """启动 WebSocket 连接（后台线程）"""
        if self._running:
            logger.warning(f"[Shard {self.shard_id}] Already running")
            return
        self._running = True
        self._stop_evt.clear()
        t = Thread(target=self._connect, daemon=True, name=f"okx-ws-shard{self.shard_id}")
        t.start()
        logger.info(f"[Shard {self.shard_id}] Starting WebSocket client...")

    def stop(self):
        """停止 WebSocket 连接"""
        self._running = False
        self._stop_evt.set()
        if self._ws:
            self._ws.close()
        logger.info(f"[Shard {self.shard_id}] WebSocket stopped")

    def get_stats(self) -> dict:
        return {
            'shard_id': self.shard_id,
            'connected': self._connected,
            'running': self._running,
            'msg_count': self._msg_count,
            'last_pong_ago': time.time() - self._last_pong if self._connected else None,
            'instruments': len(self.instruments),
            'channels': len(self.channels),
        }


# ================================================================
# 分片管理器：当订阅数超过单连接限制时自动分片
# ================================================================

class OKXWebSocketManager:
    """管理多个 WebSocket 连接分片

    自动根据订阅数计算需要的分片数，并均匀分配合约。
    单连接最大订阅数 = MAX_CHANNELS_PER_CONN (OKX 限制 100)
    """

    def __init__(self, channels: List[str],
                 on_ticker: Callable = None,
                 on_book: Callable = None,
                 on_trade: Callable = None,
                 on_funding: Callable = None,
                 on_error: Callable = None):
        self.channels      = channels
        self.on_ticker     = on_ticker
        self.on_book       = on_book
        self.on_trade      = on_trade
        self.on_funding    = on_funding
        self.on_error      = on_error

        self._shards: List[OKXWebSocketClient] = []
        self._instruments: List[str] = []
        self._running = False

    def set_instruments(self, instruments: List[str]):
        """设置订阅合约并自动分片"""
        self._instruments = list(instruments)
        self._create_shards()

    def _create_shards(self):
        """根据订阅数计算需要的分片数并创建客户端"""
        # 先停旧分片
        self.stop()

        insts = self._instruments
        if not insts:
            return

        total_subs = len(self.channels) * len(insts)
        n_shards = max(1, (total_subs + MAX_CHANNELS_PER_CONN - 1) // MAX_CHANNELS_PER_CONN)

        # 均匀分配
        insts_per_shard = (len(insts) + n_shards - 1) // n_shards

        self._shards = []
        for i in range(n_shards):
            start = i * insts_per_shard
            end   = min(start + insts_per_shard, len(insts))
            shard_insts = insts[start:end]

            client = OKXWebSocketClient(
                shard_id=i,
                channels=self.channels,
                on_ticker=self.on_ticker,
                on_book=self.on_book,
                on_trade=self.on_trade,
                on_funding=self.on_funding,
                on_error=self._on_shard_error,
            )
            client.set_instruments(shard_insts)
            self._shards.append(client)

        logger.info(f"Created {n_shards} shard(s) for {len(insts)} instruments "
                     f"({total_subs} total subscriptions)")

    def _on_shard_error(self, shard_id: int, error: str):
        if self.on_error:
            self.on_error(shard_id, error)

    def start(self):
        """启动所有分片"""
        if self._running:
            return
        self._running = True
        for shard in self._shards:
            shard.start()
            time.sleep(0.5)  # 错开连接时间，避免集中

    def stop(self):
        """停止所有分片"""
        for shard in self._shards:
            shard.stop()
        self._shards.clear()
        self._running = False

    def get_stats(self) -> dict:
        return {
            'running': self._running,
            'n_shards': len(self._shards),
            'n_instruments': len(self._instruments),
            'shards': [s.get_stats() for s in self._shards],
        }
