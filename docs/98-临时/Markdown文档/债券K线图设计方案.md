# 债券上攻排行 K线图 - 数据读写与展示最佳实践方案

> 日期：2026-08-19　状态：**待审核**（资源有限，优先 MySQL 直查）

---

## 一、需求 & 现状

**需求**：债券上攻排行当前只有分时图，需增加 **K线图**（日K为主，可能含分钟K）。

**现状盘点**（已实测）：

| 数据源 | 表 | 内容 | 数据量 |
|--------|-----|------|--------|
| **日K** ✅ | `data_bond_daily_ods` | 完整OHLC+均线(ma5/10/20/60/120)+涨跌停价+涨跌幅 | 310只×~155天 = 23万行（**很小**）|
| **分时/tick** | `monitor_zq_sssj_{date}` | 秒级tick（price/OHLC/volume/amount） | **单券单日4708 tick**（很大）|
| **分钟K** ❌ | 无专门表 | 需从分时表聚合 | - |

**关键结论**：
- ✅ **日K 数据现成、量小、字段全** → MySQL 直查即可，零成本
- ⚠️ 分钟K 无现成表，需从 4708 tick/天 聚合（较重）

---

## 二、业界最佳实践：K线数据读写架构

### 2.1 三种主流方案对比

| 方案 | 存储 | 读取 | 适用 | 资源消耗 |
|------|------|------|------|---------|
| **A. 预计算落库** | 分钟K预聚合存表 | 直查 | 高频访问 | 存储↑ 计算前置 |
| **B. 实时聚合** | 只存tick | 查询时GROUP BY聚合 | 低频/资源紧 | CPU↑ 无额外存储 |
| **C. 混合** | 日K落库+分钟K缓存 | 日K直查+分钟K按需聚合缓存 | 平衡 | 适中 |

### 2.2 业界参考

- **同花顺/东方财富**：日K预存（历史不变），分钟K当日实时聚合+隔日落库归档
- **TradingView**：分层——日K/周K/月K 预聚合表，分钟K 按需从秒级聚合 + Redis缓存
- **券商行情系统**：日K走 OLAP 列存表直查，分钟K走时序数据库(如InfluxDB)

### 2.3 针对你的场景（资源有限）的推荐

**核心原则**：**能直查就不聚合，能复用就不新建**

```
日K（主力需求）→ 直接查 data_bond_daily_ods（现成，量小，最优）
分钟K（可选）  → 从 sssj 表实时聚合（不新建表，省存储）
              → 加进程内LRU缓存（历史日期分钟K不变，缓存1次）
```

---

## 三、推荐方案：日K直查 + 分钟K按需聚合（混合C）

### 3.1 日K方案（第一优先，立即可用）⭐

**数据源**：`data_bond_daily_ods`（已有全部所需字段）

**查询**（参数化，秒级返回）：
```sql
SELECT date, open, high, low, close, volume,
       ma5, ma10, ma20, ma60,
       pre_close, zf AS change_pct
FROM data_bond_daily_ods
WHERE bond_code = :code
  AND date <= :end_date       -- 支持历史日期（回看到某天）
ORDER BY date DESC
LIMIT :n                       -- 默认120根（半年），可配
```

**优点**：
- ✅ 零新增存储，直查现成表
- ✅ 均线已预计算（ma5/10/20/60），前端直接画
- ✅ 23万行全表，单券查询走 `bond_code` 索引 <10ms
- ✅ 支持历史回看（`date <= 分析日`）

**性能**：单券120根日K，查询+传输 <20ms，**几乎零成本**

### 3.2 分钟K方案（第二优先，按需实现）

**数据源**：从 `monitor_zq_sssj_{date}` 聚合

**聚合SQL**（1分钟K，MySQL 直接 GROUP BY）：
```sql
SELECT
    SUBSTRING(time, 1, 5) AS minute,          -- '09:30'
    SUBSTRING_INDEX(GROUP_CONCAT(price ORDER BY time ASC), ',', 1) AS open,
    MAX(price) AS high,
    MIN(price) AS low,
    SUBSTRING_INDEX(GROUP_CONCAT(price ORDER BY time DESC), ',', 1) AS close,
    MAX(volume) - MIN(volume) AS volume       -- 分钟成交量（累计差分）
FROM monitor_zq_sssj_{date}
WHERE bond_code = :code
GROUP BY SUBSTRING(time, 1, 5)
ORDER BY minute
```

