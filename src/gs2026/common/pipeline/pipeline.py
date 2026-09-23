"""
统一过滤管道
"""
from typing import List, Dict, Any, Optional
import time
from .config import FilterConfig
from .filters import (
    Filter,
    PredicateFilter,
    RankingFilter,
    IndustryFilter,
    BondExistsFilter,
    GreenListFilter,
    TopNSectorsFilter,
    TopNSectorsPctFilter,
    TopNWindowFilter,
    TopNCountFilter,
    TopNChangePctFilter,
    TopNAmountFilter,
    TopNMin1AmountFilter,
    Min1ChangeGtFilter,
    ChangeGtFilter,
    ChangeRangeFilter,          # 【新增】涨跌幅区间
    Min1ChangeRangeFilter,      # 【新增】1分钟涨幅区间
    StopDurationLtFilter,       # 【新增】停攻时长小于
    NetRatioGtFilter,           # 【新增】主力净额/峰值净额 比值大于
)


class PerformanceMonitor:
    """性能监控"""
    
    @staticmethod
    def measure(name: str, func, *args, **kwargs):
        """测量函数执行时间"""
        start = time.perf_counter()
        result = func(*args, **kwargs)
        elapsed = (time.perf_counter() - start) * 1000
        
        if elapsed > 100:  # 超过100ms告警
            print(f"⚠️ {name} 耗时 {elapsed:.1f}ms")
        
        return result, elapsed


