---
name: quant-data-pipeline
description: 量化实时数据流水线（tick 采集 → 计算 → 存储 → 缓存 → 前端）的性能优化与架构改进。触发场景：用户提到"实时监控""tick 采集""行情数据""可转债采集""TDX""涨跌排行""盘中监控""量化数据"，或对实时数据管道做优化/排查。
---

# Quant Data Pipeline

实时数据流水线的性能优化、架构设计和调试方法论。

## 适用场景

- A股/可转债实时 tick 采集与监控
- 行情数据 → 计算衍生指标 → 存储（MySQL + Redis）→ 前端展示
- 数据源：新浪财经 API、TDX 通达信、akshare、baostock

## 架构模式

```
┌──────────┐    ──采集──>    ┌──────────┐    ──计算──>    ┌──────────┐
│ 数据源   │                │ 采集层   │                │ 计算层   │
│ (TDX/   │                │ (batch   │                │ (async   │
│ 新浪/   │                │  fetch)  │                │ derived) │
│ akshare)│                └────┬─────┘                └────┬─────┘
└──────────┘                     │                           │
                          ──缓存──>                    ──存储──>
                          │      │                    │      │
                          ▼      ▼                    ▼      ▼
                       ┌─────────────────────────────────────────┐
                       │          三级缓存架构                    │
                       │  L1: 进程内快照 (snapshot_cache)         │
                       │  L2: Redis (实时数据 + 排行榜)           │
                       │  L3: MySQL (持久化 + 回源)               │
                       └─────────────────────────────────────────┘
```

## 核心优化模式

### 1. 采集层

**分批请求**：数据源有单次请求上限（如新浪 hq.sinajs.cn URL 长度限制、TDX get_security_quotes 约 10 只），必须分批。
```python
BATCH_SIZE = 400  # 新浪
TDX_BATCH_SIZE = 80  # TDX 转债（保守值，实际约 10 只）
```

**线程池并行采集**：用 `ThreadPoolExecutor` 并发请求各数据源，`max_workers` 根据数据源数量调整。
```python
from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
    futures = [pool.submit(fetch_batch, codes) for codes in batches]
    results = [f.result(timeout=FETCH_TIMEOUT) for f in futures]
```

**IP 池 + 健康检查**：
- 维护可用 IP 列表，定期测速
- 探针接口必须与实际采集接口一致（常见坑：用 `get_security_bars` 测速但实际用 `get_security_quotes`）
- 非交易时段判定标准：接口有返回即可，price=0 不影响可用性

### 2. 计算层

**异步化**：耗时计算（top30 排名、衍生指标）提交到独立线程池，不阻塞主 tick。
```python
from concurrent.futures import ThreadPoolExecutor
_derived_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="derived")

def culculate_top30_async(df_now, df_prev):
    snapshot_now = df_now.copy()   # 必须 copy！
    snapshot_prev = df_prev.copy() if df_prev is not None else None
    _derived_executor.submit(_calculate_internal, snapshot_now, snapshot_prev)
```

**批量 N+1 消除**：将逐行 Redis 查询改为批量 `mget` 或 SQL `GROUP BY`。
```python
# ❌ N 次查询
for code in codes:
    count = redis.get(key)

# ✅ 1 次批量查询
counts = redis.mget(keys)
```

**向量化替代 Python 循环**：5000 行 DataFrame 的 `iterrows` 循环用 `to_dict('index')` + `zip` 替代，可快 10-50 倍。

### 3. 存储层

**executemany 批量写入**：逐行 `to_sql` 改为 `executemany` 参数化批量 INSERT，失败降级 `method='multi'`。
```python
# 参考 scripts/references/mysql_bulk_insert.md
```

**dtype_map 缓存**：每 tick 的 `to_sql` 都要计算 dtype 映射，用 `(table_name, frozenset(columns))` 作 key 缓存，列变化自动失效。

**空 DataFrame 提前返回**：过滤/计算后可能产生空结果，在调用 `save_dataframe_async` 前判空，避免无效入库 warning。

### 4. 缓存层

**三级降级**：L1 进程内 → L2 Redis → L3 MySQL，上层不可用时自动降级。
```python
def get_data(key):
    # L1
    if key in _snapshot:
        return _snapshot[key]
    # L2
    data = redis.get(key)
    if data:
        return data
    # L3
    return query_mysql(key)
```

## 常见 Bug 模式

| Bug | 根因 | 修复 |
|-----|------|------|
| NaN JSON 前端报错 | pandas `to_json` 原样输出 `NaN`（非法 JSON） | 写入端 `df.where(pd.notnull(df), None)`；读取端状态机替换 |
| executemany `InvalidRequestError` | `code` 列为 None 的行未过滤 | `dropna(subset=['code'])` 前置 |
| `Length mismatch` 写 MySQL | DataFrame 列数与表结构不一致 | 确保 `dtype_map` 与表结构同步 |
| `UnboundLocalError` 耗时变量 | try/except 中变量未初始化 | try 前统一初始化为 0.0 |
| 异步闭包数据竞争 | 后台线程引用可变 df | `.copy()` 快照 |
| TDX 采集为空 | 路径错误 / 硬编码覆盖 / 探针接口错配 | 路径向上 N 层 / 动态列表优先 / 探针与实际接口一致 |

## 性能基准（GS2026 实测）

| 版本 | tick 总耗时 | 保存阶段 | 说明 |
|------|------------|---------|------|
| 原始 | ~8200ms | 5312ms (65%) | to_sql 逐行 + iterrows + 无缓存 |
| P0 后 | 3500-4500ms | ~1200ms | executemany + 异步 + dtype 缓存 |
| P1 后 | ≤3500ms | ~800ms | + workers 扩容 + 批量 Redis + 向量化 |

## 参考实现

- 采集：`monitor/monitor_stock.py`、`monitor/monitor_bond.py`
- 存储：`utils/redis_util.py`、`utils/mysql_util.py`
- 缓存：`monitor/snapshot_cache.py`、`monitor/tick_state_cache.py`
- 批量查询：`monitor/window_count_cache.py`
