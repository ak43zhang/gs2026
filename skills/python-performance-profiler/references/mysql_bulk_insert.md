# MySQL 批量插入参考模式

本文件记录 MySQL 高效写入的三种模式及降级策略。

---

## 模式 1：SQLAlchemy Core executemany（推荐）

```python
from sqlalchemy import text, create_engine
from sqlalchemy.exc import OperationalError

engine = create_engine(
    DB_URL,
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,   # 连接断线自动重连
    pool_recycle=3600,    # 1小时回收连接
)

TABLE_COLUMNS = ['code', 'name', 'price', 'change_pct', 'amount', 'time_full']

def write_mysql_executemany(df: pd.DataFrame, table_name: str, engine):
    """参数化批量 INSERT，失败降级 method='multi'"""
    # 前置清洗：去掉 code 为空的无效行
    df_clean = df.dropna(subset=['code', 'stock_code'])
    if df_clean.empty:
        return  # 提前返回，避免无效写入

    # 只取表中存在的列
    existing_cols = [c for c in TABLE_COLUMNS if c in df_clean.columns]
    df_final = df_clean[existing_cols]

    # 构建参数化语句
    placeholders = ", ".join([f":{c}" for c in existing_cols])
    col_names = ", ".join(existing_cols)
    stmt = text(
        f"INSERT INTO `{table_name}` ({col_names}) VALUES ({placeholders})"
    )

    try:
        with engine.begin() as conn:
            conn.execute(stmt, df_final.to_dict(orient='records'))
    except OperationalError:
        # 降级：to_sql method='multi'
        df_final.to_sql(
            table_name, engine,
            if_exists='append', method='multi', index=False
        )
```

---

## 模式 2：pandas to_sql method='multi'

```python
df.to_sql(
    'table_name', engine,
    if_exists='append',
    method='multi',      # 批量 INSERT，每批由 chunksize 控制
    chunksize=1000,
    index=False,
)
```

**优点**：简单，无需手写 SQL。  
**缺点**：比 executemany 慢 20-30%，且 dtype 映射有时不符合预期。

---

## 模式 3：pymysql executemany（纯驱动层，最快）

绕过 SQLAlchemy，直接用 pymysql：

```python
import pymysql

conn = pymysql.connect(host=HOST, user=USER, password=PASS, db=DB)
cursor = conn.cursor()

sql = "INSERT INTO `table` (code, name, price) VALUES (%s, %s, %s)"
data = [(row.code, row.name, row.price) for row in df.itertuples()]

cursor.executemany(sql, data)
conn.commit()
```

**优点**：最快，无 ORM 开销。  
**缺点**：需要手动管理连接和事务。

---

## dtype_map 缓存

`to_sql` 每次调用都会重新计算 DataFrame → SQL 类型映射。缓存方案：

```python
_dtype_map_cache: dict = {}

def _get_dtype_map(df: pd.DataFrame, table_name: str) -> dict:
    cache_key = (table_name, frozenset(df.columns))
    if cache_key in _dtype_map_cache:
        return _dtype_map_cache[cache_key]

    dtype_map = {
        col: df[col].dtype
        for col in df.columns
    }
    _dtype_map_cache[cache_key] = dtype_map
    return dtype_map
```

Key 用 `frozenset(columns)` 而非 list，因为 list 不可 hash。列变化时自动产生新缓存条目，无需手动失效。

---

## 常见错误与处理

| 错误 | 原因 | 处理 |
|------|------|------|
| `InvalidRequestError: A value is required for bind parameter 'code'` | 参数中有 None | `dropna(subset=['code'])` 前置 |
| `Data too long for column` | VARCHAR 长度不足 | 建表时设置合理长度，或 truncate |
| `Deadlock found` | 并发写入冲突 | 重试（MySQL 错误码 1213） |
| `Connection refused` | MySQL 宕机 | 捕获异常，记录日志，下次 tick 重试 |
