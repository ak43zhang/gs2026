# -*- coding: utf-8 -*-
"""
monitor 模块常量集中管理
所有业务阈值、超时、批大小、时间窗口在此统一定义。

约定：
  - 所有数值必须有注释说明含义和来源
  - 新增常量先加在此文件，再修改调用方引用
  - 禁止在业务代码中写入新的魔法数字

更新日志：
  v1.0 (2026-10-07) 初始版本：集中 attack_conditions / tick / redis 阈值
  v1.1 (2026-10-07) 补充：市场时间 / 回测 / 进程管理 / 分析服务 / 可转债指标 全量常量
"""

# ============================================================
# 一、Tick 与采集配置
# ============================================================
class TickConfig:
    """实时采集 tick 循环配置"""
    INTERVAL = 3              # tick 间隔（秒），即每 3 秒一个采集周期
    FETCH_TIMEOUT = 2.5       # 单次采集超时（秒），必须 < INTERVAL
    RETRY_TIMEOUT = 1.5       # 重试间隔（秒）
    MAX_RETRIES = 3           # 单 tick 最大重试次数
    MAX_WORKERS = 13          # 采集线程池最大并发数


# ============================================================
# 二、Redis 配置
# ============================================================
class RedisConfig:
    """Redis 缓存 TTL 与窗口配置"""
    EXPIRE_SECONDS = 64800    # 实时数据 key 过期时间（18小时 = 6.5h × 3s/tick × 5000只）
    CACHE_TTL = 300           # 通用缓存 TTL（5分钟）
    WINDOW_SECONDS = 15       # 炸板/攻击统计窗口秒数（15s = 5 tick × 3s）


# ============================================================
# 三、TOP30 筛选条件
# ============================================================
class Top30Filter:
    """attack_conditions 筛选阈值"""
    # ── 股票筛选 ──
    STOCK_AMOUNT_RANK_MAX = 500    # 成交额排名上限（前500名）
    STOCK_ZF30_MIN = 0.2           # 30秒涨幅下限（%），过滤掉波动太小的
    STOCK_MOMENTUM_MIN = 50        # 动量下限（涨幅×成交额变化率×10000）
    STOCK_SCORE_RANK_MAX = 60      # 综合评分排名上限（前60名）

    # ── 可转债筛选 ──
    BOND_AMOUNT_RANK_MAX = 50      # 转债成交额排名上限
    BOND_ZF30_MIN = 0.2            # 转债30秒涨幅下限（%）
    BOND_MOMENTUM_MIN = 50         # 转债动量下限
    BOND_SCORE_RANK_MAX = 10       # 转债综合评分排名上限

    # ── 早盘 top10 筛选（更严格）──
    TOP10_ZF30_MIN = 0.2
    TOP10_MOMENTUM_MIN = 50
    TOP10_SCORE_RANK_MAX = 10


# ============================================================
# 四、主力资金配置
# ============================================================
class MainForceConfig:
    """主力资金判定阈值"""
    MIN_AMOUNT = 300000       # 最小成交额（元），低于此值不判定为主力
    MIN_VOLUME = 20000        # 最小成交量（手），低于此值不判定为主力
    VOLUME_BOOST_MAX = 0.2    # 量能突增上限（相对中位数，超过视为异常）
    VOLUME_BOOST_RATIO = 0.1  # 量能突增判定阈值（相对中位数超过 10% 视为突增）


# ============================================================
# 五、TOP30 多因子排名权重
# ============================================================
class RankWeight:
    """calculate_top30_v3 因子权重（权重之和必须 = 1.0）"""
    ZF30_WEIGHT = 0.30        # 30秒涨幅权重
    MOMENTUM_WEIGHT = 0.30    # 动量权重
    AMOUNT_RANK_WEIGHT = 0.20 # 成交额排名权重
    VOLUME_RATE_WEIGHT = 0.20 # 量能变化率权重

    # 百分位排名转换系数
    ZF30_PCT_FACTOR = 2       # zf_30 百分位放大系数（权重×2，与 rank 反向）
    SCORE_TOP_PCT = 0.80      # 综合评分取 top 80%


