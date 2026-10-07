# 常量管理最佳实践

## 为什么需要常量集中

魔法数字散落的代价：
- 修改阈值需要在多个文件查找替换，容易遗漏
- 新成员看不懂数字含义，需要猜业务背景
- 相同值在不同地方可能不一致（如某处 0.2、某处 0.3）
- 无法全局搜索"哪些地方用了这个阈值"

## 组织规范

### 按业务域分类

```python
class TickConfig:          # 采集循环参数
class RedisConfig:         # 缓存 TTL
class Top30Filter:         # 筛选条件
class RankWeight:          # 多因子权重
class MarketStrength:      # 大盘指标阈值
class BehaviorThreshold:   # 量价行为识别
class BondIndicatorConfig: # 可转债技术指标
class BacktestConfig:      # 回测参数
class ProcessConfig:       # 进程管理
class AnalysisServiceConfig: # AI 分析服务
```

### 命名规范

```python
# 阈值类 → 全大写下划线，带 _MIN / _MAX / _THRESHOLD
STOCK_ZF30_MIN = 0.2
STOCK_SCORE_RANK_MAX = 60

# 权重类 → 带 _WEIGHT 后缀
ZF30_WEIGHT = 0.30

# 超时/间隔 → 带 _SECONDS / _MS 后缀
EXPIRE_SECONDS = 64800
FETCH_TIMEOUT = 2.5

# 大小/数量 → 带 _SIZE / _COUNT / _WORKERS 后缀
MAX_WORKERS = 13
BATCH_SIZE = 400

# 哨兵值 → 带 _SENTINEL 后缀
DAY_HIGH_SENTINEL = -999.0
```

### 约束检查

```python
# 权重之和校验（运行时断言，防止误改）
assert abs((RankWeight.ZF30_WEIGHT + RankWeight.MOMENTUM_WEIGHT
             + RankWeight.AMOUNT_RANK_WEIGHT + RankWeight.VOLUME_RATE_WEIGHT) - 1.0) < 1e-9
```

## 迁移步骤

1. 扫描项目中所有魔法数字（`scan_magic_numbers.py`）
2. 识别重复出现、有业务含义的值
3. 按业务域归类，写入 `constants.py`
4. 逐文件替换硬编码值为 `constants.Xxx.YYY`
5. 替换后运行测试确保行为一致
6. 提交 git

## 禁忌

- ❌ 不要把随机数/随机阈值放进去（如 `3.14159` 就是 π，不需要常量化）
- ❌ 不要把只出现一次的硬编码 ID/URL/路径放进去
- ❌ 不要把所有数字都放进去（降低可读性）
- ✅ 只放：业务规则阈值、重复出现的配置值、超时/批大小/权重等
