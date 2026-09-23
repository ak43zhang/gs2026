"""
过滤配置类

字段命名与前端 backtrace.js / monitor.html 过滤器保持一致语义。
每个"前N"过滤器支持 mode（'ranking' | 'predicate'）：
  - ranking: 基于候选池S取前N
  - predicate: 基于全部原始数据取前N
"""
from typing import Optional, Dict, Any
from dataclasses import dataclass


@dataclass
class FilterConfig:
    """过滤配置"""

    # ===== 股票过滤配置 =====
    stock_industry: Optional[str] = None       # 行业联动（industry_name精确匹配）
    stock_bond_filter: bool = False            # 转债模式：仅显示有转债的股票
    stock_green_list: bool = False             # 隐藏绿名单
    stock_topn_sectors: int = 0                # 仅行业次数前N
    stock_topn_sectors_pct: int = 0            # 仅行业涨幅前N
    stock_topn_window: int = 0                 # 仅前N区间次数
    stock_topn_count: int = 0                  # 仅前N次数
    stock_topn_change_pct: int = 0             # 仅前N涨跌幅
    stock_topn_amount: int = 0                 # 仅前N金额
    stock_min1_amount_topn: int = 0            # 仅1分钟金额前N
    stock_min1_change_min: float = 0.0         # 1分钟涨幅 > N（%）【兼容旧版】
    stock_min1_change_max: Optional[float] = None  # 【新增】1分钟涨幅区间最大值
    # 模式（'ranking' | 'predicate'）
    stock_change_min: float = 0.0              # 涨跌幅 > N（%）【兼容旧版】
    stock_change_max: Optional[float] = None   # 【新增】涨跌幅区间最大值
    stock_topn_sectors_mode: str = 'ranking'
    stock_topn_sectors_pct_mode: str = 'ranking'
    stock_topn_window_mode: str = 'ranking'
    stock_topn_count_mode: str = 'ranking'
    stock_topn_change_pct_mode: str = 'ranking'
    stock_topn_amount_mode: str = 'ranking'
    stock_change_min_mode: str = 'ranking'
    stock_change_range_mode: str = 'ranking'     # 【新增】涨跌幅区间模式
    stock_min1_amount_topn_mode: str = 'ranking'
    stock_min1_change_min_mode: str = 'ranking'
    stock_min1_change_range_mode: str = 'ranking'  # 【新增】1分钟涨幅区间模式

    # 【新增】股票大盘条件
    stock_market_tick_diff_filter: bool = False   # 启用股票大盘Tick差过滤
    stock_market_tick_diff_threshold: float = 0.0  # 股票大盘Tick差阈值

    # 【新增】股票大盘JSON指标条件（五个指标，区间模式）
    stock_mkt_slope_2m_min: Optional[float] = None   # 大盘加权斜率(2min)最小值
    stock_mkt_slope_2m_max: Optional[float] = None   # 大盘加权斜率(2min)最大值
    stock_mkt_slope_5m_min: Optional[float] = None   # 大盘加权斜率(5min)最小值
    stock_mkt_slope_5m_max: Optional[float] = None   # 大盘加权斜率(5min)最大值
    stock_mkt_slope_15m_min: Optional[float] = None  # 大盘加权斜率(15min)最小值
    stock_mkt_slope_15m_max: Optional[float] = None  # 大盘加权斜率(15min)最大值
    stock_mkt_vwap_bias_min: Optional[float] = None  # 大盘VWAP偏离最小值
    stock_mkt_vwap_bias_max: Optional[float] = None  # 大盘VWAP偏离最大值
    stock_mkt_acceleration_min: Optional[float] = None  # 大盘价格加速度最小值
    stock_mkt_acceleration_max: Optional[float] = None  # 大盘价格加速度最大值

    # 【新增】股票停攻时长条件
    stock_stop_duration_lt: int = 0            # 停攻时长小于N秒，0=不启用
    stock_stop_duration_lt_mode: str = 'ranking'

    # 【新增】股票 主力净额/峰值净额 比值大于N（0=不启用）
    stock_net_ratio_gt: float = 0.0            # main_net_amount / max_cumulative_main_net > N

    # ===== 债券过滤配置 =====
    bond_industry: Optional[str] = None        # 行业联动
    bond_green_list: bool = False              # 隐藏绿名单
    bond_topn_sectors: int = 0                 # 仅行业次数前N
    bond_topn_sectors_pct: int = 0             # 仅行业涨幅前N
    bond_topn_amount: int = 0                  # 仅前N金额
    bond_topn_window: int = 0                  # 仅前N区间次数
    bond_topn_count: int = 0                   # 仅前N次数
    bond_topn_change_pct: int = 0              # 仅前N涨跌幅
    bond_min1_amount_topn: int = 0             # 仅1分钟金额前N
    bond_min1_change_min: float = 0.0          # 1分钟涨幅 > N（%）
    bond_min1_change_max: Optional[float] = None   # 【新增】1分钟涨幅区间最大值
    bond_change_min: float = 0.0               # 涨跌幅 > N（%）
    bond_change_max: Optional[float] = None        # 【新增】涨跌幅区间最大值
    bond_min1_amount_topn_mode: str = 'ranking'
    bond_min1_change_min_mode: str = 'ranking'
    bond_min1_change_range_mode: str = 'ranking'   # 【新增】1分钟涨幅区间模式
    bond_change_min_mode: str = 'ranking'
    bond_change_range_mode: str = 'ranking'        # 【新增】涨跌幅区间模式
    # 模式
    bond_topn_sectors_mode: str = 'ranking'        # 【新增】
    bond_topn_sectors_pct_mode: str = 'ranking'
    bond_topn_amount_mode: str = 'ranking'
    bond_topn_window_mode: str = 'ranking'
    bond_topn_count_mode: str = 'ranking'
    bond_topn_change_pct_mode: str = 'ranking'

    # 【新增】债券大盘条件
    bond_market_tick_diff_filter: bool = False   # 启用债券大盘Tick差过滤
    bond_market_tick_diff_threshold: float = 0.0  # 债券大盘Tick差阈值

    # 【新增】债券大盘JSON指标条件（五个指标，区间模式）
    bond_mkt_slope_2m_min: Optional[float] = None   # 大盘加权斜率(2min)最小值
    bond_mkt_slope_2m_max: Optional[float] = None   # 大盘加权斜率(2min)最大值
    bond_mkt_slope_5m_min: Optional[float] = None   # 大盘加权斜率(5min)最小值
    bond_mkt_slope_5m_max: Optional[float] = None   # 大盘加权斜率(5min)最大值
    bond_mkt_slope_15m_min: Optional[float] = None  # 大盘加权斜率(15min)最小值
    bond_mkt_slope_15m_max: Optional[float] = None  # 大盘加权斜率(15min)最大值
    bond_mkt_vwap_bias_min: Optional[float] = None  # 大盘VWAP偏离最小值
    bond_mkt_vwap_bias_max: Optional[float] = None  # 大盘VWAP偏离最大值
    bond_mkt_acceleration_min: Optional[float] = None  # 大盘价格加速度最小值
    bond_mkt_acceleration_max: Optional[float] = None  # 大盘价格加速度最大值

    # 【新增】债券个股JSON指标条件（个股级，区间模式，取自每债券 ext_indicators）
    bond_slope_2m_min: Optional[float] = None   # 个股加权斜率(2min)最小值
    bond_slope_2m_max: Optional[float] = None   # 个股加权斜率(2min)最大值
    bond_slope_5m_min: Optional[float] = None   # 个股加权斜率(5min)最小值
    bond_slope_5m_max: Optional[float] = None   # 个股加权斜率(5min)最大值
    bond_slope_15m_min: Optional[float] = None  # 个股加权斜率(15min)最小值
    bond_slope_15m_max: Optional[float] = None  # 个股加权斜率(15min)最大值
    bond_change_1m_min: Optional[float] = None  # 个股1分钟变化率最小值
    bond_change_1m_max: Optional[float] = None  # 个股1分钟变化率最大值
    bond_price_accel_min: Optional[float] = None  # 个股价格加速度最小值
    bond_price_accel_max: Optional[float] = None  # 个股价格加速度最大值

    # 【新增】债券停攻时长条件
    bond_stop_duration_lt: int = 0             # 停攻时长小于N秒，0=不启用
    bond_stop_duration_lt_mode: str = 'ranking'

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'FilterConfig':
        """从字典创建配置（兼容前端多种字段命名）"""
        def _int(*keys):
            for k in keys:
                if k in data and data[k] is not None:
                    try:
                        return int(data[k])
                    except (ValueError, TypeError):
                        return 0
            return 0

        def _float(*keys, default=0.0):
            for k in keys:
                if k in data and data[k] is not None:
                    val = data[k]
                    if val == '' or val == '':  # 空字符串视为 default
                        return default
                    try:
                        return float(val)
                    except (ValueError, TypeError):
                        return default
            return default

        def _bool(*keys):
            for k in keys:
                if k in data and data[k] is not None:
                    return bool(data[k])
            return False

        def _str(*keys):
            for k in keys:
                if k in data and data[k]:
                    return str(data[k])
            return None

        def _mode(*keys):
            for k in keys:
                if k in data and data[k] in ('ranking', 'predicate'):
                    return data[k]
            return 'ranking'

        return cls(
            # 股票：兼容 stock_industry / industry
            stock_industry=_str('stock_industry', 'industry'),
            stock_bond_filter=_bool('stock_bond_filter', 'bond_mode', 'bond'),
            stock_green_list=_bool('stock_green_list', 'green_list_stock'),
            stock_topn_sectors=_int('stock_topn_sectors', 'topn_industry', 'topn_sectors'),
            stock_topn_sectors_pct=_int('stock_topn_sectors_pct', 'topn_industry_pct', 'topn_sectors_pct'),
            stock_topn_window=_int('stock_topn_window', 'topn_window'),
            stock_topn_count=_int('stock_topn_count', 'topn_count'),
            stock_topn_change_pct=_int('stock_topn_change_pct', 'topn_change_pct'),
            stock_topn_amount=_int('stock_topn_amount', 'topn_amount'),
            stock_min1_amount_topn=_int('stock_min1_amount_topn'),
            # 【修改】区间字段使用 default=None，空值不触发过滤
            stock_min1_change_min=_float('stock_min1_change_min', default=None),
            stock_min1_change_max=_float('stock_min1_change_max', default=None),
            stock_change_min=_float('stock_change_min', 'change_min', default=None),
            stock_change_max=_float('stock_change_max', default=None),
            stock_topn_sectors_mode=_mode('stock_topn_sectors_mode', 'topn_sectors_mode', 'topn_industry_mode'),
            stock_topn_sectors_pct_mode=_mode('stock_topn_sectors_pct_mode', 'topn_sectors_pct_mode', 'topn_industry_pct_mode'),
            stock_topn_window_mode=_mode('stock_topn_window_mode', 'topn_window_mode'),
            stock_topn_count_mode=_mode('stock_topn_count_mode', 'topn_count_mode'),
            stock_topn_change_pct_mode=_mode('stock_topn_change_pct_mode', 'topn_change_pct_mode'),
            stock_topn_amount_mode=_mode('stock_topn_amount_mode', 'topn_amount_mode'),
            stock_min1_amount_topn_mode=_mode('stock_min1_amount_topn_mode', 'min1_amount_topn_mode'),
            stock_min1_change_min_mode=_mode('stock_min1_change_min_mode'),
            stock_change_min_mode=_mode('stock_change_min_mode', 'change_min_mode'),
            # 【新增】区间模式
            stock_change_range_mode=_mode('stock_change_range_mode', 'change_range_mode'),
            stock_min1_change_range_mode=_mode('stock_min1_change_range_mode', 'min1_change_range_mode'),
            # 【新增】股票大盘条件
            stock_market_tick_diff_filter=_bool('stock_market_tick_diff_filter'),
            stock_market_tick_diff_threshold=_float('stock_market_tick_diff_threshold', default=0.0),
            # 【新增】股票大盘JSON指标条件（五个指标，区间模式）
            stock_mkt_slope_2m_min=_float('stock_mkt_slope_2m_min', default=None),
            stock_mkt_slope_2m_max=_float('stock_mkt_slope_2m_max', default=None),
            stock_mkt_slope_5m_min=_float('stock_mkt_slope_5m_min', default=None),
            stock_mkt_slope_5m_max=_float('stock_mkt_slope_5m_max', default=None),
            stock_mkt_slope_15m_min=_float('stock_mkt_slope_15m_min', default=None),
            stock_mkt_slope_15m_max=_float('stock_mkt_slope_15m_max', default=None),
            stock_mkt_vwap_bias_min=_float('stock_mkt_vwap_bias_min', default=None),
            stock_mkt_vwap_bias_max=_float('stock_mkt_vwap_bias_max', default=None),
            stock_mkt_acceleration_min=_float('stock_mkt_acceleration_min', default=None),
            stock_mkt_acceleration_max=_float('stock_mkt_acceleration_max', default=None),
            # 【新增】股票停攻时长条件
            stock_stop_duration_lt=_int('stock_stop_duration_lt', 'stop_duration_lt'),
            stock_stop_duration_lt_mode=_mode('stock_stop_duration_lt_mode', 'stop_duration_lt_mode'),
            # 【新增】股票 主力净额/峰值净额 比值大于N
            stock_net_ratio_gt=_float('stock_net_ratio_gt', 'net_ratio_gt', default=0.0),
            # 债券
            bond_industry=_str('bond_industry'),
            bond_green_list=_bool('bond_green_list', 'green_list'),
            bond_topn_sectors=_int('bond_topn_sectors', 'bond_topn_industry'),
            bond_topn_sectors_pct=_int('bond_topn_sectors_pct', 'bond_topn_industry_pct'),
            bond_topn_amount=_int('bond_topn_amount', 'topn_amount'),
            bond_topn_window=_int('bond_topn_window'),
            bond_topn_count=_int('bond_topn_count'),
            bond_topn_change_pct=_int('bond_topn_change_pct'),
            bond_min1_amount_topn=_int('bond_min1_amount_topn', 'min1_amount_topn'),
            # 【修改】区间字段使用 default=None，空值不触发过滤
            bond_min1_change_min=_float('bond_min1_change_min', 'min1_change_min', default=None),
            bond_min1_change_max=_float('bond_min1_change_max', default=None),
            bond_change_min=_float('bond_change_min', default=None),
            bond_change_max=_float('bond_change_max', default=None),
            bond_min1_amount_topn_mode=_mode('bond_min1_amount_topn_mode', 'min1_amount_topn_mode'),
            bond_min1_change_min_mode=_mode('bond_min1_change_min_mode', 'min1_change_min_mode'),
            bond_change_min_mode=_mode('bond_change_min_mode'),
            bond_topn_sectors_mode=_mode('bond_topn_sectors_mode', 'bond_topn_industry_mode'),
            bond_topn_sectors_pct_mode=_mode('bond_topn_sectors_pct_mode', 'bond_topn_industry_pct_mode'),
            bond_topn_amount_mode=_mode('bond_topn_amount_mode', 'bond_topn_amount_mode', 'topn_amount_mode'),
            bond_topn_window_mode=_mode('bond_topn_window_mode', 'bond_topn_window_mode'),
            bond_topn_count_mode=_mode('bond_topn_count_mode', 'bond_topn_count_mode'),
            bond_topn_change_pct_mode=_mode('bond_topn_change_pct_mode', 'bond_topn_change_pct_mode'),
            # 【新增】区间模式（支持新旧字段名）
            bond_min1_change_range_mode=_mode('bond_min1_change_range_mode', 'min1_change_range_mode', 'bond_min1_change_range_mode'),
            bond_change_range_mode=_mode('bond_change_range_mode', 'change_range_mode', 'bond_change_range_mode'),
            # 【新增】债券大盘条件
            bond_market_tick_diff_filter=_bool('bond_market_tick_diff_filter'),
            bond_market_tick_diff_threshold=_float('bond_market_tick_diff_threshold', default=0.0),
            # 【新增】债券大盘JSON指标条件（五个指标，区间模式）
            bond_mkt_slope_2m_min=_float('bond_mkt_slope_2m_min', default=None),
            bond_mkt_slope_2m_max=_float('bond_mkt_slope_2m_max', default=None),
            bond_mkt_slope_5m_min=_float('bond_mkt_slope_5m_min', default=None),
            bond_mkt_slope_5m_max=_float('bond_mkt_slope_5m_max', default=None),
            bond_mkt_slope_15m_min=_float('bond_mkt_slope_15m_min', default=None),
            bond_mkt_slope_15m_max=_float('bond_mkt_slope_15m_max', default=None),
            bond_mkt_vwap_bias_min=_float('bond_mkt_vwap_bias_min', default=None),
            bond_mkt_vwap_bias_max=_float('bond_mkt_vwap_bias_max', default=None),
            bond_mkt_acceleration_min=_float('bond_mkt_acceleration_min', default=None),
            bond_mkt_acceleration_max=_float('bond_mkt_acceleration_max', default=None),
            # 【新增】债券个股JSON指标条件（个股级，区间模式）
            bond_slope_2m_min=_float('bond_slope_2m_min', default=None),
            bond_slope_2m_max=_float('bond_slope_2m_max', default=None),
            bond_slope_5m_min=_float('bond_slope_5m_min', default=None),
            bond_slope_5m_max=_float('bond_slope_5m_max', default=None),
            bond_slope_15m_min=_float('bond_slope_15m_min', default=None),
            bond_slope_15m_max=_float('bond_slope_15m_max', default=None),
            bond_change_1m_min=_float('bond_change_1m_min', default=None),
            bond_change_1m_max=_float('bond_change_1m_max', default=None),
            bond_price_accel_min=_float('bond_price_accel_min', default=None),
            bond_price_accel_max=_float('bond_price_accel_max', default=None),
            # 【新增】债券停攻时长条件
            bond_stop_duration_lt=_int('bond_stop_duration_lt', 'stop_duration_lt'),
            bond_stop_duration_lt_mode=_mode('bond_stop_duration_lt_mode', 'stop_duration_lt_mode', 'bond_stop_duration_lt_mode'),
        )

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典"""
        return {
            'stock_industry': self.stock_industry,
            'stock_bond_filter': self.stock_bond_filter,
            'stock_green_list': self.stock_green_list,
            'stock_topn_sectors': self.stock_topn_sectors,
            'stock_topn_sectors_pct': self.stock_topn_sectors_pct,
            'stock_topn_window': self.stock_topn_window,
            'stock_topn_count': self.stock_topn_count,
            'stock_topn_change_pct': self.stock_topn_change_pct,
            'stock_min1_amount_topn': self.stock_min1_amount_topn,
            'stock_min1_change_min': self.stock_min1_change_min,
            'stock_min1_change_max': self.stock_min1_change_max,  # 【新增】
            'stock_change_min': self.stock_change_min,
            'stock_change_max': self.stock_change_max,  # 【新增】
            'stock_topn_sectors_mode': self.stock_topn_sectors_mode,
            'stock_topn_sectors_pct_mode': self.stock_topn_sectors_pct_mode,
            'stock_topn_window_mode': self.stock_topn_window_mode,
            'stock_topn_count_mode': self.stock_topn_count_mode,
            'stock_topn_change_pct_mode': self.stock_topn_change_pct_mode,
            'stock_change_min_mode': self.stock_change_min_mode,
            'stock_change_range_mode': self.stock_change_range_mode,  # 【新增】
            'stock_min1_amount_topn_mode': self.stock_min1_amount_topn_mode,
            'stock_min1_change_min_mode': self.stock_min1_change_min_mode,
            'stock_min1_change_range_mode': self.stock_min1_change_range_mode,  # 【新增】
            # 【新增】股票大盘条件
            'stock_market_tick_diff_filter': self.stock_market_tick_diff_filter,
            'stock_market_tick_diff_threshold': self.stock_market_tick_diff_threshold,
            # 【新增】股票大盘JSON指标条件（五个指标，区间模式）
            'stock_mkt_slope_2m_min': self.stock_mkt_slope_2m_min,
            'stock_mkt_slope_2m_max': self.stock_mkt_slope_2m_max,
            'stock_mkt_slope_5m_min': self.stock_mkt_slope_5m_min,
            'stock_mkt_slope_5m_max': self.stock_mkt_slope_5m_max,
            'stock_mkt_slope_15m_min': self.stock_mkt_slope_15m_min,
            'stock_mkt_slope_15m_max': self.stock_mkt_slope_15m_max,
            'stock_mkt_vwap_bias_min': self.stock_mkt_vwap_bias_min,
            'stock_mkt_vwap_bias_max': self.stock_mkt_vwap_bias_max,
            'stock_mkt_acceleration_min': self.stock_mkt_acceleration_min,
            'stock_mkt_acceleration_max': self.stock_mkt_acceleration_max,
            # 【新增】股票停攻时长条件
            'stock_stop_duration_lt': self.stock_stop_duration_lt,
            'stock_stop_duration_lt_mode': self.stock_stop_duration_lt_mode,
            # 【新增】股票 主力净额/峰值净额 比值大于N
            'stock_net_ratio_gt': self.stock_net_ratio_gt,
            'bond_industry': self.bond_industry,
            'bond_green_list': self.bond_green_list,
            'bond_topn_sectors': self.bond_topn_sectors,
            'bond_topn_sectors_pct': self.bond_topn_sectors_pct,
            'bond_topn_amount': self.bond_topn_amount,
            'bond_topn_window': self.bond_topn_window,
            'bond_topn_count': self.bond_topn_count,
            'bond_topn_change_pct': self.bond_topn_change_pct,
            'bond_min1_amount_topn': self.bond_min1_amount_topn,
            'bond_min1_change_min': self.bond_min1_change_min,
            'bond_min1_change_max': self.bond_min1_change_max,  # 【新增】
            'bond_change_min': self.bond_change_min,
            'bond_change_max': self.bond_change_max,  # 【新增】
            'bond_min1_amount_topn_mode': self.bond_min1_amount_topn_mode,
            'bond_min1_change_min_mode': self.bond_min1_change_min_mode,
            'bond_min1_change_range_mode': self.bond_min1_change_range_mode,  # 【新增】
            'bond_change_min_mode': self.bond_change_min_mode,
            'bond_change_range_mode': self.bond_change_range_mode,  # 【新增】
            'bond_topn_sectors_mode': self.bond_topn_sectors_mode,
            'bond_topn_sectors_pct_mode': self.bond_topn_sectors_pct_mode,
            'bond_topn_amount_mode': self.bond_topn_amount_mode,
            'bond_topn_window_mode': self.bond_topn_window_mode,
            'bond_topn_count_mode': self.bond_topn_count_mode,
            'bond_topn_change_pct_mode': self.bond_topn_change_pct_mode,
            # 【新增】债券大盘条件
            'bond_market_tick_diff_filter': self.bond_market_tick_diff_filter,
            'bond_market_tick_diff_threshold': self.bond_market_tick_diff_threshold,
            # 【新增】债券大盘JSON指标条件（五个指标，区间模式）
            'bond_mkt_slope_2m_min': self.bond_mkt_slope_2m_min,
            'bond_mkt_slope_2m_max': self.bond_mkt_slope_2m_max,
            'bond_mkt_slope_5m_min': self.bond_mkt_slope_5m_min,
            'bond_mkt_slope_5m_max': self.bond_mkt_slope_5m_max,
            'bond_mkt_slope_15m_min': self.bond_mkt_slope_15m_min,
            'bond_mkt_slope_15m_max': self.bond_mkt_slope_15m_max,
            'bond_mkt_vwap_bias_min': self.bond_mkt_vwap_bias_min,
            'bond_mkt_vwap_bias_max': self.bond_mkt_vwap_bias_max,
            'bond_mkt_acceleration_min': self.bond_mkt_acceleration_min,
            'bond_mkt_acceleration_max': self.bond_mkt_acceleration_max,
            # 【新增】债券个股JSON指标条件（个股级，区间模式）
            'bond_slope_2m_min': self.bond_slope_2m_min,
            'bond_slope_2m_max': self.bond_slope_2m_max,
            'bond_slope_5m_min': self.bond_slope_5m_min,
            'bond_slope_5m_max': self.bond_slope_5m_max,
            'bond_slope_15m_min': self.bond_slope_15m_min,
            'bond_slope_15m_max': self.bond_slope_15m_max,
            'bond_change_1m_min': self.bond_change_1m_min,
            'bond_change_1m_max': self.bond_change_1m_max,
            'bond_price_accel_min': self.bond_price_accel_min,
            'bond_price_accel_max': self.bond_price_accel_max,
            # 【新增】债券停攻时长条件
            'bond_stop_duration_lt': self.bond_stop_duration_lt,
            'bond_stop_duration_lt_mode': self.bond_stop_duration_lt_mode,
        }

    def is_stock_filter_active(self) -> bool:
        """股票过滤是否激活"""
        return any([
            self.stock_industry is not None,
            self.stock_bond_filter,
            self.stock_green_list,
            self.stock_topn_sectors > 0,
            self.stock_topn_sectors_pct > 0,
            self.stock_topn_window > 0,
            self.stock_topn_count > 0,
            self.stock_topn_change_pct > 0,
            # 【修改】涨跌幅区间：min 或 max 任一不为 None 即激活
            self.stock_change_min is not None,
            self.stock_change_max is not None,
            self.stock_min1_amount_topn > 0,
            # 【修改】1分钟涨幅区间：min 或 max 任一不为 None 即激活
            self.stock_min1_change_min is not None,
            self.stock_min1_change_max is not None,
            # 【新增】停攻时长
            self.stock_stop_duration_lt > 0,
            # 【新增】主力净额/峰值净额 比值大于N
            self.stock_net_ratio_gt > 0,
            # 【新增】大盘JSON指标条件（五个指标）
            self.stock_mkt_slope_2m_min is not None,
            self.stock_mkt_slope_2m_max is not None,
            self.stock_mkt_slope_5m_min is not None,
            self.stock_mkt_slope_5m_max is not None,
            self.stock_mkt_slope_15m_min is not None,
            self.stock_mkt_slope_15m_max is not None,
            self.stock_mkt_vwap_bias_min is not None,
            self.stock_mkt_vwap_bias_max is not None,
            self.stock_mkt_acceleration_min is not None,
            self.stock_mkt_acceleration_max is not None,
        ])

    def is_bond_filter_active(self) -> bool:
        """债券过滤是否激活"""
        return any([
            self.bond_industry is not None,
            self.bond_green_list,
            self.bond_topn_sectors > 0,
            self.bond_topn_sectors_pct > 0,
            self.bond_topn_amount > 0,
            self.bond_topn_window > 0,
            self.bond_topn_count > 0,
            self.bond_topn_change_pct > 0,
            self.bond_min1_amount_topn > 0,
            # 【修改】1分钟涨幅区间：min 或 max 任一不为 None 即激活
            self.bond_min1_change_min is not None,
            self.bond_min1_change_max is not None,
            # 【修改】涨跌幅区间：min 或 max 任一不为 None 即激活
            self.bond_change_min is not None,
            self.bond_change_max is not None,
            # 【新增】停攻时长
            self.bond_stop_duration_lt > 0,
            # 【新增】大盘JSON指标条件（五个指标）
            self.bond_mkt_slope_2m_min is not None,
            self.bond_mkt_slope_2m_max is not None,
            self.bond_mkt_slope_5m_min is not None,
            self.bond_mkt_slope_5m_max is not None,
            self.bond_mkt_slope_15m_min is not None,
            self.bond_mkt_slope_15m_max is not None,
            self.bond_mkt_vwap_bias_min is not None,
            self.bond_mkt_vwap_bias_max is not None,
            self.bond_mkt_acceleration_min is not None,
            self.bond_mkt_acceleration_max is not None,
            # 【新增】个股JSON指标条件（个股级，五个指标）
            self.bond_slope_2m_min is not None,
            self.bond_slope_2m_max is not None,
            self.bond_slope_5m_min is not None,
            self.bond_slope_5m_max is not None,
            self.bond_slope_15m_min is not None,
            self.bond_slope_15m_max is not None,
            self.bond_change_1m_min is not None,
            self.bond_change_1m_max is not None,
            self.bond_price_accel_min is not None,
            self.bond_price_accel_max is not None,
        ])