# ============================================================
# 六、大盘强度（APQD）阈值
# ============================================================
class MarketStrength:
    UP_RATE_STRONG = 0.60     # 上涨家数占比 > 60% 判定为强势
    DOWN_RATE_STRONG = 0.60   # 下跌家数占比 > 60% 判定为弱势
    PHASE_LOOKBACK = 20       # 大盘阶段计算回看 tick 数


# ============================================================
# 七、数据清洗阈值
# ============================================================
class CleanConfig:
    PRICE_CHANGE_PCT = 0.05  # 价格变动超过 5% 视为异常，用前值填充


# ============================================================
# 八、存储配置
# ============================================================
class StorageConfig:
    MYSQL_WORKERS = 4         # MySQL 写入线程池 worker 数
    REDIS_WORKERS = 4         # Redis 写入线程池 worker 数
    STORAGE_WORKERS = 2       # 存储提交线程池 worker 数
    BATCH_SIZE = 400          # 数据采集批大小（个股，每次请求数量）


# ============================================================
# 九、炸板分析阈值
# ============================================================
class ZhaBanConfig:
    PRICE_DROP_PCT = 0.03     # 炸板判定：从涨停回落超过 3%
    REBOUND_PCT = 0.02        # 回封判定：反弹超过 2%
    MIN_BOARD_TIME = 60       # 最少封板时间（秒）


# ============================================================
# 十、A股交易时间（盘中行为分析用）
# ============================================================
class MarketTime:
    """A股交易时间窗口（小时/分钟）"""
    OPEN_HOUR = 9
    OPEN_MINUTE = 30
    CLOSE_HOUR = 15
    CLOSE_MINUTE = 0

    AUCTION_START_HOUR = 9
    AUCTION_START_MINUTE = 25     # 集合竞价开始 09:25

    LUNCH_START_HOUR = 11
    LUNCH_START_MINUTE = 30       # 午间休市开始 11:30
    LUNCH_END_HOUR = 13
    LUNCH_END_MINUTE = 0          # 午间休市结束 13:00

    # ── 时段边界（datetime.time 对象，供 is_early_morning 等判断）──
    # 早盘：09:30:00 - 09:30:15（开盘前15秒，用于基准价计算）
    EARLY_MORNING_END_SECONDS = 15

    # 时段标签（用于 ztb_analysis 等模块）
    SESSION_AUCTION = "auction"    # 集合竞价 09:15-09:25
    SESSION_EARLY = "early"        # 早盘 09:30-10:00
    SESSION_MIDDAY = "midday"      # 盘中 10:00-14:30
    SESSION_CLOSING = "closing"    # 尾盘 14:30-15:00


# ============================================================
# 十一、行为分析阈值（monitor_stock 量价识别）
# ============================================================
class BehaviorThreshold:
    """量价行为识别关键阈值（_classify_behavior 等函数使用）"""
    # 价格位置（0=日低, 1=日高）
    POSITION_HIGH = 0.98       # 高位阈值（≥98% 视为高位）
    POSITION_MID_HIGH = 0.90   # 中高位
    POSITION_MID_LOW = 0.30    # 中低位
    POSITION_LOW = 0.20        # 低位阈值（≤20% 视为低位）

    # 量能阈值
    VOLUME_RATIO_HIGH = 5.0    # 高量能（量比 ≥ 5 倍）
    VOLUME_RATIO_MED = 2.0     # 中等放量（量比 ≥ 2 倍）
    VOLUME_RATIO_LOW = 0.5     # 缩量（量比 ≤ 0.5）

    # 涨跌幅阈值（%）
    PRICE_CHANGE_ZT = 9.5      # 接近涨停（≥9.5% 视为涨停附近）
    PRICE_CHANGE_HIGH = 1.0    # 大幅上涨（≥1%）
    PRICE_CHANGE_MED = 0.5     # 中等波动（≥0.5%）
    PRICE_CHANGE_LOW = 0.3     # 小幅波动（≥0.3%）
    PRICE_CHANGE_NEG_LOW = -0.5  # 小幅下跌（≤-0.5%）
    PRICE_CHANGE_NEG_HIGH = -0.3 # 微跌

    # 行为类型置信度
    CONFIDENCE_HIGH = 0.85     # 高置信度
    CONFIDENCE_MED = 0.80      # 中等置信度
    CONFIDENCE_LOW = 0.75      # 较低置信度
    CONFIDENCE_WATCH = 0.60    # 观察级置信度
    CONFIDENCE_EARLY_ZT = 0.90 # 早盘缩量涨停置信度

    # 时间窗口（hour, minute）元组，供 dt_time 比较
    TIME_EARLY_START = (9, 30)    # 早盘开始
    TIME_EARLY_END = (10, 0)      # 早盘结束
    TIME_LATE_START = (14, 30)    # 尾盘开始
    TIME_LATE_END = (15, 0)       # 尾盘结束

    # 默认估算均量（手），当历史数据不足时使用
    DEFAULT_AVG_VOLUME = 20000

    # 趋势信号振幅阈值（%），低于此值视为横盘
    TREND_RANGE_THRESHOLD = 0.5


