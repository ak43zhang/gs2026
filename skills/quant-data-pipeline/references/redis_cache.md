# Redis 缓存模式参考

实时数据流水线中 Redis 的常见用法与优化。

## 缓存模式

### 模式 1：快照缓存（Tick 数据）

```python
def save_dataframe_to_redis(df, key, expire_seconds):
    """将 DataFrame 序列化后存入 Redis"""
    # 写入端：NaN → None
    df_clean = df.where(pd.notnull(df), None)
    json_str = df_clean.to_json(orient='records', force_ascii=False)
    redis.setex(key, expire_seconds, json_str)
```

**适用**：每 tick 的全量股票快照。key 格式：`tick:{date}:{time}`，TTL 18 小时。

### 模式 2：排行榜缓存

```python
def update_rank_redis(df, rank_type, date_str):
    """更新 TOP N 排行榜"""
    key = f"rank:{rank_type}:{date_str}"
    top_n = df.head(30).to_dict(orient='records')
    redis.setex(key, EXPIRE_SECONDS, json.dumps(top_n))
```

**适用**：top30 排行榜。过期时间与交易日一致。

### 模式 3：窗口计数缓存

```python
# 炸板/攻击次数：用 Redis Sorted Set 记录时间戳
# 查询：ZCOUNT key (now - window_seconds) now
```

**适用**：区间次数统计。避免逐行查 Redis。

## 批量查询优化

```python
# ❌ N 次查询
for code in codes:
    count = redis.get(f"count:{code}:{date}")

# ✅ 1 次 mget
keys = [f"count:{code}:{date}" for code in codes]
counts = redis.mget(keys)

# ✅ 1 次 pipeline
pipe = redis.pipeline()
for code in codes:
    pipe.get(f"count:{code}:{date}")
counts = pipe.execute()
```

## 三级降级策略

```python
class TickStateCache:
    L1 = "process"    # 进程内 dict（最快）
    L2 = "redis"      # Redis（跨进程）
    L3 = "mysql"      # MySQL（持久化回源）

    def get(self, key):
        # L1 → L2 → L3 依次降级
        if key in self._l1:
            return self._l1[key]
        val = self._redis.get(key)
        if val:
            self._l1[key] = val  # 回填 L1
            return val
        val = self._query_mysql(key)
        if val:
            self._redis.setex(key, TTL, val)
            self._l1[key] = val
        return val
```

## 注意事项

- Redis 宕机时不要阻塞主线程 → 用 try/except 捕获 `ConnectionError`，降级到 MySQL
- `setex` 的 TTL 应该覆盖完整交易日（18h = 6.5h × 3s/tick × 5000只 的保守值）
- 大 key（> 10MB）会导致 Redis 阻塞 → 分片存储或压缩
- 过期策略用 `volatile-lru` 或 `volatile-ttl`，避免全量 key 同时过期造成缓存雪崩
