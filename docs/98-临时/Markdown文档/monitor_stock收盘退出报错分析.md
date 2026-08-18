# monitor_stock.py 收盘退出报错分析与解决方案

> 报错：`15:00:00 ERROR _write_redis_async [异步存储] Redis写入失败: monitor_gp_sssj_20260818:15:00:00, I/O operation on closed file`
> 日期：2026-08-18　状态：**待审核**

---

## 一、结论先行

**这不是 Redis 连接故障，而是"进程退出时的关闭时序竞态"。**
`I/O operation on closed file` 指的是 **loguru 日志队列的文件句柄已关闭**，
后台 Redis 线程写失败后想记 `logger.error`，却发现日志系统已先关闭。

**影响评估**：**基本无害**。15:00:00 是收盘时刻，该 tick 数据写入失败不影响交易
（收盘后数据；且 MySQL 侧通常已写入）。但报错信息误导，且暴露了退出流程不干净。

---

## 二、完整触发链（已核实源码）

### 关键事实
| 事实 | 位置 |
|------|------|
| `is_trading_time(15:00:00)` = **True**（`13:00 <= t <= 15:00` 含等号） | monitor_stock.py:2343 |
| 15:00:00 仍会执行 `process_func` → `save_dataframe_async` | 4116 |
| `save_dataframe_async` 把 Redis 写入**提交到后台线程池**（异步非阻塞） | 2153-2154 |
| `process_func` 返回后，`is_past_1500(datetime.now())`=True → `close_redis()` + `sys.exit(0)` | 4117-4120 |
| loguru 文件 sink 配置 **`enqueue=True`**（独立队列+后台线程写日志） | log_util.py:61 |
| `atexit` 注册了 `shutdown_storage`（等待存储线程） | 2174-2175 |

### 竞态时序
```
15:00:00 tick:
  ① process_func(15:00:00)
       └─ save_dataframe_async()
            └─ _redis_executor.submit(_write_redis_async, ...)   ← Redis任务进后台队列
  ② is_past_1500(now)=True
       ├─ redis_util.close_redis()      ← ★关闭Redis连接池（此时后台任务可能没跑完）
       └─ sys.exit(0)
            └─ 解释器关闭流程：
                 ├─ loguru atexit：关闭 enqueue=True 的日志队列文件句柄  ← ★日志先关
                 └─ 我们的 atexit：shutdown_storage()
                      ├─ _mysql_executor.shutdown(wait=True)   ← 先等MySQL(慢)
                      └─ _redis_executor.shutdown(wait=True)    ← 后等Redis
                           └─ 后台Redis线程此刻才执行 _write_redis_async
                                ├─ 写Redis失败（连接已被①close_redis关闭）
                                └─ logger.error(...)  ← 写入已关闭的日志队列
                                     → I/O operation on closed file  ❌
```

### 两个叠加的设计缺陷
1. **`close_redis()` 早于 `shutdown_storage()`**：连接池先关，后台任务再执行必然失败。
2. **loguru `enqueue=True` 的队列在 atexit 阶段先于业务线程关闭**：
   业务线程退出时的 `logger.error` 写入已关闭队列，报 `I/O operation on closed file`。
   （atexit 执行顺序 = 注册的逆序；loguru 的 sink 关闭由其内部管理，通常早于/穿插业务 atexit。）

---

## 三、解决方案（3个层次，推荐组合 A+B）

### 方案A【推荐·治本】：退出前先排空后台任务，再关连接池
**核心：调整退出顺序** —— 先 `shutdown_storage()`（等所有读写任务完成），
再 `close_redis()`，最后 `sys.exit()`。

**改动点**（monitor_stock.py 两处退出 4098、4119）：
```python
if is_past_1500(target_dt):
    print(f"当前时间 {target_dt} 已过15:00，程序退出")
    shutdown_storage()        # ★先等后台MySQL/Redis任务全部完成
    redis_util.close_redis()  # ★再关连接池
    sys.exit(0)
```
- 同时 `shutdown_storage()` 内部**Redis 应先于 MySQL 关闭**？不——
  应**都 wait=True 完成后再 close_redis**，顺序不再敏感。
- `atexit` 的 `shutdown_storage` 保留（幂等，二次调用 shutdown 无害）。

**效果**：后台 Redis 任务在连接关闭前跑完 → 不再写失败 → 不再有 error 日志 → 无竞态。

### 方案B【推荐·兜底】：15:00:00 tick 不再提交异步写，或收盘tick同步写
两种选择：
- **B1**：`is_trading_time` 上界改为 `< 15:00`（不含），即 **15:00:00 不采集**
  （收盘最后有效 tick 是 14:59:5x）。最干净，避免收盘tick的所有退出竞态。
- **B2**：保留15:00:00采集，但收盘tick改**同步写**（不进线程池），写完再退出。

> B1 更简单彻底；但需确认业务是否依赖 15:00:00 整点这个 tick（通常不依赖，
> 因为收盘集合竞价结果 15:00 后才出，实时采集到 14:59:5x 已足够）。

### 方案C【可选·加固】：_write_redis_async 内部防御
后台线程写日志前判断连接/日志状态，或 error 降级为"吞掉不记录"：
```python
def _write_redis_async(...):
    try:
        redis_util.save_dataframe_to_redis(...)
    except Exception as e:
        try:
            logger.error(f"[异步存储] Redis写入失败: {table_name}:{time_full}, {e}")
        except Exception:
            pass  # 退出阶段日志已关，静默吞掉，避免 I/O on closed file
```
- 治标不治本，但能**彻底消除 `I/O operation on closed file`** 这条噪音。

---

## 四、推荐实施：A + B1 + C（分层保险）

| 层 | 方案 | 作用 |
|----|------|------|
| 主 | **A**：退出前 `shutdown_storage()` 再 `close_redis()` | 治本，消除竞态 |
| 辅 | **B1**：`is_trading_time` 上界改 `< 15:00`（15:00:00不采集） | 从源头避免收盘tick异步写 |
| 兜底 | **C**：`_write_redis_async` 的 logger.error 包 try 吞异常 | 消除残留噪音 |

> 若你担心 B1 改变采集行为（少一个15:00整点tick），可只做 **A + C**，
> 同样能解决问题，且不改变数据采集范围。

---

## 五、待你确认

1. 是否接受 **A + C**（不改采集范围，最稳），还是 **A + B1 + C**（含15:00:00不采集）？
2. 15:00:00 整点这个 tick 业务上是否有用？（决定 B1 是否可做）
3. 确认后我实施 + 语法校验 + 模拟退出时序验证。