# ============================================================
# 十二、可转债指标计算参数（bond_indicators / monitor_bond）
# ============================================================
class BondIndicatorConfig:
    """可转债技术指标计算参数"""
    # 斜率计算窗口
    SLOPE_WINDOW_2M = 120      # 2分钟窗口（秒）= 40 tick × 3s
    SLOPE_HALFLIFE_SHORT = 30  # 短期半衰期（秒）
    SLOPE_HALFLIFE_LONG = 180  # 长期半衰期（秒）
    SLOPE_HALFLIFE_MEDIUM = 75 # 中期半衰期（秒）

    # 10分钟 EWLR 缓存长度（750s/3s ≈ 250，留余量取 500）
    SLOPE_CACHE_MAXLEN = 500

    # 变化率计算最小数据点数
    MIN_DATA_POINTS_2M = 5     # 2分钟窗口最少需要 5 个数据点
    MIN_DATA_POINTS_FULL = 8   # 全量窗口最少需要 8 个数据点

    # 大盘趋势判断阈值
    TREND_SIGNIFICANCE = 0.5   # 振幅 ≥ 0.5% 才判定有趋势（否则横盘）
    POSITION_THRESHOLD = 0.2   # 高低点位置阈值（≤20% 或 ≥80% 才视为极端）

    # 日内高低点哨兵值（用作未初始化标记）
    DAY_HIGH_SENTINEL = -999.0  # 日内最高涨幅哨兵（初始化用）
    DAY_LOW_SENTINEL = 999.0    # 日内最低涨幅哨兵（初始化用）
    NEW_LOW_DISTANCE_SENTINEL = 999.0  # 新低距离哨兵（分钟）

    # 10分钟斜率半衰期
    SLOPE_10M_HALFLIFE = 150


# ============================================================
# 十三、可转债采集与缓存（monitor_bond）
# ============================================================
class BondCollectConfig:
    """可转债数据采集参数"""
    TDX_PORT = 7709                # 通达信行情端口（所有券商 TDX 服务器统一端口）
    BOND_CACHE_TTL = 3600          # 债券代码列表缓存 TTL（1小时）
    SCHEME_CACHE_TTL = 30          # 匹配方案缓存 TTL（秒）
    SNAPSHOT_EXPIRE_SECONDS = 57600  # 快照 Redis 过期时间（16小时）
    TDX_BATCH_SIZE = 80            # 单次 get_security_quotes 最大债券数
    RETRY_SLEEP_BASE = 0.2         # 重试退避基数（秒），实际 = base × (attempt+1)
    RETRY_SLEEP_BASE_COLLECT = 0.3 # 采集失败重试退避基数（秒）
    SNAPSHOT_MAX_WORKERS = 1       # 快照线程池 worker 数

    # 个券斜率计算半衰期
    SLOPE_HALF_LIFE = 30           # 默认半衰期（秒）


# ============================================================
# 十四、回测配置（backtest_bond）
# ============================================================
class BacktestConfig:
    """量化回测通用参数"""
    INITIAL_CAPITAL = 1_000_000.0  # 初始资金（元）
    BATCH_SIZE = 200               # 回测批量处理大小
    MAX_WORKERS = 8                # 回测并行线程数
    PROFIT_FACTOR_SENTINEL = 999   # 盈亏比哨兵值（无亏损时返回）
    STOP_LOSS_DEFAULT = 3.0        # 默认止损（%）
    TAKE_PROFIT_DEFAULT = 5.0      # 默认止盈（%）

    # 回测结果缓存
    CACHE_TTL_DAYS = 7             # 回测结果缓存天数
    CACHE_TTL_SECONDS = 7 * 24 * 3600  # 回测结果缓存秒数
    MAX_HISTORY = 30               # 历史回测记录最大条数

    # 时间
    MARKET_OPEN_TIME = "09:30:00"
    MARKET_CLOSE_TIME = "15:00:00"
    LUNCH_START_TIME = "11:30:00"
    LUNCH_END_TIME = "13:00:00"


