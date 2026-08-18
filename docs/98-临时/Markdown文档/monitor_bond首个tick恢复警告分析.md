# monitor_bond.py 首个tick恢复警告 —— 问题分析与解决方案

> 日期：2026-08-18　状态：**待审核**（审核通过后实施）

---

## 一、警告日志回顾

```
09:04:59 WARNING _load_tdx_servers  加载TDX服务器配置失败: No such file: configs/tdx_ips.json
09:25:33 WARNING deal_zq_works      [债券大盘涨跌差] MySQL恢复失败(归零): Table 'gs.monitor_zq_apqd_20260818' doesn't exist
09:25:34 INFO    recover_snapshot   [快照] 无可用快照 date=20260818, 从0开始累积
09:25:34 WARNING _recover_indicators [indicators] 恢复失败(降级运行): Table 'gs.monitor_zq_sssj_20260818' doesn't exist
```

---

## 二、逐条问题定位（已核实源码）

### 问题1：TDX 服务器配置文件缺失（09:04:59）
- **位置**：`monitor_bond.py:53 _load_tdx_servers()`
- **原因**：读取 `src/gs2026/configs/tdx_ips.json`，文件不存在。
- **影响**：TDX 行情源服务器列表用默认值，**不影响数据采集**（有内置默认服务器）。
- **性质**：独立配置问题，与首个tick无关。

### 问题2/3/4：首个tick恢复"表不存在"（09:25:33-34）核心问题
三条警告本质是**同一个根因**：

| 警告 | 位置 | 读取的表 |
|------|------|---------|
| 债券大盘涨跌差恢复失败 | `deal_zq_works:2044` | `monitor_zq_apqd_{date}` |
| 快照无可用 | `snapshot_cache:recover_snapshot` | Redis + `snapshot_backup` |
| indicators恢复失败 | `_recover_indicators:520` | `monitor_zq_sssj_{date}` |

**根因（时序矛盾）**：
```
主循环 09:25:30 集合竞价首个tick触发 deal_zq_works
  │
  ├─ 2044行：读 monitor_zq_apqd_20260818  ← 表还不存在（今天首次开盘）
  ├─ 2117行：compute_ext_indicators → _recover_indicators
  │           读 monitor_zq_sssj_20260818  ← 表还不存在
  │
  └─ 2144行：save_dataframe_async(df_now, sssj_table...)
              ↑ 这一步才用 CREATE TABLE IF NOT EXISTS 首次建表
```

**关键结论**：
- 这些恢复函数（`_recover_indicators` / `recover_snapshot` / 大盘涨跌差恢复）设计目的是
  **"程序盘中崩溃重启后，从当天已写入的数据接续累积"**。
- **当天全新开盘的首次启动**，表本来就不存在（要先写才有），恢复失败是**必然且正常**的。
- **代码已做降级处理**（`except` 捕获 + 归零/从0累积 + `_indicator_recovered=True`），
  首个tick的计算结果是**正确的**（见下方验证）。

### 首个tick计算正确性验证（源码级）
`compute_ext_indicators`（638-666行）对每只债券：
```python
# peak_vol_bias：首tick时 _peak_vol_state[code] 不存在
if code not in _peak_vol_state:
    _peak_vol_state[code] = {'max_amount': 0, 'price_at_max': price}
if amount > pv['max_amount']:          # amount>0 → 立即更新
    pv['max_amount'] = amount; pv['price_at_max'] = price
bias = (price - price)/price*100 = 0   # ✅ 首tick bias=0 正确

# high_distance：首tick时 _high_state[code] 不存在
if code not in _high_state:
    _high_state[code] = {'max_cpct': cpct}
high_dist = cpct - cpct = 0            # ✅ 首tick high_dist=0 正确
```
**结论**：即使恢复失败，首个tick的 `peak_vol_bias`、`high_distance`、`slope` 等指标
从0开始累积，**结果数据正常**，不会出现 NaN 或错误值。

---

## 三、你的两个期望 —— 逐一回应

### 期望A：「首个tick用到前面tick时，因无前tick需重新设计以算出正常结果」

**核实结论**：**当前代码已经满足，无需重新设计**。
- 首个tick的所有累积型指标（peak_vol/high_distance/slope）都用
  `if code not in state: 初始化为当前值` 的模式，天然处理"无前tick"。
- 唯一"用到前tick"的是**大盘强度zf_30/momentum**（2160-2172行），
  它已有专门的早盘处理：`get_early_morning_baseline(min_time="09:30:00")`，
  且明确**跳过09:30之前的集合竞价数据**（因竞价期债券无成交量会导致NaN）。