class UnifiedPipeline:
    """
    统一过滤管道
    
    支持股票和债券的过滤，采用两阶段执行模型：
    1. 谓词型过滤器串行执行 → 候选池S
    2. 排名型过滤器基于S计算，取交集
    """
    
    def __init__(self, config: FilterConfig, date: str = None):
        self.config = config
        self.date = date
        self.stock_pipeline = self._build_stock_pipeline()
        self.bond_pipeline = self._build_bond_pipeline()
        self._performance_stats = []
    
    def _get_market_tick_diff(self, asset_type: str) -> Optional[float]:
        """
        获取大盘Tick差
        
        Args:
            asset_type: 'stock' 或 'bond'
        
        Returns:
            tick_diff 值，如果查询失败返回 None
        """
        try:
            from ...common.utils import get_shared_engine
            from sqlalchemy import text
            
            engine = get_shared_engine()
            if engine is None:
                return None
            
            # 确定表名（移除横线，统一为YYYYMMDD格式）
            date_clean = self.date.replace('-', '')
            if asset_type == 'stock':
                table_name = f"monitor_gp_apqd_{date_clean}"
            else:
                table_name = f"monitor_zq_apqd_{date_clean}"
            
            # 查询最新的 tick_diff
            sql = text(f"""
                SELECT tick_diff FROM {table_name}
                ORDER BY time DESC
                LIMIT 1
            """)
            
            with engine.connect() as conn:
                result = conn.execute(sql).fetchone()
                if result:
                    return float(result[0])
        except Exception as e:
            # 查询失败，记录日志但不阻断流程
            import logging
            logging.getLogger(__name__).warning(f"查询大盘tick_diff失败: {e}")
        
        return None
    
    def _build_stock_pipeline(self) -> List[Filter]:
        """构建股票过滤管道"""
        filters = []
        
        # 谓词型过滤器
        if self.config.stock_industry:
            filters.append(IndustryFilter(self.config.stock_industry))
        
        if self.config.stock_bond_filter:
            filters.append(BondExistsFilter(True))
        
        if self.config.stock_green_list:
            filters.append(GreenListFilter(True))
        
        # 排名型过滤器（TopNSectors 仅支持 ranking 语义）
        if self.config.stock_topn_sectors > 0:
            filters.append(TopNSectorsFilter(self.config.stock_topn_sectors))
        
        if self.config.stock_topn_sectors_pct > 0:
            filters.append(TopNSectorsPctFilter(self.config.stock_topn_sectors_pct))
        
        if self.config.stock_topn_window > 0:
            filters.append(TopNWindowFilter(
                self.config.stock_topn_window,
                self.config.stock_topn_window_mode))
        
        if self.config.stock_topn_count > 0:
            filters.append(TopNCountFilter(
                self.config.stock_topn_count,
                self.config.stock_topn_count_mode))
        
        # 【新增】仅前N涨跌幅（排名型，按 change_pct 降序取前N，支持 ranking/predicate 双模式）
        if self.config.stock_topn_change_pct > 0:
            filters.append(TopNChangePctFilter(
                self.config.stock_topn_change_pct,
                self.config.stock_topn_change_pct_mode))
        
        # 【新增】仅前N金额（排名型，支持 ranking/predicate 双模式）
        if self.config.stock_topn_amount > 0:
            filters.append(TopNAmountFilter(
                self.config.stock_topn_amount,
                self.config.stock_topn_amount_mode))
        
        # 【修改】涨跌幅区间（支持 ranking/predicate 双模式）
        # 优先使用区间，兼容旧版单值
        if self.config.stock_change_min is not None or self.config.stock_change_max is not None:
            filters.append(ChangeRangeFilter(
                self.config.stock_change_min,
                self.config.stock_change_max,
                self.config.stock_change_range_mode,
                'change_pct'))
        elif self.config.stock_change_min is not None and self.config.stock_change_min > 0:
            # 兼容旧版
            filters.append(ChangeGtFilter(
                self.config.stock_change_min,
                self.config.stock_change_min_mode))
        
        # 【修改】1分钟涨幅区间（支持 ranking/predicate 双模式）
        if self.config.stock_min1_change_min is not None or self.config.stock_min1_change_max is not None:
            filters.append(Min1ChangeRangeFilter(
                self.config.stock_min1_change_min,
                self.config.stock_min1_change_max,
                self.config.stock_min1_change_range_mode))
        elif self.config.stock_min1_change_min is not None and self.config.stock_min1_change_min > 0:
            # 兼容旧版
            filters.append(Min1ChangeGtFilter(
                self.config.stock_min1_change_min,
                self.config.stock_min1_change_min_mode))
        
        # 仅1分钟金额前N（复用债券 TopNMin1AmountFilter，读 min1_amount）
        if self.config.stock_min1_amount_topn > 0:
            filters.append(TopNMin1AmountFilter(
                self.config.stock_min1_amount_topn,
                self.config.stock_min1_amount_topn_mode))
        
        # 【新增】停攻时长小于N秒
        if self.config.stock_stop_duration_lt > 0:
            filters.append(StopDurationLtFilter(
                self.config.stock_stop_duration_lt,
                self.config.stock_stop_duration_lt_mode))
        
        # 【新增】主力净额/峰值净额 比值大于N
        if self.config.stock_net_ratio_gt > 0:
            filters.append(NetRatioGtFilter(
                self.config.stock_net_ratio_gt))
        
        return filters
    
    def _build_bond_pipeline(self) -> List[Filter]:
        """构建债券过滤管道"""
        filters = []
        
        # 谓词型过滤器
        if self.config.bond_industry:
            filters.append(IndustryFilter(self.config.bond_industry))
        
        if self.config.bond_green_list:
            filters.append(GreenListFilter(True))
        
        # 【修改】1分钟涨幅区间（支持 ranking/predicate 双模式）
        if self.config.bond_min1_change_min is not None or self.config.bond_min1_change_max is not None:
            filters.append(Min1ChangeRangeFilter(
                self.config.bond_min1_change_min,
                self.config.bond_min1_change_max,
                self.config.bond_min1_change_range_mode))
        elif self.config.bond_min1_change_min is not None and self.config.bond_min1_change_min > 0:
            # 兼容旧版
            filters.append(Min1ChangeGtFilter(
                self.config.bond_min1_change_min,
                self.config.bond_min1_change_min_mode))
        
        # 【修改】涨跌幅区间（支持 ranking/predicate 双模式）
        if self.config.bond_change_min is not None or self.config.bond_change_max is not None:
            filters.append(ChangeRangeFilter(
                self.config.bond_change_min,
                self.config.bond_change_max,
                self.config.bond_change_range_mode,
                'change_pct'))
        elif self.config.bond_change_min is not None and self.config.bond_change_min > 0:
            # 兼容旧版
            filters.append(ChangeGtFilter(
                self.config.bond_change_min,
                self.config.bond_change_min_mode))
        
        # 【新增】债券个股JSON指标区间（5个指标，predicate模式，字段已扁平化到行）
        # 加权斜率(2m/5m/15m)、1分钟变化率、价格加速度 - 个股级，字段缺失(None)的债券不通过
        for field, cfg_min, cfg_max in [
            ('weighted_slope_2m',  'bond_slope_2m_min',  'bond_slope_2m_max'),
            ('weighted_slope_5m',  'bond_slope_5m_min',  'bond_slope_5m_max'),
            ('weighted_slope_15m', 'bond_slope_15m_min', 'bond_slope_15m_max'),
            ('change_1m_pct',      'bond_change_1m_min', 'bond_change_1m_max'),
            ('price_acceleration', 'bond_price_accel_min','bond_price_accel_max'),
        ]:
            mn = getattr(self.config, cfg_min)
            mx = getattr(self.config, cfg_max)
            if mn is not None or mx is not None:
                filters.append(ChangeRangeFilter(mn, mx, 'predicate', field, skip_none=True))
        
        # 【新增】行业次数前N（ranking语义：取前N行业的所有债券）
        if self.config.bond_topn_sectors > 0:
            filters.append(TopNSectorsFilter(self.config.bond_topn_sectors))
        
        # 排名型过滤器
        if self.config.bond_topn_sectors_pct > 0:
            filters.append(TopNSectorsPctFilter(self.config.bond_topn_sectors_pct))
        
        if self.config.bond_topn_amount > 0:
            filters.append(TopNAmountFilter(
                self.config.bond_topn_amount,
                self.config.bond_topn_amount_mode))
        
        # 1分钟金额前N（排名型，支持 ranking/predicate 双模式）
        if self.config.bond_min1_amount_topn > 0:
            filters.append(TopNMin1AmountFilter(
                self.config.bond_min1_amount_topn,
                self.config.bond_min1_amount_topn_mode))
        
        if self.config.bond_topn_window > 0:
            filters.append(TopNWindowFilter(
                self.config.bond_topn_window,
                self.config.bond_topn_window_mode))
        
        if self.config.bond_topn_count > 0:
            filters.append(TopNCountFilter(
                self.config.bond_topn_count,
                self.config.bond_topn_count_mode))
        
        # 【新增】仅前N涨跌幅（排名型，按 change_pct 降序取前N，支持 ranking/predicate 双模式）
        if self.config.bond_topn_change_pct > 0:
            filters.append(TopNChangePctFilter(
                self.config.bond_topn_change_pct,
                self.config.bond_topn_change_pct_mode))
        
        # 【新增】停攻时长小于N秒
        if self.config.bond_stop_duration_lt > 0:
            filters.append(StopDurationLtFilter(
                self.config.bond_stop_duration_lt,
                self.config.bond_stop_duration_lt_mode))
        
        return filters
    
    def _execute_pipeline(self, data: List[Dict[str, Any]], 
                          filters: List[Filter]) -> List[Dict[str, Any]]:
        """
        执行过滤管道
        
        两阶段模型：
        1. 谓词型各自从全部原始数据独立计算 → 取交集 = 候选池S
        2. 排名型基于S计算 → 取交集
        
        与前端 monitor.html 的 runPipeline 语义完全一致：
        - predicate: 从全部原始数据(data)独立计算，互不影响，结果取交集
        - ranking: 基于候选池S计算，结果取交集
        - predicate 模式的"前N"过滤器(RankingFilter.mode='predicate')
          归入 Phase 1，从全部原始数据取前N
        """
        if not data:
            return []
        
        # 分类过滤器
        predicate_filters = []   # 纯谓词 + predicate模式的排名过滤器
        ranking_filters = []     # ranking模式的排名过滤器
        
        for f in filters:
            if not f.is_active():
                continue
            if f.kind == 'predicate':
                predicate_filters.append(f)
            elif f.kind == 'ranking':
                # RankingFilter 若 mode='predicate'，归入谓词组（从全部数据取前N）
                if getattr(f, 'mode', 'ranking') == 'predicate':
                    f.set_full_data(data)   # 注入全部原始数据
                    predicate_filters.append(f)
                else:
                    ranking_filters.append(f)
        
        # Phase 1: 谓词型各自从全部原始数据独立计算 → 取交集
        predicate_codes = None
        for f in predicate_filters:
            subset = f.apply(data)   # 关键：从全部原始数据 data 计算
            codes = {item['code'] for item in subset}
            predicate_codes = codes if predicate_codes is None else (predicate_codes & codes)
        
        # 候选池 S = 谓词交集
        if predicate_codes is None:
            S = data
        else:
            S = [item for item in data if item['code'] in predicate_codes]
        
        # Phase 2: 排名型基于 S 计算 → 取交集
        if not ranking_filters:
            return S
        
        ranking_codes = None
        for f in ranking_filters:
            subset = f.apply(S)
            codes = {item['code'] for item in subset}
            ranking_codes = codes if ranking_codes is None else (ranking_codes & codes)
        
        # 返回 S 中匹配的项（保持顺序）
        return [item for item in S if item['code'] in ranking_codes]
    
    def filter_stocks(self, stocks: List[Dict[str, Any]], 
                      monitor_performance: bool = True) -> List[Dict[str, Any]]:
        """
        过滤股票
        
        【注意】大盘Tick差过滤已移到backtrace.py作为时间点预筛选，
        此函数只负责个股过滤逻辑
        """
        if not self.config.is_stock_filter_active():
            return stocks
        
        if monitor_performance:
            result, elapsed = PerformanceMonitor.measure(
                'stock_filter',
                self._execute_pipeline,
                stocks,
                self.stock_pipeline
            )
            self._performance_stats.append({
                'type': 'stock',
                'input_count': len(stocks),
                'output_count': len(result),
                'elapsed_ms': elapsed
            })
            return result
        else:
            return self._execute_pipeline(stocks, self.stock_pipeline)
    
    def filter_bonds(self, bonds: List[Dict[str, Any]],
                     monitor_performance: bool = True) -> List[Dict[str, Any]]:
        """
        过滤债券
        
        【注意】大盘Tick差过滤已移到backtrace.py作为时间点预筛选，
        此函数只负责个债过滤逻辑
        """
        if not self.config.is_bond_filter_active():
            return bonds
        
        if monitor_performance:
            result, elapsed = PerformanceMonitor.measure(
                'bond_filter',
                self._execute_pipeline,
                bonds,
                self.bond_pipeline
            )
            self._performance_stats.append({
                'type': 'bond',
                'input_count': len(bonds),
                'output_count': len(result),
                'elapsed_ms': elapsed
            })
            return result
        else:
            return self._execute_pipeline(bonds, self.bond_pipeline)
    
    def get_performance_stats(self) -> List[Dict[str, Any]]:
        """获取性能统计"""
        return self._performance_stats
    
    def clear_performance_stats(self):
        """清除性能统计"""
        self._performance_stats = []


