# OKX 全合约实时监控 — 完整解决方案

> **版本: v1.0**  
> **日期: 2026-12-02**  
> **状态: 已实现，待 MySQL 建表 + 端到端验证**  
> **监控标的:** OKX 交易所全部衍生品合约（SWAP + FUTURES + OPTION）  
> **实时性:** WebSocket 推送（100ms 级延迟）

---

## 一、需求分析

### 1.1 监控范围

| 合约类型 | OKX 代码 | 说明 | 预估数量 |
|---------|---------|------|---------|
| 永续合约 | SWAP | 无到期日，资金费率结算 | ~60-80 |
| 交割合约 | FUTURES | 周/次周/季度/次季度 | ~80-120 |
| 期权 | OPTION | BTC/ETH 期权链 | ~1000+ |
| **合计** | | | **~1200+** |

### 1.2 监控指标

| 指标 | 频道 | 频率 | 存储 |
|------|------|------|------|
| 最新价 / 24h 涨跌 / 最高最低 / 成交量 | `tickers` | 100ms | 日表 |
| 50 档深度 | `books50` | 100ms | 日表 |
| 实时成交 | `trades` | 实时 | 日表 |
| 资金费率 | `funding-rate` | 8h | 日表 |
| 持仓量 | tickers 字段 | 100ms | 日表 |

### 1.3 异常检测

- 价格 1 分钟异动 > ±3% → 告警
- 成交量突增 > 5 倍均值 → 告警
- 持仓 1 小时变化 > ±10% → 告警
- 资金费率绝对值 > 1% → 告警（套利机会提示）
- 深度失衡 > 70% → 告警
- 跨期价差异常 → 套利机会提示

### 1.4 集成要求

- 复用项目现有 MySQL（`192.168.0.103:3306/gs`）
- 复用项目现有 Redis（`localhost:6379`）
- 通过调度中心 `sys_scheduler_task` 注册为任务 `monitor_okx_futures`
- 通过调度中心 Web UI 启停控制
- 通过 `AlertManager` 多渠道告警

---

## 二、架构设计

```
┌─────────────────────────────────────────────────────────────────────┐
│                    http://localhost:8080/okx                         │
│                   okx_monitor.html（前端监控面板）                   │
│                                                                     │
│  📊 行情总览  │  📈 涨幅榜  │  💰 资金费率  │  📦 持仓量  │  🔀 跨期套利  │  ⚠️ 告警  │
└───────────────────────────┬─────────────────────────────────────────┘
                            │ REST API (15s 轮询)
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│              routes/okx_monitor.py (Blueprint)                      │
│              /api/okx/* — 10 个 REST 端点                           │
│  /status  /instruments  /tickers  /top_movers  /funding_rate       │
│  /oi_ranking  /spread_analysis  /alerts  /start  /stop             │
└───────────────────────────┬─────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│              SchedulerCenter (调度中心管理)                         │
│              task_id: monitor_okx_futures                           │
│              ProcessManager → 启停子进程 + PID 管理                 │
│              HeartbeatScanner → 15s 进程存活扫描                    │
└───────────────────────────┬─────────────────────────────────────────┘
                            │ subprocess.Popen
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│              monitor/okx/monitor.py (主进程)                        │
│                                                                     │
│  ┌─────────────────┐  ┌──────────────────┐  ┌─────────────────┐   │
│  │OKXWebSocketMgr  │  │ 数据写入器        │  │ 异常检测器       │   │
│  │多分片WS管理     │→│ Tick/Book/Trade  │→│ 滑动窗口统计     │   │
│  │自动分片(≤100)   │  │ 批量缓冲写入MySQL │  │ Redis+MySQL告警  │   │
│  └─────────────────┘  └──────────────────┘  └─────────────────┘   │
│           │                                                         │
│           ▼                                                         │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │ OKX WebSocket Public API (无需API Key)                       │   │
│  │ wss://ws.okx.com:8443/public                                 │   │
│  │ 订阅: tickers + books50 + trades (+ funding-rate)            │   │
│  │ 自动重连 + 心跳保活 + 多分片(>100订阅时)                     │   │
│  └─────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────┘
                            │
              ┌─────────────┼─────────────┐
              ▼             ▼             ▼
         ┌────────┐    ┌────────┐    ┌────────┐
         │ MySQL  │    │ Redis  │    │ 文件系统│
         │gs数据库│    │6379    │    │pids/logs│
         └────────┘    └────────┘    └────────┘
```