# ============================================================
# 十五、进程管理配置（process_manager / scheduler）
# ============================================================
class ProcessConfig:
    """ProcessManager 进程管理参数"""
    MAX_INSTANCES = 5              # 单服务最大实例数
    STARTUP_DELAY_SECONDS = 5      # 启动后等待时间（秒）
    SUBPROCESS_TIMEOUT = 600       # 子进程超时（秒 = 10分钟）
    STDERR_TAIL_CHARS = 800        # 错误日志尾部截断长度
    UUID_HEX_LENGTH = 8            # execution_id 中 UUID 截断长度
    HTTP_PORT = 8080               # 调度器本地 HTTP 端口
    DEFAULT_POLLING_SECONDS = 1    # 轮询间隔（秒）


# ============================================================
# 十六、公告/事件分析服务（notice_analysis / domain_analysis）
# ============================================================
class AnalysisServiceConfig:
    """AI 分析服务缓存与评分配置"""
    # Redis TTL（秒）
    DETAIL_TTL_SECONDS = 48 * 3600   # 详情缓存（48小时）
    TIMELINE_TTL_SECONDS = 72 * 3600 # 时间线缓存（72小时）

    # 隔夜评分等级（S/A/B/C/D）
    GRADE_S_MIN = 85    # S级：≥85分
    GRADE_A_MIN = 70    # A级：70-84分
    GRADE_B_MIN = 50    # B级：50-69分
    GRADE_C_MIN = 30    # C级：30-49分
    # D级：<30分

    # 数据完整性
    REDIS_MIN_ITEMS = 100  # Redis 数据少于此值时回源 MySQL

    # 分页
    DEFAULT_PAGE_SIZE = 20  # 默认分页大小


# ============================================================
# 十七、涨停分析服务（ztb_analysis）
# ============================================================
class ZTBAnalysisConfig:
    """涨停板分析服务配置"""
    DETAIL_TTL_SECONDS = 48 * 3600   # 详情缓存（48小时）
    TIMELINE_TTL_SECONDS = 72 * 3600 # 时间线缓存（72小时）

    # A股代码前缀（用于 SQL REGEXP 过滤）
    CODE_PREFIX_MAIN = r"^(600|601|603|605|000|001|002|003)"  # 沪深主板
    CODE_PREFIX_STAR = r"^688"                                 # 科创板
    CODE_PREFIX_GEM = r"^30"                                   # 创业板

    # 涨停时间归段
    ZT_TIME_AUCTION = "auction"   # 集合竞价涨停
    ZT_TIME_EARLY = "early"       # 早盘涨停 09:30-10:00
    ZT_TIME_MIDDAY = "midday"     # 盘中涨停 10:00-14:30
    ZT_TIME_CLOSING = "closing"   # 尾盘涨停 14:30-15:00


# ============================================================
# 十八、蓝规 executor（blue_executor）
# ============================================================
class BlueExecutorConfig:
    """蓝规竞价执行器参数"""
    STOCK_THRESHOLD_DEFAULT = 5.0  # 默认股票涨幅阈值（%）
    TOP_N_DEFAULT = 5              # 默认取前 N 只


# ============================================================
# 十九、智能报告（smart_report_service）
# ============================================================
class ReportConfig:
    """智能报告生成参数"""
    TRUNC_TITLE = 80          # 标题截断长度
    TRUNC_LOGIC = 120         # 逻辑说明截断长度
    TRUNC_DETAIL = 100        # 详情截断长度
    TRUNC_KEY_POINT = 100     # 要点截断长度
    TRUNC_JUDGMENT = 80       # 判断截断长度

    TOP_ITEMS_IMPORTANT = 10  # 重要级阈值（前10名）
    TOP_ITEMS_WATCH = 30      # 关注级阈值（前30名）

    # 报告分段
    SECTION_DEPTH_BIZ = 12    # 业务深度分析起始索引
    SECTION_DEPTH_CD = 22     # 持仓/CD 分析起始索引

    # 权重说明
    WEIGHT_DOMAIN = 3         # 领域分析权重
    WEIGHT_NEWS = 2           # 新闻分析权重
    WEIGHT_ZTB = 1            # 涨停分析权重