**⚠️ 注意**：`GROUP_CONCAT` 取首尾价格在大数据量下有性能风险，更优做法：
- **方案B1（推荐）**：Python侧聚合。查出该券当天所有tick（4708行，单券可控），用 pandas `resample` 聚合成分钟K
- **方案B2**：MySQL窗口函数（8.0+）`FIRST_VALUE/LAST_VALUE`

**Python聚合示例**（更清晰可控）：
```python
df = pd.read_sql("SELECT time, price, volume FROM monitor_zq_sssj_{date} WHERE bond_code=:c", ...)
df['minute'] = df['time'].str[:5]
kline = df.groupby('minute').agg(
    open=('price', 'first'),
    high=('price', 'max'),
    low=('price', 'min'),
    close=('price', 'last'),
    volume=('volume', lambda x: x.max() - x.min())
).reset_index()
```

**性能优化**：
- 历史日期分钟K **永不变** → 进程内LRU缓存（复用绿名单缓存的模式）
- 首次聚合 ~50ms，之后缓存命中 <1ms

### 3.3 缓存策略（资源节约关键）

```python
# 分钟K缓存：{(code, date): (kline_list, ts)}
_minute_kline_cache = {}
_KLINE_CACHE_TTL = 3600       # 历史K线不变，1小时
_KLINE_CACHE_MAX = 100        # 最多100个(券,日)组合

# 日K不缓存（直查已够快），或缓存更久
```

---

## 四、前端展示方案（ECharts K线）

### 4.1 复用现有 ECharts（已引入）

现有分时图用 ECharts，K线直接用 ECharts `candlestick` 类型：

```javascript
option = {
    xAxis: { data: klineData.map(k => k.date) },
    yAxis: [{ scale: true }, { scale: true, /* 成交量副轴 */ }],
    series: [
        {
            type: 'candlestick',
            data: klineData.map(k => [k.open, k.close, k.low, k.high]),  // ECharts顺序
            itemStyle: { color: '#ef232a', color0: '#14b143',           // 红涨绿跌(A股)
                         borderColor: '#ef232a', borderColor0: '#14b143' }
        },
        { type: 'line', name: 'MA5', data: klineData.map(k => k.ma5), smooth: true },
        { type: 'line', name: 'MA20', data: klineData.map(k => k.ma20), smooth: true },
        { type: 'bar', name: '成交量', yAxisIndex: 1, data: klineData.map(k => k.volume) }
    ]
}
```

### 4.2 分时/K线切换UI

在现有分时图弹窗加切换Tab：
```
[分时] [日K] [1分钟] [5分钟]
```
- 默认"分时"（保持现状）
- 点"日K" → 查 data_bond_daily_ods
- 点"1分钟" → 聚合 sssj（带缓存）

---

## 五、实施范围建议（分阶段）

### 阶段1（推荐先做）：日K图 ⭐
- 新增接口 `GET /api/monitor/kline/<bond_code>?period=day&end=YYYYMMDD&n=120`
- 直查 `data_bond_daily_ods`，返回 OHLC+均线
- 前端弹窗加"日K" Tab，ECharts candlestick 渲染
- **零新增存储，1个接口+前端Tab，1天内可完成**

### 阶段2（可选）：分钟K图
- 接口加 `period=1m/5m`
- 从 sssj 聚合（Python pandas）+ 进程内LRU缓存
- 需评估：分钟K使用频率是否值得

### 阶段3（未来，若分钟K高频）：预计算落库
- 收盘后定时任务，把当天分钟K聚合落 `bond_kline_1m` 表
- 仅在分钟K访问量大时才需要

---

## 六、资源消耗评估

| 方案 | 新增存储 | 查询CPU | 响应时间 |
|------|---------|---------|---------|
| 日K直查 | 0 | 极低 | <20ms |
| 分钟K聚合+缓存 | 0 | 低(首次) | 首次~50ms,缓存<1ms |
| 分钟K预落库 | ~日K的240倍 | 前置 | <20ms |

**结论**：资源有限场景，**阶段1（日K直查）+ 阶段2（分钟K聚合缓存）** 是最优解，零新增存储。

---

## 七、待你确认

1. **先做日K**（阶段1）？日K直查 data_bond_daily_ods，零成本，最实用
2. **是否需要分钟K**（阶段2）？还是日K就够？
3. 日K默认根数：**120根（约半年）** 合适？可配
4. 分钟K若做，用 **Python pandas 聚合 + LRU缓存**（不新建表）确认？
5. K线颜色：**红涨绿跌**（A股习惯）确认？
6. 前端交互：分时图弹窗加 **[分时][日K][1分钟]** 切换Tab 确认？

确认后我实施 + 验证。