### 2.1 WebSocket 分片策略

OKX 单连接最多订阅 100 个频道。当前 OKX 衍生品约 1200+ 个合约 × 3 个频道 = ~3600 订阅：

```
3600 订阅 ÷ 100 = 36 个 WebSocket 连接（分片）
每个分片 ≈ 33 个合约 × 3 频道 = 99 订阅
```

分片管理器 `OKXWebSocketManager` 自动计算分片数并均匀分配。

### 2.2 数据流

```
OKX WS 推送
    │
    ├── tickers ──→ parse_ticker() ──→ OKXTickWriter ──→ MySQL (okx_futures_tick_{date})
    │                     │
    │                     └──→ OKXAnomalyDetector ──→ Redis pub/sub + MySQL (okx_alert_log)
    │
    ├── books50 ─→ parse_book() ──→ OKXBookWriter ──→ MySQL (okx_futures_book_{date})
    │                      │
    │                      └──→ OKXAnomalyDetector (深度失衡检测)
    │
    ├── trades ──→ parse_trade() ──→ OKXTradeWriter ──→ MySQL (okx_futures_trade_{date})
    │
    └── funding-rate ─→ parse_funding() ──→ OKXFundingWriter ──→ MySQL (okx_funding_rate_{date})
```

---

## 三、数据模型

### 3.1 静态表

**`okx_instrument`** — 合约元信息（每日刷新）

| 字段 | 类型 | 说明 |
|------|------|------|
| inst_id | VARCHAR(64) PK | OKX 合约ID，如 BTC-USDT-SWAP |
| inst_type | VARCHAR(16) | SWAP/FUTURES/OPTION |
| uly | VARCHAR(32) | 标的 |
| ct_type | VARCHAR(16) | linear/inverse |
| tick_sz | VARCHAR(32) | 最小价格变动 |
| lot_sz | VARCHAR(32) | 最小交易单位（张） |
| lever | VARCHAR(32) | 最大杠杆 |
| expTime | BIGINT | 到期时间戳（SWAP为空） |
| vol24h | NUMERIC | 24h成交量 |
| oi | NUMERIC | 持仓量 |
| funding_rate | FLOAT | 资金费率 |
| inst_state | VARCHAR(16) | live/suspend |
| is_monitored | BOOL | 是否监控 |
| raw_data | JSON | 原始API响应 |

**`okx_alert_log`** — 异常告警记录

| 字段 | 类型 | 说明 |
|------|------|------|
| inst_id | VARCHAR(64) | 合约ID |
| alert_type | VARCHAR(32) | 异常类型 |
| alert_level | VARCHAR(16) | info/warning/critical |
| alert_ts | DATETIME | 告警时间 |
| payload | TEXT | JSON 详情 |

### 3.2 日表（按日期分区）

所有日表自动创建，使用 `COMPRESSED` 行格式节省空间。

**`okx_futures_tick_{yyyyMMdd}`** — ticker 快照

| 字段 | 类型 | 说明 |
|------|------|------|
| inst_id | VARCHAR(64) | 合约ID |
| ts | BIGINT | 系统时间戳(ms) |
| exchange_ts | BIGINT | 交易所时间戳(ms) |
| last | NUMERIC | 最新价 |
| open_24h / high_24h / low_24h | NUMERIC | 24h 开高低 |
| volume_24h / volume_ccy_24h | NUMERIC | 24h 成交量/成交额 |
| open_24h_pct | FLOAT | 24h 涨跌幅% |
| oi / oi_24h_pct | NUMERIC/FLOAT | 持仓量/变化% |
| funding_rate / next_funding_ts | FLOAT/BIGINT | 资金费率 |
| mark_px / mark_px_24h_pct | NUMERIC/FLOAT | 标记价格 |
| bid_px/ask_px / bid_sz/ask_sz | NUMERIC | 最优买卖盘 |
| raw_data | JSON | 原始响应 |

**`okx_futures_book_{yyyyMMdd}`** — 50档深度（展开）

