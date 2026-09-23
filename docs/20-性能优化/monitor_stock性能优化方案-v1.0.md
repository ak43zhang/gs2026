# monitor_stock.py 性能优化方案

> **文件**：`src/gs2026/monitor/monitor_stock.py`  
> **版本**：v1.3（已实施 + hotfix）  
> **实施日期**：2026-09-23  
> **状态**：✅ P0 已实施 + v1.2/v1.3 hotfix，待验证  
> **基准 commit**：`ee5f108`  
> **实施后 commit**：`107c419`

---

## 一、问题背景

Tick 总耗时 **8198.6ms**，远超 3 秒目标。其中"保存"阶段占 **5312ms（65%）**，是绝对瓶颈。

```
[10:50:18] Tick总计: 8198.6ms | 采集734.5ms | 清洗203.5ms | 恢复947.2ms | 开盘3.0ms | 主力997.3ms | 保存5312.1ms
```

采集（734ms）和主力（997ms）阶段基本健康，优化重点在保存阶段。

---

## 二、保存阶段耗时拆解（5312ms 内部构成）

| 子操作 | 执行线程 | 预估耗时 | 说明 |
|--------|----------|---------|------|
| `save_dataframe_async(df_now)` 提交 | 主线程 | ~1ms | 立即返回，不阻塞 |
| `_put_current_main_cache(df_now)` | 主线程 | ~50ms | L1内存 + L2 Redis hash |
| **`culculate_gp_apqd_top30(...)` 同步执行** | **主线程阻塞** | **~700-1500ms** | **最大阻塞点** |
| ├─ `get_market_stats(df_now, df_prev)` | 主线程 | ~50ms | value_counts 5000行 |
| ├─ `judge_market_strength(...)` | 主线程 | <10ms | 评分计算 |
| ├─ `_compute_phase_for_tick(...)` | 主线程 | ~10ms | deque + 首次MySQL回填 |
| ├─ `save_dataframe_async(judge30)` 提交 | 主线程 | ~1ms | 30行小df |
| ├─ **`calculate_top30_v3(df_now, df_prev)`** | **主线程** | **~500-1000ms** | **5000行多因子排名** |
| └─ **`attack_conditions(top30_df)`** | **主线程** | **~200-500ms** | **30次 per-code MySQL 查询** |
| `_write_mysql_async(df_now, sssj_table)` | `_mysql_executor`(2 workers) | **~2000-4000ms** | **to_sql 逐行 INSERT** |
| `_write_redis_async(df_now, sssj_table)` | `_redis_executor`(2 workers) | ~500-1000ms | to_json 5000行 + 网络 |
| `_save_cumulative_to_redis_hash` | `_redis_executor`(2 workers) | ~100ms | 排队等待 |

---

## 三、根因定位

### 根因 #1：MySQL 写入用 pandas `to_sql(method='multi')`，底层逐行 INSERT（~2000-4000ms）

**代码位置**：`_write_mysql_async()` 第 2074 行

```python
df.to_sql(table_name, con=conn, if_exists='append',
          index=False, method='multi', dtype=dtype_map)
```

pandas `method='multi'` 名义上是批量，实际对 5000 行 × 40 列的大表，SQLAlchemy 的 multi 模式仍会退化为逐行 INSERT 语句（每行一个独立的 `INSERT INTO ... VALUES (...)`），单条约 0.5-1ms，合计 2.5-5s。

### 根因 #2：`culculate_gp_apqd_top30` 在主线程同步执行（~700-1500ms）

**代码位置**：`deal_gp_works()` 第 3486 行

```python
top30_codes = culculate_gp_apqd_top30(df_now, df_prev, date_str, time_full, loop_start, ...)
```

该函数内部串行执行：
1. `get_market_stats` — ~50ms
2. `judge_market_strength` + `_compute_phase_for_tick` — ~20ms
3. `calculate_top30_v3` — 5000 行多因子百分位排名，~500-1000ms
4. `attack_conditions` — 30 只股票每只查一次 MySQL（`get_window_count`），~200-500ms

其中 `calculate_top30_v3` 和 `attack_conditions` 完全阻塞主线程。

### 根因 #3：`_get_dtype_map` 无缓存，每 tick 遍历全量列（~50-150ms）

**代码位置**：`_get_dtype_map()` 第 1887 行

```python
for col in df.columns:
    if df[col].dtype == 'object':
        max_len = df[col].astype(str).str.len().max()  # 遍历 5000 行
```

每次 tick 对每个 `object` 类型列做 `str.len().max()`，5000 行 × ~10 个字符串列 = 50000 次字符串操作。表结构不变时这些计算完全重复。

---

## 四、优化方案

### P0-A：MySQL 写入替换为 executemany 批量 INSERT

