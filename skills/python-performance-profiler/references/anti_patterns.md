# Python 性能反模式目录

本文件记录 Python 项目中常见的性能反模式及其修复方案。
作为 `python-performance-profiler` Skill 的参考文档。

---

## 反模式 1：`iterrows()` 循环

**严重度**：🔴 P0  
**典型耗时占比**：30-50%

### 识别
```python
for idx, row in df.iterrows():
    result.append(process(row))
```

### 为什么慢
`iterrows()` 每行返回 `(index, Series)`，Series 构造开销大，类型推断每行重复。

### 修复（按推荐顺序）

**方案 A — 向量化（最快）**
```python
# 用 pandas 内置向量化操作
df['new_col'] = df['col_a'] * df['col_b']
```

**方案 B — `itertuples()`**
```python
for row in df.itertuples(index=False):
    result.append(process(row))
```

**方案 C — `to_dict('index')` + `zip`**
```python
records = df.to_dict('index')
for idx, row in records.items():
    for a, b, c in zip(row['col_a'], row['col_b'], row['col_c']):
        result.append(process(a, b, c))
```

---

## 反模式 2：`to_sql()` 逐行 INSERT

**严重度**：🔴 P0  
**典型耗时占比**：40-65%

### 识别
```python
df.to_sql('table_name', engine, if_exists='append')  # 无 method 参数
```

### 为什么慢
默认逐行 INSERT，每行一次 round-trip。5000 行 = 5000 次网络往返。

### 修复
```python
# 方案 A：executemany（最快，推荐）
stmt = insert(table).values([...])
with engine.begin() as conn:
    conn.execute(stmt, df.to_dict('records'))

# 方案 B：to_sql method='multi'
df.to_sql('table', engine, if_exists='append', method='multi')
```

### 降级策略
executemany 失败时（如类型不匹配），自动降级 `method='multi'`。

---

## 反模式 3：大 DataFrame JSON 序列化

**严重度**：🟠 P1  
**典型耗时占比**：10-20%

### 识别
```python
json_str = df.to_json(orient='records')  # df 行数 > 1000
```

### 为什么慢
Python 循环序列化每行，CPU 密集。且 `NaN` 被原样输出为非法 JSON `NaN`。

### 修复
```python
# 1. 替换 NaN
df_clean = df.where(pd.notnull(df), None)

# 2. 用 orjson（更快）
import orjson
json_bytes = orjson.dumps(df_clean.to_dict(orient='records'))
```

---

## 反模式 4：N+1 查询

**严重度**：🟠 P1  
**典型耗时占比**：20-40%

### 识别
```python
for item in items:
    count = redis.get(f"key:{item['id']}")     # 循环内查 Redis
    extra = db.query(f"SELECT * FROM t WHERE id={item['id']}")  # 循环内查 SQL
```

### 修复
```python
# Redis：mget 批量
keys = [f"key:{item['id']}" for item in items]
counts = redis.mget(keys)

# SQL：IN 或 GROUP BY
db.execute("SELECT id, cnt FROM t WHERE id IN :ids", ids=[i['id'] for i in items])
```

---

## 反模式 5：URL 拼接所有参数

**严重度**：🔴 P0  
**典型耗时占比**：30-60%（取决于批大小）

### 识别
```python
url = "http://api.example.com/data?" + "&".join([f"code={c}" for c in all_codes])
# URL 长度 > 10KB
```

### 修复
```python
BATCH_SIZE = 400
for batch in chunked(all_codes, BATCH_SIZE):
    url = f"http://api.example.com/data?codes={','.join(batch)}"
```

---

## 反模式 6：无缓存重复计算

**严重度**：🟡 P2  
**典型耗时占比**：5-15%

### 识别
相同函数在短时间间隔内被相同参数反复调用。

### 修复
```python
from functools import lru_cache

@lru_cache(maxsize=128)
def expensive_calc(param):
    ...

# 或手动缓存
_cache = {}
def get_cached(key):
    if key not in _cache:
        _cache[key] = compute(key)
    return _cache[key]
```

---

## 反模式 7：异步闭包数据竞争

**严重度**：🔴 P0（正确性 bug，不仅是性能）

### 识别
```python
executor.submit(process, df)  # df 是外部可变对象
```

### 为什么危险
后台线程执行时，主线程可能已修改 df（下一 tick 覆盖）。

### 修复
```python
executor.submit(process, df.copy())  # 深拷贝快照
```

---

## 反模式 8：线程池 workers 不足

**严重度**：🟠 P1

### 识别
```python
executor = ThreadPoolExecutor(max_workers=2)  # 但有 4+ 个独立任务
```

### 修复
```python
# 采集线程池：CPU 核心数 × 2
# 存储线程池：4（MySQL + Redis 并行）
# 计算线程池：2-4（避免 CPU 竞争）
```

---

## 修复优先级速查

| 优先级 | 反模式 | 预期总耗时节省 |
|--------|--------|---------------|
| 🔴 P0 | iterrows 循环 | 30-50% |
| 🔴 P0 | to_sql 逐行 INSERT | 40-65% |
| 🔴 P0 | URL 过长不分批 | 30-60% |
| 🔴 P0 | 异步闭包未 copy | 正确性 bug |
| 🟠 P1 | N+1 查询 | 20-40% |
| 🟠 P1 | 无缓存 | 10-30% |
| 🟠 P1 | workers 过少 | 10-20% |
| 🟠 P1 | NaN JSON | bugfix |
| 🟡 P2 | dtype 重复计算 | 50-150ms/tick |
| 🟡 P2 | 无连接池 | 100-500ms/连接 |