| 字段 | 类型 | 说明 |
|------|------|------|
| inst_id | VARCHAR(64) | 合约ID |
| ts | BIGINT | 时间戳(ms) |
| side | VARCHAR(8) | bid/ask |
| px | NUMERIC | 价格 |
| sz | NUMERIC | 数量（张） |
| level | INT | 档位 |

**`okx_futures_trade_{yyyyMMdd}`** — 成交记录

| 字段 | 类型 | 说明 |
|------|------|------|
| trade_id | VARCHAR(64) | 成交ID（唯一） |
| inst_id | VARCHAR(64) | 合约ID |
| ts | BIGINT | 成交时间戳(ms) |
| px | NUMERIC | 成交价 |
| sz | NUMERIC | 成交数量 |
| side | VARCHAR(8) | buy/sell |
| open | VARCHAR(8) | open/close/unknown |

**`okx_funding_rate_{yyyyMMdd}`** — 资金费率

| 字段 | 类型 | 说明 |
|------|------|------|
| inst_id | VARCHAR(64) | 合约ID |
| funding_rate | FLOAT | 资金费率 |
| realized_rate | FLOAT | 已实现利率 |
| funding_time | BIGINT | 结算时间戳 |

---

## 四、代码结构

```
src/gs2026/monitor/okx/
├── __init__.py              # 模块初始化
├── constants.py             # OKX API 常量、配置、阈值
├── models.py                # SQLAlchemy ORM 模型（静态表 + 动态日表工厂）
├── okx_client.py            # OKX API 客户端
│   ├── fetch_instruments()      # REST 获取合约列表
│   ├── fetch_all_derivatives()  # 获取全部 SWAP+FUTURES+OPTION
│   ├── OKXWebSocketClient       # 单分片 WebSocket 客户端
│   └── OKXWebSocketManager      # 多分片管理器（自动分片）
├── data_writer.py           # 数据写入器
│   ├── get_today_tables()       # 获取当日 ORM 类
│   ├── ensure_tables()          # 自动创建当日表
│   ├── OKXTickWriter            # ticker 批量写入
│   ├── OKXBookWriter            # 深度批量写入
│   ├── OKXTradeWriter           # 成交批量写入
│   ├── OKXFundingWriter         # 资金费率写入
│   └── parse_ticker/book/trade/funding()  # 数据解析器
├── anomaly_detector.py      # 异常检测
│   ├── _RollingWindow           # 滑动窗口统计
│   └── OKXAnomalyDetector       # 检测器（价格/成交量/OI/费率/深度）
└── monitor.py               # 主监控器
    └── OKXFuturesMonitor        # 整合所有组件的主类

src/gs2026/dashboard2/
├── routes/
│   └── okx_monitor.py       # REST API（10个端点）
├── templates/
│   └── okx_monitor.html     # 前端监控面板（完整 SPA）
└── core/
    ├── app_factory.py       # 新增 /okx 路由
    └── blueprint_registry.py # 注册 okx_bp

scripts/
├── init_okx_tables.py       # MySQL 表初始化脚本
└── init_scheduler_tables.py # 更新：新增 monitor_okx_futures 任务
```

---

## 五、API 端点清单

| 方法 | 端点 | 说明 |
|------|------|------|
| GET | `/api/okx/status` | 监控器运行状态（连接数/写入量/告警数） |
| GET | `/api/okx/instruments` | 合约列表（支持 inst_type/state 过滤） |
| GET | `/api/okx/tickers` | 最新 ticker 快照（支持排序/过滤/搜索） |
| GET | `/api/okx/tickers/<inst_id>` | 单个合约最新快照 |
| GET | `/api/okx/top_movers` | 涨跌幅排行（gainers/losers） |
| GET | `/api/okx/funding_rate` | 资金费率排行 |
| GET | `/api/okx/oi_ranking` | 持仓量排行 |
| GET | `/api/okx/spread_analysis` | 跨期价差分析 |
| GET | `/api/okx/alerts` | 最近异常告警 |
| POST | `/api/okx/start` | 启动监控（通过调度器） |
| POST | `/api/okx/stop` | 停止监控 |

---

## 六、前端页面功能

访问 `http://localhost:8080/okx`

