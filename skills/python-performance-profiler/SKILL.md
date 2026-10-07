---
name: python-performance-profiler
description: Python 项目性能瓶颈定位与优化。自动识别 iterrows/to_sql 无批量/无缓存/N+1 查询/JSON 序列化慢/URL 过长等反模式，给出分级优化方案。触发场景：用户说"分析性能""排查慢""优化耗时""瓶颈定位""tick 太慢""接口卡"，或对 Python 项目做性能审计。
---

# Python Performance Profiler

性能瓶颈定位 → 分级优化方案 → 验证闭环。

## 工作流程

### 第一步：基线测量

先拿到真实耗时数据，不猜测。

```bash
# 1. 看日志中的耗时标记（elapsed / duration / 耗时）
# 2. 看代码中的 time.time() / perf_counter() 打点
# 3. 必要时用 cProfile 做函数级 profiling
python -m cProfile -s cumulative your_script.py
```

记录：总耗时、各阶段耗时占比、Top 5 最慢函数。

### 第二步：反模式扫描（按发生率排序）

逐项检查以下反模式，命中即记录位置和预估收益。

#### 🔴 P0 — 通常占总耗时 50%+

| 反模式 | 识别特征 | 修复方向 | 预估收益 |
|--------|---------|---------|---------|
| `iterrows()` 循环 | `for.*iterrows` 或 `df.iterrows()` | `itertuples()` / `to_dict('index')` + zip / 向量化 | 30-80% |
| `to_sql(method=None)` 逐行 INSERT | `to_sql` 无 method 参数 | `method='multi'` 或 `executemany` | 40-70% |
| `to_json(orient='records')` 序列化大 DataFrame | `to_json` 行数 > 1000 | 分块序列化 / 用 `orjson` / 先 `dropna` | 20-50% |
| URL 拼接所有代码（如新浪 hq.sinajs.cn） | 单 URL 长度 > 10KB | 分批请求（每批 200-400 只） | 30-60% |

#### 🟠 P1 — 通常占总耗时 10-30%

| 反模式 | 识别特征 | 修复方向 | 预估收益 |
|--------|---------|---------|---------|
| N+1 查询（逐行查 Redis/MySQL） | 循环内有 `get/query/execute` | 批量 `mget` / `GROUP BY` SQL / `IN (...)` | 20-40% |
| 无缓存（重复计算相同输入） | 相同函数相同参数被反复调用 | `functools.lru_cache` / 手动 cache dict | 10-30% |
| 线程池 workers 过少 | `max_workers=2` 且任务 > 2 | 扩容到 CPU 核心数 × 2 | 10-20% |
| `NaN` 导致 JSON 序列化异常 | `to_json` 后前端报 `Unexpected token 'N'` | `df.where(pd.notnull(df), None)` + 读取端状态机 | 0ms（bugfix） |

#### 🟡 P2 — 通常占总耗时 5-15%

| 反模式 | 识别特征 | 修复方向 | 预估收益 |
|--------|---------|---------|---------|
| 可变对象传给异步/后台线程 | 闭包引用外部可变 df | `.copy()` 快照 | 避免竞态条件 |
| 重复 dtype 计算 | 每 tick 重新计算 `df.dtypes` | `frozenset(columns)` 作 key 缓存 | 50-150ms |
| 无连接池（每次新建 DB 连接） | `create_engine` 无 pool 配置 | `pool_size=5/pre_ping=True` | 100-500ms |

### 第三步：出具优化方案

按 P0 → P1 → P2 分级，每项包含：
- **位置**：文件 + 行号 + 代码片段
- **根因**：为什么慢
- **修复**：具体改动（代码级）
- **预期收益**：ms 或百分比
- **风险等级**：零风险 / 低风险 / 需验证

### 第四步：实施 + 验证

每实施一项 → 跑基线对比 → 提交 git → 再做下一项。
禁止批量实施（单次执行原则）。

## 关键经验（来自 GS2026 项目实战）

### 经验 1：executemany + 优雅降级
```python
# 优先：参数化批量 INSERT
def _write_mysql_executemany(df, table, engine):
    df_clean = df.dropna(subset=['code', 'stock_code'])
    if df_clean.empty:
        return  # 提前返回，避免无效写入
    stmt = insert(table).values([...])
    try:
        with engine.begin() as conn:
            conn.execute(stmt, df_clean.to_dict('records'))
    except Exception:
        # 降级：to_sql multi
        df_clean.to_sql(table, engine, if_exists='append', method='multi')
```

### 经验 2：异步闭包必须 copy
```python
# ❌ 错误：闭包引用可变对象，后台线程看到的是执行时的最新值
df_now 可能在异步执行期间被下一 tick 修改

# ✅ 正确：提交前深拷贝
snapshot = df_now.copy()
future = executor.submit(process, snapshot)
```

### 经验 3：NaN JSON 双向修复
写入端替换 NaN→None，读取端用状态机替换 NaN→null（pandas `fillna` 对 float64 NaN 无效）。

### 经验 4：空 DataFrame 提前返回
`attack_conditions` 过滤后可能为空（行情清淡），调用 `save_dataframe_async` 前先判空：
```python
if result_df.empty:
    return  # 跳过无效入库
```

## 输出格式

出具《性能优化方案》文档，包含：
1. 基线数据（各阶段耗时表）
2. 反模式清单（位置 + 根因 + 修复 + 收益 + 风险）
3. 实施顺序（P0 → P1 → P2）
4. 验证方法（对比基线、看日志、看数据）