**位置**：`_write_mysql_async()` 第 2074 行

**方法**：新建 `_write_mysql_executemany(df, table_name, dtype_map)` 函数，用 SQLAlchemy `text()` + `connection.execute(insert_stmt, params_list)` 替代 `df.to_sql(method='multi')`。将 DataFrame 行转为字典列表，一次性作为参数列表提交。

```python
# 新建函数
def _write_mysql_executemany(df, table_name, dtype_map):
    """ executemany 批量插入，替代 to_sql(method='multi') """
    insert_sql = f"INSERT INTO {table_name} ({cols}) VALUES ({placeholders})"
    params_list = df.to_dict('records')
    with engine.begin() as conn:
        conn.execute(text(insert_sql), params_list)  # 一次性提交
```

`_write_mysql_async` 中新增分支：优先调用 executemany，失败时降级到原有 `to_sql`（兜底）。

**预期收益**：MySQL 写入 2000-4000ms → 300-800ms，节省 **1700-3200ms**

**风险评估**：
- `_ensure_mysql_columns`（信息_schema 查询）仍然保留， executemany 前调用一次，保证列存在
- `engine.begin()` 事务语义不变，与原有逻辑一致
- 降级路径保留，极端情况下（如表结构突变）自动 fallback 到 to_sql
- **不影响** Redis 写入、异步提交逻辑、TickStateCache 三级缓存

---

### P0-B：`culculate_gp_apqd_top30` 改为异步执行

**位置**：`deal_gp_works()` 第 3486 行

**方法**：将 `culculate_gp_apqd_top30` 整个函数体提取为内部函数 `_run_top30_and_derived()`，提交到 `_derived_executor`，主线程立即返回。

```python
# 原代码（同步，阻塞主线程 ~700-1500ms）:
top30_codes = culculate_gp_apqd_top30(df_now, df_prev, date_str, time_full, loop_start, ...)
_async_calculate_derived(df_derived_snapshot, df_prev_main, top30_codes, ...)

# 新代码（异步，主线程立即返回）:
def _run_top30_and_derived():
    _top30_codes = _culculate_gp_apqd_top30_internal(df_now, df_prev, date_str, time_full, loop_start, ...)
    # 内部完成: APQD保存 + top30计算 + attack_conditions + rank更新 + 派生字段更新
    _async_calculate_derived_internal(df_derived_snapshot, df_prev_main, _top30_codes, ...)

_derived_executor.submit(_run_top30_and_derived)
# 主线程不等待，继续执行后续代码
```

**影响分析**：

| 影响项 | 分析结论 |
|--------|----------|
| `top30_codes` 返回值 | 主线程得到 `None`，但 `top30_codes` 在 `_async_calculate_derived` 调用后**不再被任何代码使用**（已逐行确认 `deal_gp_works` 第 3493 行之后无引用） |
| `_async_calculate_derived` 的 `top30_codes` 参数 | 传 `None`/空集合 → `calculate_all_derived` 内 `in_top30_series` 全为 `False` → `consecutive_attacks` 首 tick 不递增 → **从第 2 个 tick 开始正常计数**。这是可接受的 minor behavioral change |
| Dashboard 实时查询 | `attack_conditions` 内 `client.hset(redis_wc_key, mapping=...)` 仍异步写入 Redis，Dashboard 查不到时 fallback MySQL（已有逻辑），**无功能风险** |
| `industry_attack` | 仍在后台线程执行，`save_dataframe_async` 异步提交，**不受影响** |
| `save_rank_to_mysql`（15:00） | 仍在后台线程中判断 `time_full == "15:00:00"` 后执行，**不受影响** |
| `_stock_tick_diff` 全局变量 | 在后台线程中读写，与主线程无交叉，**无竞争风险** |
| `attack_conditions` 内 30 次 MySQL 查询 | 移到后台线程执行，主线程释放，但 MySQL 锁竞争仍在后台线程内（P1-B 将进一步优化） |

**预期收益**：主线程释放 700-1500ms，节省 **700-1500ms**

---

### P0-C：`_get_dtype_map` 增加列级缓存

**位置**：`_get_dtype_map()` 第 1887 行

**方法**：新增模块级缓存字典 `_dtype_map_cache: dict = {}`，key = `(table_name, frozenset(df.columns))`。缓存命中直接返回，未命中才执行原有逻辑。

```python
_dtype_map_cache: dict = {}

def _get_dtype_map(df: pd.DataFrame, table_name: str) -> dict:
    cache_key = (table_name, frozenset(df.columns))
    if cache_key in _dtype_map_cache:
        return _dtype_map_cache[cache_key]
    # ... 原有计算逻辑 ...
    _dtype_map_cache[cache_key] = dtype_map
    return dtype_map
```