| 标签页 | 功能 |
|--------|------|
| 📊 行情总览 | 全部合约实时快照，支持按类型/排序/搜索过滤，显示涨跌幅/成交量/OI/资金费率 |
| 📈 涨幅榜 | 24h 涨幅榜 + 跌幅榜，分开展示 |
| 💰 资金费率 | 资金费率排行，极端费率高亮提示套利机会 |
| 📦 持仓量 | OI 排行，带 OI 24h 变化率 |
| 🔀 跨期套利 | 同品种不同到期日合约价差分析（自动识别正套/反套机会） |
| ⚠️ 异常告警 | 实时异常告警列表，按级别过滤（info/warning/critical） |

**自动刷新：**
- 行情总览 + 连接状态：每 15 秒
- 资金费率 + 持仓量 + 跨期套利：每 60 秒
- 异常告警：每 30 秒

---

## 七、部署步骤

### Step 1：安装依赖

```bash
cd F:\pyworkspace2026\gs2026
.venv\Scripts\pip.exe install websocket-client requests
```

> `websocket-client` 和 `requests` 已在环境中（确认：websocket-client 1.8.0, requests 已安装）

### Step 2：MySQL 建表

```bash
cd F:\pyworkspace2026\gs2026
.\.venv\Scripts\python.exe scripts\init_okx_tables.py
```

该脚本创建：
- `okx_instrument`（静态表）
- `okx_alert_log`（静态表）
- `okx_futures_tick_{today}`（日表）
- `okx_futures_book_{today}`（日表）
- `okx_futures_trade_{today}`（日表）
- `okx_funding_rate_{today}`（日表）

> 日表会在程序启动时自动检查并创建，无需手动执行。

### Step 3：注册调度任务

执行 `scripts/init_scheduler_tables.py`（已包含 `monitor_okx_futures` 任务），或在 MySQL 中手动插入：

```sql
INSERT INTO sys_scheduler_task 
  (id, name, category, script_path, module_name, cron_expr, description,
   enabled, auto_restart, timeout_sec, heartbeat_timeout_sec, max_retry, retry_delay_sec, depends_on, sort_order)
VALUES
  ('monitor_okx_futures', 'OKX合约实时监控', 'collection',
   'src/gs2026/monitor/okx/monitor.py', 'gs2026.monitor.okx.monitor',
   '*/5 * * * *', '24h持续运行(加密货币)', 1, 1, 86400, 120, 3, 10, '', 8);
```

### Step 4：在调度中心启用

访问 `http://localhost:8080/scheduler`：
1. 找到任务 `monitor_okx_futures`
2. 确认 Enabled 开关已打开
3. 点击「▶ 运行」立即启动

或通过 API：
```bash
curl -X POST http://localhost:8080/api/scheduler/restart \
  -H "Content-Type: application/json" \
  -d '{"task_id": "monitor_okx_futures"}'
```

### Step 5：验证

```bash
# 检查进程是否运行
tasklist /FI "IMAGENAME eq python.exe" /FO LIST

# 检查 PID 文件
type scripts\pids\okx_monitor.pid

# 检查数据写入
curl http://localhost:8080/api/okx/status
curl http://localhost:8080/api/okx/tickers?limit=5
```

---

## 八、关键参数调优

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `MAX_CHANNELS_PER_CONN` | 100 | OKX 单连接订阅上限 |
| `WS_PING_INTERVAL` | 15s | WebSocket 心跳间隔 |
| `WS_RECONNECT_DELAY` | 5s | 断线重连延迟 |
| `WS_MAX_RECONNECT` | 10 | 最大连续重连次数 |
| `buffer_size` | 200 | 写入缓冲条数 |
| `flush_interval` | 3s | 写入刷新间隔 |
| `instrument_refresh_hours` | 6 | 合约列表刷新间隔 |
| `heartbeat_timeout_sec` | 120 | 心跳超时（调度中心用） |

---

## 九、异常处理