# ============================================================
# 二十、价格区间（merge 时涨跌停幅度映射）
# ============================================================
class PriceLimitConfig:
    """股票/转债价格涨跌停幅度与区间"""
    # 主板（沪深 60/00/001/002/003 开头）
    MAIN_BOARD_PRICE_MIN = 3    # 主板最低有效价（元）
    MAIN_BOARD_PRICE_MAX = 100  # 主板最高有效价（元）

    # 创业板（300/301 开头）
    GEM_PRICE_MIN = 5
    GEM_PRICE_MAX = 200

    # 科创板（688 开头）
    STAR_PRICE_MIN = 10
    STAR_PRICE_MAX = 500

    # 可转债（11/12 开头）
    BOND_PRICE_MIN = 110
    BOND_PRICE_MAX = 250

    # 默认上限（未知板块）
    DEFAULT_PRICE_MAX = 1000

    # 涨跌幅计算精度
    ZF_ROUND_DECIMALS = 2      # 涨幅保留小数位


# ============================================================
# 二十一、文本处理（PDF/文档 reader）
# ============================================================
class TextProcessConfig:
    """文档分段与处理参数"""
    MAX_SEGMENT_LEN = 100      # PDF 单段最大长度（字符）


# ============================================================
# 二十二、行为分析向量化参数（monitor_stock）
# ============================================================
class BehaviorVectorConfig:
    """向量化行为识别参数（_vectorized_behavior 使用）"""
    # 价格质量因子 Sigmoid 半衰期参数（均价=K时 quality≈0.82）
    PRICE_QUALITY_K = 1.0

    # 量能因子归一化基准（量比 ÷ 5.0，clip 到 [0,1]）
    VOLUME_FACTOR_DIVISOR = 5.0

    # 涨跌幅因子阈值
    PCP_FACTOR_THRESHOLD = 0.5  # |涨跌幅| ≥ 0.5% 时因子=1

    # 行为判定阈值
    BEHAVIOR_DUMP_POSITION = 0.98   # 拉高出货：位置 ≥ 98%
    BEHAVIOR_DUMP_PCT = 1.0         # 拉高出货：涨幅 ≥ 1%
    BEHAVIOR_DUMP_VOL = 5           # 拉高出货：量比 ≥ 5
    BEHAVIOR_PANIC_POSITION = 0.90  # 恐慌抛售：位置 ≥ 90%
    BEHAVIOR_PANIC_PCT = -0.5       # 恐慌抛售：涨幅 ≤ -0.5%

    # 小数比较精度
    FLOAT_EPSILON = 1e-6           # 浮点数零值判定阈值


# ============================================================
# 二十三、动量计算（monitor_stock calculate_top30_v3）
# ============================================================
class MomentumConfig:
    """动量指标计算参数"""
    MOMENTUM_MULTIPLIER = 10000   # 动量放大系数（涨幅% × 成交额变化率 × 10000）
    VARCHAR_LEN_FACTOR = 1.5      # 动态 VARCHAR 长度系数（max_len × 1.5）
    VARCHAR_LEN_MIN = 10           # VARCHAR 最小长度
    VARCHAR_LEN_DEFAULT = 30       # VARCHAR 默认长度（max_len 为空时）
    DUPLICATE_VALIDATE = "1:1"    # 去重后校验模式（代码唯一）


# ============================================================
# 二十四、MySQL 错误码重试
# ============================================================
class MySQLErrorCode:
    """MySQL 可重试错误码"""
    DEADLOCK = "1213"      # 死锁，重试
    LOCK_WAIT = "1205"     # 锁等待超时，重试
    DUPLICATE = "1061"     # 重复键，不重试（仅记录）


# ============================================================
# 二十五、报告服务（report_service 文件大小）
# ============================================================
class FileSizeConfig:
    """文件大小单位换算"""
    KB = 1024   # 1 KB = 1024 bytes