class IntersectionCalculator:
    """
    股债交集计算器
    
    计算股票和债券的交集（股票.bond_code == 债券.code）
    """
    
    @staticmethod
    def calculate(stocks: List[Dict[str, Any]], 
                  bonds: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        计算股债交集
        
        Args:
            stocks: 过滤后的股票列表
            bonds: 过滤后的债券列表
        
        Returns:
            股债交集列表（包含股票和债券的完整信息）
        """
        if not stocks or not bonds:
            return []
        
        # 构建债券code映射（统一转str，避免类型不一致导致关联失败）
        bond_map = {str(b['code']): b for b in bonds}
        
        # 计算交集
        intersections = []
        for stock in stocks:
            bond_code = stock.get('bond_code')
            if not bond_code or bond_code == '-':
                continue
            bond_code = str(bond_code)
            if bond_code in bond_map:
                bond = bond_map[bond_code]
                intersections.append({
                    'stock_code': stock['code'],
                    'stock_name': stock.get('name', ''),
                    'stock_change_pct': stock.get('change_pct', 0),
                    'stock_price': stock.get('price', 0),
                    'stock_count': stock.get('count', 0),
                    'stock_window_count': stock.get('window_count', 0),
                    'stock_industry': stock.get('industry_name', ''),
                    'stock_main_net': stock.get('main_net_amount', 0),
                    'bond_code': bond['code'],
                    'bond_name': bond.get('name', ''),
                    'bond_change_pct': bond.get('change_pct', 0),
                    'bond_price': bond.get('price', 0),
                    'bond_count': bond.get('count', 0),
                    'bond_window_count': bond.get('window_count', 0),
                    'bond_amount': bond.get('amount', 0),
                    'bond_industry': bond.get('industry_name', ''),
                    'bond_main_net': bond.get('main_net_amount', 0),
                })
        
        return intersections
