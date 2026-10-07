# TDX 行情 IP 池管理参考

通达信行情服务器 IP 池的健康检查与自动维护。

## 核心问题

TDX 免费行情服务器有多个 IP，但：
1. 部分 IP 不稳定（间歇性不可用）
2. 不同 IP 延迟差异大（50ms ~ 2000ms）
3. 非交易时段所有 IP 返回 price=0，不能以此判定不可用

## IP 池架构

```
tdx_ips.json          # 静态候选列表（定期更新）
        ↓
refresh_tdx_ips.py    # 探针测速，筛选可用 IP
        ↓
tdx_ips_available.json  # 可用 IP 列表（按延迟排序）
        ↓
monitor_bond.py       # 采集时按顺序尝试，跳过超时
```

## 探针设计要点

### 接口必须与实际采集接口一致

❌ 错误：用 `get_security_bars`（股票K线）测速，但实际采集用 `get_security_quotes`（转债报价）

✅ 正确：探针接口 = 实际采集接口

### 可用性判定

非交易时段 price=0 是正常现象，判定标准：

```python
# ❌ 错误：price > 0 才计数
bond_quotes = sum(1 for q in quotes if q['price'] > 0)

# ✅ 正确：接口有返回即可
bond_quotes = len(quotes)  # 只要接口返回 ≥ 1 条即可用
```

### 探针代码选择

用真实的活跃转债代码，避免新股/停牌：
```python
BOND_PROBES = [
    (0, '123072'),   # 活跃转债
    (0, '123076'),
    (1, '111000'),   # 不同市场（深圳/上海）
]
```

**注意**：`get_security_quotes` 单次最多约 10 只代码，探针控制在 3-5 只以内。

## 采集端容错

```python
def fetch_with_fallback(servers: list, codes: list):
    """按延迟顺序尝试各服务器"""
    for ip, port in servers:  # 按延迟从低到高排序
        try:
            with TDXClient(ip, port, timeout=2.5) as client:
                quotes = client.get_security_quotes(codes)
                if quotes:  # 有返回即为可用
                    return quotes
        except (TimeoutError, ConnectionError):
            continue  # 跳过，尝试下一个
    raise AllServersFailed("所有 TDX 服务器不可用")
```

## 定期更新

建议频率：
- 交易时段：每 30 分钟刷新一次 IP 池
- 非交易时段：每 2 小时刷新一次
- 开盘前（09:00）：强制刷新

## 常见坑

| 坑 | 原因 | 修复 |
|----|------|------|
| 路径找不到 configs/tdx_ips.json | `_load_tdx_servers()` 向上层数不够 | 向上 4 层（到项目根） |
| 动态 IP 列表被硬编码覆盖 | 硬编码 TDX_SERVERS 无条件赋值 | 动态列表优先，硬编码降级为 fallback |
| 非交易时段全判不可用 | price=0 被判无效 | 判定标准改为"返回条数 ≥ 1" |
| 探针用错接口 | bars 测速 vs quotes 采集 | 探针接口与实际采集接口一致 |