**唯一可优化点**（非bug，是日志噪音）：
- 恢复失败的 3 条 WARNING 在"当天首次启动"是正常现象，却用 WARNING 级别，
  容易误以为出错。**建议：首次启动场景降为 INFO 或 DEBUG**，减少误报。

### 期望B：「查询应在写入之后。写入可能在09:25:30后，查询默认改到09:26:00」

**核实结论**：这里有个**认知需要对齐**——

1. **恢复查询（问题2/3/4）本身不需要改时机**：
   - 它们是"启动时一次性恢复历史"，当天首次启动**本就没有历史**，
     延迟到 09:26:00 查询**依然查不到**（除非09:25:30那个tick已写入）。
   - 09:25:30 集合竞价tick会写入一条数据，但：
     - `_recover_indicators` 是 `_indicator_recovered` 标志控制的**一次性**恢复，
       首个tick已置 `True`，**第二个tick不会再恢复**（也不需要）。

2. **真正合理的改进**：让**恢复读取发生在首次写入之后**，或**跳过首个tick的恢复**。
   有两种方案（见第四节）。

---

## 四、解决方案（3个独立项，可分别选择）

### 方案1【推荐·低风险】：区分"首次启动"与"重启恢复"，降低日志级别 + 智能跳过

**改动点**：
- `_recover_indicators` / 大盘涨跌差恢复 / `recover_snapshot`：
  当检测到"表不存在"（首次开盘），日志从 WARNING → INFO，
  文案改为"首次开盘无历史数据，从0累积（正常）"。
- **不改变任何计算逻辑**，只消除误导性告警。

**优点**：零风险，纯日志优化，不动数据流。
**缺点**：不改变"首个tick尝试恢复"的行为（但该行为本就无害）。

### 方案2【可选·中风险】：恢复读取延迟到"确认表存在"后

**改动点**：
- 在 `_recover_indicators` 等恢复函数入口，先用
  `SHOW TABLES LIKE 'monitor_zq_sssj_{date}'` 判断表是否存在：
  - 不存在 → 直接标记 `_indicator_recovered=True` 并 INFO 记录"首次开盘"，**不执行查询**（避免报错）。
  - 存在 → 正常恢复（盘中重启场景）。

**优点**：彻底消除"表不存在"异常，逻辑更清晰。
**缺点**：多一次 SHOW TABLES 查询（开销极小，仅首个tick一次）。

### 方案3【针对期望B·需确认】：调整集合竞价采集/恢复的对齐时刻

**现状**：
- `next_trading_start` 的 `morning_start = 09:25:30`（monitor_stock.py:2366）
  → 休眠到 09:25:30 唤醒，首个tick在集合竞价时段。
- 集合竞价（09:25:30-09:30）只采集一次数据。

**若你希望"恢复查询延迟到09:26:00"**：
- 可将**恢复逻辑的触发**从"首个tick"延迟到"首次写入成功之后的下一个tick"，
  或干脆**在 09:30 正式开盘后才执行恢复**（此时表必然已建）。
- **但这对全新开盘无意义**（无历史可恢复），仅对"09:26后重启"场景有用。

**需要你确认**：期望B的真实目标是
- (a) 只是想消除"表不存在"报错？→ 方案2 已解决。
- (b) 确实有"盘中重启后要能恢复到最新"的需求？→ 需方案2（判断表存在）+ 保留每次重启恢复。

---

## 五、我的建议

**采用 方案1 + 方案2 组合**（先判断表存在，不存在则静默从0开始）：
1. 彻底消除 3 条误导性 WARNING（表不存在时不查询，直接 INFO）。
2. 保留盘中重启的恢复能力（表存在时正常恢复）。
3. **不改任何计算逻辑**，首个tick结果本就正确。
4. TDX配置缺失（问题1）单独补一个默认 `tdx_ips.json` 或降级日志。

**不建议**改集合竞价对齐时刻（方案3），因为：
- 首个tick计算已验证正确（bias/high_dist=0）；
- 延迟查询对"全新开盘"无收益；
- 改时序风险高于收益。

---

## 六、待你确认的问题

1. 期望B的真实目标是 (a) 消除报错 还是 (b) 有盘中重启恢复需求？
2. 是否同意"方案1+方案2组合"（判断表存在 + 降日志级别）？
3. 问题1（tdx_ips.json）是否要我一并补默认配置文件？
4. 是否需要我实测：模拟表不存在场景，验证首个tick数据确实正常（bias/high_dist=0）？
```
