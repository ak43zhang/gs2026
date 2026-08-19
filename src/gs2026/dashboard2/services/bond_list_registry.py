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
    
    @classmethod
    def get_badges_meta(cls) -> List[Dict]:
        """
        获取所有名单的前端展示元数据（通用扩展关键）
        
        前端据此动态渲染badge，新增名单零改动
        
        Returns:
            [{color, weight, name, badge_text, badge_bg}, ...] 按权重降序
        """
        return [
            executor.get_badge_meta()
            for executor in cls.get_all().values()
        ]
    
    @classmethod
    def batch_mark_items(cls, items: List[Dict], target_date: date, code_key: str = 'code',
                         skip_colors: set = None) -> List[Dict]:
        """
        通用批量标记：为每个item添加名单命中信息（通用扩展关键）
        
        为每个item添加：
        - list_colors: 命中的所有颜色列表 ['green', 'blue']
        - list_color: 最高权重颜色（用于整行样式）
        - list_weight: 最高权重值
        - is_<color>: 各颜色的布尔标记（向后兼容，如is_green/is_blue）
        
        新增名单时，自动生成对应的 is_<color> 字段和 list_colors，前端零改动
        
        Args:
            items: 数据项列表（会被原地修改）
            target_date: 目标日期
            code_key: 代码字段名，默认'code'
            skip_colors: 跳过设置 is_<color> 的颜色集合（如绿名单有专用Redis逻辑），
                         但仍参与 list_colors/list_color 计算
            
        Returns:
            标记后的items
        """
        if not items:
            return items
        
        skip_colors = skip_colors or set()
        
        codes = [item.get(code_key, '') for item in items if item.get(code_key)]
        if not codes:
            # 无有效代码，全部置默认
            for item in items:
                item['list_colors'] = []
                item['list_color'] = 'none'
                item['list_weight'] = 0
            return items
        
        # 查询各名单集合（按权重降序）
        all_executors = cls.get_all()
        color_sets = {}  # {color: set(codes)}
        for color, executor in all_executors.items():
            try:
                color_sets[color] = set(executor.get_list(target_date))
            except Exception as e:
                logger.warning(f'[Registry] 查询{color}名单失败: {e}')
                color_sets[color] = set()
        
        # 标记每个item
        for item in items:
            code = item.get(code_key, '')
            hit_colors = []
            top_color = 'none'
            top_weight = 0
            
            for color, executor in all_executors.items():
                # 命中判断：绿名单等有专用逻辑的，复用item已有的is_<color>
                if color in skip_colors and f'is_{color}' in item:
                    is_hit = item.get(f'is_{color}') is True
                else:
                    is_hit = code in color_sets.get(color, set())
                    # 向后兼容：设置 is_<color> 字段
                    item[f'is_{color}'] = is_hit
                
                if is_hit:
                    hit_colors.append(color)
                    if executor.weight > top_weight:
                        top_color = color
                        top_weight = executor.weight
            
            item['list_colors'] = hit_colors
            item['list_color'] = top_color
            item['list_weight'] = top_weight
        
        return items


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