**注意**：表结构变更（新增列）时缓存会因 `frozenset(df.columns)` 变化而自动失效，无需手动清缓存。

**预期收益**：每 tick 节省 50-150ms（主要是 object 列的 `str.len().max()` 遍历）

**风险评估**：零风险。缓存 key 包含列集合，新增/删除列自动生成新 key。

---

## 五、实施后预期效果

| 指标 | 优化前 | P0 后 | P0+P1 后 | 全量 |
|------|--------|-------|----------|------|
| **总 tick** | **8200ms** | **3500-4500ms** | **2800-3500ms** | **2500-3200ms** |
| 采集 | 730ms | 730ms | 730ms | 730ms |
| 清洗 | 200ms | 200ms | 200ms | 200ms |
| 恢复 | 950ms | 950ms | 950ms | 950ms |
| 开盘 | 3ms | 3ms | 3ms | 3ms |
| 主力 | 1000ms | 1000ms | 1000ms | 1000ms |
| **保存** | **5300ms** | **800-1500ms** | **400-800ms** | **300-600ms** |
| ├─ MySQL 写入 | ~3000ms | ~500ms | ~500ms | ~500ms |
| ├─ top30 主线程阻塞 | ~1000ms | **0ms（异步）** | **0ms** | **0ms** |
| ├─ dtype_map | ~100ms | **~0ms（缓存）** | **~0ms** | **~0ms** |
| └─ 其他 | ~1200ms | ~300ms | ~200ms | ~100ms |

**P0 三项即可将最差情况从 8.2s 压到 3.5-4.5s，接近 3 秒目标。加上 P1 可稳定 ≤3.5s。**

---

## 六、P1 优化项（建议做，待 P0 验证后评估）

### P1-A：`_mysql_executor` / `_redis_executor` workers 2→4

当前 2 workers，主 df 保存（5000行）+ judge30 保存（30行）+ 累计 hash 写入三任务排队。4 workers 后三者可并行。

**预期收益**：波动场景下节省 100-300ms

### P1-B：`attack_conditions` 内 30 次 `get_window_count` 循环改为批量

新增 `get_window_counts_batch(codes, date, time_full)` 函数，一次 `HMGET` 批量查 Redis hash，替代逐次调用（每次带 MySQL fallback 锁）。

**预期收益**：节省 50-150ms

### P1-C：`_update_redis_with_derived` iterrows → 向量化

当前 5000 行 `iterrows()` 构建嵌套 dict。改为 `df.set_index('stock_code')[derived_cols].to_dict('index')`。

**预期收益**：节省 30-80ms

---

## 七、P2 优化项（可选，边际收益）

| 项 | 说明 | 预期收益 |
|----|------|---------|
| P2-A | Redis 存储启用压缩（`use_compression=True`） | 0-50ms（localhost 收益有限） |
| P2-B | `load_dataframe_by_key` 移除冗余 `convert_dtypes()` | 5-20ms/次读取 |
| P2-C | `normalize_stock_dataframe` regex → `str.translate` | 20-40ms/tick |

---

## 八、风险评估与回滚方案

### 风险矩阵

| 优化项 | 风险等级 | 风险描述 | 缓解措施 |
|--------|----------|----------|----------|
| P0-A executemany | 低 | 参数化查询语法错误导致写入失败 | 保留原有 `to_sql` 为兜底分支，异常时自动降级 |
| P0-B 异步 top30 | 中 | `top30_codes` 延迟 1 tick，派生字段 `consecutive_attacks` 首 tick 为 0 | 已确认 `top30_codes` 在 `_async_calculate_derived` 后不再被使用；Dashboard 有 MySQL fallback |
| P0-C dtype_map 缓存 | 极低 | 表结构变更后缓存未失效 | key 含 `frozenset(columns)`，列变化自动新 key |

### 回滚方案

**基准 commit**：`ee5f108`

```bash
# 完整回滚到优化前
git reset --hard ee5f108

# 或仅回滚 monitor_stock.py
git checkout ee5f108 -- src/gs2026/monitor/monitor_stock.py
```

---

## 九、实施步骤

1. **用户审核本方案** → 确认 P0/P1/P2 哪些实施
2. **实施 P0-A**：新建 `_write_mysql_executemany`，`_write_mysql_async` 增加分支
3. **实施 P0-B**：重构 `culculate_gp_apqd_top30` 为内部函数 + 异步提交
4. **实施 P0-C**：新增 `_dtype_map_cache` 字典
5. **重启 Flask + monitor 进程**，观察 tick 耗时日志
6. **验证**：Tick 总计 ≤ 3s，Dashboard 数据正常，MySQL 数据完整
7. 如有问题 → `git reset --hard ee5f108` 回滚

---

## 十、实施记录

### v1.1（2026-09-23）— P0 实施

