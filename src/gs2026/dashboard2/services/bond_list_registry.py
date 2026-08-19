"""
债券名单执行器注册中心

管理所有名单执行器，提供统一的查询接口
"""

from typing import Dict, List, Optional, Type
from datetime import date
import logging

logger = logging.getLogger(__name__)


class BondListRegistry:
    """名单执行器注册中心"""
    
    _executors: Dict[str, 'BondListExecutor'] = {}
    
    @classmethod
    def register(cls, executor_class: Type['BondListExecutor']):
        """注册执行器"""
        instance = executor_class()
        cls._executors[instance.color] = instance
        logger.info(f'[Registry] 注册: {instance.color} (权重={instance.weight})')
        return instance
    
    @classmethod
    def get(cls, color: str) -> Optional['BondListExecutor']:
        """获取执行器"""
        return cls._executors.get(color)
    
    @classmethod
    def get_all(cls) -> Dict[str, 'BondListExecutor']:
        """获取所有执行器（按权重降序）"""
        return dict(sorted(
            cls._executors.items(),
            key=lambda x: x[1].weight,
            reverse=True
        ))
    
    @classmethod
    def batch_get_colors(cls, codes: List[str], target_date: date) -> Dict[str, str]:
        """
        批量获取代码的最高权重颜色
        
        逐个查询各名单，返回每个code的最高权重颜色
        
        Args:
            codes: 债券代码列表
            target_date: 目标日期
            
        Returns:
            {code: color} 映射，color为'green'/'blue'/'none'
        """
        if not codes:
            return {}
        
        # 初始化默认值
        code_color = {code: 'none' for code in codes}
        code_weight = {code: 0 for code in codes}
        
        # 按权重从高到低检查
        for color, executor in cls.get_all().items():
            try:
                list_codes = set(executor.get_list(target_date))
                for code in codes:
                    if code in list_codes and executor.weight > code_weight[code]:
                        code_color[code] = color
                        code_weight[code] = executor.weight
            except Exception as e:
                logger.warning(f'[Registry] 查询{color}名单失败: {e}')
        
        return code_color


# 初始化函数
def init_registry():
    """初始化注册中心，注册所有执行器"""
    # 延迟导入，避免循环依赖
    from .green_executor import GreenBondExecutor
    from .blue_executor import BlueBondExecutor
    
    registry = BondListRegistry()
    registry.register(GreenBondExecutor)
    registry.register(BlueBondExecutor)
    
    return registry
