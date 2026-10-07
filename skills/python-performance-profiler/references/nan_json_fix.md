# NaN JSON 问题：根因与双向修复

## 问题

pandas `DataFrame.to_json(orient='records')` 将 `NaN` 原样输出为 JavaScript `NaN`（非法 JSON）。

**链路**：
```
DataFrame 含 float64 NaN
  → to_json() 输出 ... "change_pct": NaN ...（非法 JSON）
    → 写入 Redis
      → pd.read_json() 读回 → float('nan')（pandas 特殊值）
        → df.to_dict() → float('nan')（非 None）
          → Flask jsonify → 输出裸 NaN（无引号）
            → 前端 JS JSON.parse() → SyntaxError: Unexpected token 'N'
```

## 为什么 `fillna()` 和 `where(pd.notnull)` 有时"无效"

pandas 的 `float64` dtype 对 NaN 有特殊处理：
- `df.fillna(0)` 对纯 float64 列可能看起来"不生效"（显示仍为 NaN）
- 根本原因：pandas 内部用 `np.nan` 标记缺失，某些操作后类型会被重置

**可靠的写入端修复**：
```python
# 必须用 notnull 判断，不能用 == np.nan
df_clean = df.where(pd.notnull(df), None)
# 此时 None 会被序列化为 JSON null（合法）
json_str = df_clean.to_json(orient='records', force_ascii=False)
```

## 读取端修复

Redis 中可能已有旧的"裸 NaN"JSON。读取时不能直接用 `pd.read_json`（会重建 NaN）。

**状态机方案**（最可靠）：
```python
import re

def _nan_safe_json_loads(json_str: str) -> list:
    """逐字符替换裸 NaN→null，处理嵌套对象和数组"""
    result = []
    i = 0
    in_string = False
    escape_next = False
    while i < len(json_str):
        ch = json_str[i]
        if escape_next:
            result.append(ch)
            escape_next = False
            i += 1
            continue
        if ch == '\\' and in_string:
            result.append(ch)
            escape_next = True
            i += 1
            continue
        if ch == '"':
            in_string = not in_string
            result.append(ch)
            i += 1
            continue
        if in_string:
            result.append(ch)
            i += 1
            continue
        # 在值位置检测 NaN
        if ch == 'N' and json_str[i:i+3] == 'NaN':
            # 检查前后是否为合法分隔符
            prev_char = json_str[i-1] if i > 0 else ' '
            next_char = json_str[i+3] if i+3 < len(json_str) else ' '
            if prev_char in ':[{, ' and next_char in ':]}, ':
                result.append('null')
                i += 3
                continue
        result.append(ch)
        i += 1
    return json.loads("".join(result))
```

**重建 DataFrame**：
```python
data = _nan_safe_json_loads(json_str)
df = pd.DataFrame(data).convert_dtypes()  # 转为 nullable 类型
```

## 防御性 _sanitize 函数

在返回给前端前做最后一道清洗：
```python
def _sanitize(obj):
    """递归清洗 float('nan') → None"""
    if isinstance(obj, float) and math.isnan(obj):
        return None
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj
```

## 检查清单

- [ ] 写入 Redis 前 `df.where(pd.notnull(df), None)`
- [ ] 从 Redis 读取后用 `_nan_safe_json_loads` + `convert_dtypes()`
- [ ] 返回前端前 `_sanitize()` 兜底
- [ ] 旧数据迁移：扫描 Redis 中已存在的 NaN JSON 并重写