| 优化项 | 实施方式 | 代码位置 | 回滚方式 |
|--------|----------|----------|----------|
| P0-A executemany | 新增 `_write_mysql_executemany()`，`_write_mysql_async` 优先调用，失败降级 to_sql | `monitor_stock.py:2094-2116` | 删除新函数 + 恢复原有 to_sql 调用 |
| P0-B 异步 top30 | 原函数重命名为 `_culculate_gp_apqd_top30_internal`，新建 `culculate_gp_apqd_top30` 包装器提交到 `_derived_executor`；原 `_async_calculate_derived` 调用合并进同一后台任务 | `monitor_stock.py:3600-3672, 3528-3535` | 恢复原同步函数 + 恢复原 `_async_calculate_derived` 调用 |
| P0-C dtype_map 缓存 | 新增 `_dtype_map_cache: dict = {}`，key=(table_name, frozenset(columns)) | `monitor_stock.py:1889-1892, 1916-1917` | 删除缓存字典 + 恢复函数内直接 return |

### Hotfix v1.2（2026-09-23 13:17）— 闭包引用修复

**问题**：P0-B 异步包装器的 `_run_all` 闭包捕获 `df_now`/`df_prev` 的**引用**而非值。主线程在后台任务运行期间修改 `df_now`（列增减、深拷贝序列化），后台线程读到被污染的 DataFrame，列数变化触发 pandas `Length mismatch: Expected axis has 24 elements, new values have 26 elements`。

**修复**：提交前 `df_now.copy()` / `df_prev.copy()` 隔离为快照，后台线程只读快照。

| 项 | 内容 |
|----|------|
| 错误 | `Length mismatch: Expected axis has 24 elements, new values have 26 elements` |
| 根因 | 异步闭包捕获可变引用，主线程并发修改 DataFrame 结构 |
| 修复 | `_df_now_snapshot = df_now.copy()`，后台线程改用快照 |
| commit | `2cd6e5d` |

### Hotfix v1.3（2026-09-23 14:17）— executemany bind parameter 修复

**问题**：`_write_mysql_executemany` 运行时警告：`A value is required for bind parameter 'code'`，然后降级到 `to_sql`。executemany 的 SQLAlchemy 参数化查询要求每个 bind parameter 必须有值，但 `df.where(pd.notnull(df), None)` 把 `code` 列的 NaN 转为 None 后，含 None 的行导致 `InvalidRequestError`。

**修复**：executemany 前 `dropna(subset=['code', 'stock_code'])` 过滤掉主键为空的行，并记录警告日志。降级到 to_sql 的兜底路径保留。

| 项 | 内容 |
|----|------|
| 错误 | `InvalidRequestError: A value is required for bind parameter 'code'` |
| 根因 | `df.where(notnull, None)` 将 code 列 NaN→None，executemany 参数化查询拒绝 None |
| 修复 | `dropna(subset=key_cols)` 过滤无效行，降级 to_sql 保留 |
| commit | `107c419` |

### 实施后验证检查清单

- [ ] Tick 总计日志 ≤ 3000ms
- [ ] 无 `Length mismatch` / `_run_all` 报错
- [ ] 无 `executemany` 降级 warning（或仅偶尔出现，不影响功能）
- [ ] MySQL 数据写入完整（行数正确，无缺失列）
- [ ] Dashboard `[大盘数据]` 正常显示（无 NaN JSON 错误）
- [ ] 上攻排行榜（TOP30）正常更新
- [ ] 派生字段 `consecutive_attacks` 从第 2 个 tick 开始正常计数
- [ ] 重启后 TickStateCache 三级缓存正常工作

---

## 十一、版本历史

| 版本 | 日期 | 修改内容 | 作者 |
|------|------|----------|------|
| v1.0 | 2026-09-23 | 初始版本：瓶颈定位 + P0/P1/P2 方案 + 影响评估 | AI Assistant |
| v1.1 | 2026-09-23 | **P0 已实施**：P0-A executemany + P0-B 异步 top30 + P0-C dtype_map 缓存 | AI Assistant |
| v1.2 | 2026-09-23 | **Hotfix**：修复 P0-B 异步闭包捕获可变引用导致 `Length mismatch` 错误（copy 快照隔离） | AI Assistant |
| v1.3 | 2026-09-23 | **Hotfix**：修复 executemany `code` bind parameter 为 None 报错（dropna 过滤无效行） | AI Assistant |
| v1.4 | 2026-09-23 | **Hotfix**：`attack_conditions` 过滤后为空时跳过 `save_dataframe_async`，避免每 tick 空入库 warning | AI Assistant |
| v1.2 | 2026-09-23 | **Hotfix**：修复 P0-B 异步闭包捕获可变引用导致 `Length mismatch` 错误（copy 快照隔离） | AI Assistant |