| 场景 | 处理策略 |
|------|---------|
| WebSocket 断连 | 自动重连（指数退避，最多 10 次） |
| 单分片故障 | 其他分片继续运行，告警通知 |
| MySQL 写入失败 | 记录错误日志，内存缓冲积压（不超过内存） |
| MySQL 不可用 | 降级：数据暂存内存，恢复后批量写入 |
| Redis 不可用 | 非致命：跳过 Redis 推送，MySQL 告警仍写入 |
| 合约退市 | 下次刷新合约列表时自动移除 |
| 新合约上线 | 下次刷新时自动添加 |
| 监控进程崩溃 | 调度中心 HeartbeatScanner 检测到后自动重启 |
| PID 复用 | 进程名交叉验证，防止误杀 |

---

## 十、性能预估

基于 OKX 衍生品约 1200 个合约 × 3 频道 = 3600 订阅：

| 指标 | 预估 | 说明 |
|------|------|------|
| WebSocket 连接数 | 36 | 3600 ÷ 100 |
| 单连接带宽 | ~50 KB/s | 每条消息约 500 字节 |
| 总带宽 | ~1.8 MB/s | 36 × 50 KB/s |
| ticker 写入速率 | ~1200 条/100ms | 每个合约每秒约 10 条 |
| 日存储（tick 表） | ~100 MB/天 | 按 1000 万条 × 200 字节 |
| 日存储（book 表） | ~500 MB/天 | 1200 合约 × 50 档 × 2 方向 × 86400 秒 × 100 字节 |
| 日存储（trade 表） | ~200 MB/天 | 按日均 2000 万条成交 |
| **合计** | **~800 MB/天** | 可接受 |

> 注：实际 book 和 trade 数据量取决于市场活跃度。可通过调整订阅频道控制。

---

## 十一、版本迭代日志

| 版本 | 日期 | 变更内容 |
|------|------|---------|
| v1.0 | 2026-12-02 | 初始版本：WebSocket 全合约监控 + MySQL 存储 + 异常检测 + REST API + 前端面板 + 调度中心集成 |

---

## 十二、文件变更清单

### 新增代码文件

| 文件 | 说明 | 行数（约） |
|------|------|-----------|
| `src/gs2026/monitor/okx/__init__.py` | 模块初始化 | 3 |
| `src/gs2026/monitor/okx/constants.py` | 常量/配置/阈值 | 130 |
| `src/gs2026/monitor/okx/models.py` | ORM 模型（5张表） | 260 |
| `src/gs2026/monitor/okx/okx_client.py` | WebSocket 客户端 + 分片管理 | 330 |
| `src/gs2026/monitor/okx/data_writer.py` | 批量写入器 + 解析器 | 280 |
| `src/gs2026/monitor/okx/anomaly_detector.py` | 滑动窗口异常检测 | 200 |
| `src/gs2026/monitor/okx/monitor.py` | 主监控器 | 290 |
| `src/gs2026/dashboard2/routes/okx_monitor.py` | REST API（10端点） | 320 |
| `src/gs2026/dashboard2/templates/okx_monitor.html` | 前端监控面板 | 550 |
| `scripts/init_okx_tables.py` | MySQL 表初始化 | 80 |

### 修改文件

| 文件 | 修改内容 |
|------|---------|
| `src/gs2026/dashboard2/core/app_factory.py` | 新增 `/okx` 路由 |
| `src/gs2026/dashboard2/core/blueprint_registry.py` | 注册 `okx_bp` |
| `src/gs2026/dashboard2/core/initializer.py` | 初始化 OKX 监控表 |
| `scripts/init_scheduler_tables.py` | 新增 `monitor_okx_futures` 任务 |

---

## 十三、后续增强方向

1. **WebSocket 私有频道** — 如需账户信息（持仓/余额），需添加 API Key 签名
2. **期权链 Greeks 实时计算** — Delta/Gamma/Vega 等风险指标
3. **K 线存储** — 订阅 `candle1m`/`candle5m` 频道，存储 OHLCV
4. **爆仓数据监控** — 订阅 `liquidation-orders` 频道（如有）
5. **Telegram/Discord 告警推送** — 对接 AlertManager 多渠道
6. **Prometheus 指标导出** — `/metrics` 端点，供 Grafana 监控
7. **历史数据回填** — 启动时回填最近 N 天 ticker 数据（OKX REST `/api/v5/market/history-tickers`）
8. **多交易所对比** — 接入 Binance/Bybit 做跨所价差
