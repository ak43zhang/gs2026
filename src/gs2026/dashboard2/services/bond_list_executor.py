"""
债券名单执行器抽象基类

用于绿名单、蓝名单、黄名单等模式清单的统一抽象
"""

from abc import ABC, abstractmethod
from typing import List, Dict
from datetime import date
import logging

logger = logging.getLogger(__name__)


class BondListExecutor(ABC):
    """
    名单执行器抽象基类
    
    职责：
    1. 生成名单数据
    2. 保存到数据库（支持rebuild/append模式）
    3. 提供统一的名单查询接口
    """
    
    # === 子类必须定义 ===
    color: str                      # 颜色标识：green/blue/yellow
    weight: int                     # 权重：9/2/1
    name: str                       # 显示名称
    table_name: str                 # 存储表名
    _full_mode_behavior: str        # "rebuild" 或 "append"
    
    @abstractmethod
    def generate(self, target_date: date, mode: str = "full") -> Dict:
        """
        生成名单
        
        Args:
            target_date: 目标日期
            mode: "full" 或 "incremental"
            
        Returns:
            {
                'success': bool,
                'count': int,           # 去重后的债券数量
                'codes': List[str],     # 债券代码列表
                'by_model': Dict[str, int],  # 各模式数量统计
                'error': str            # 失败时
            }
        """
        pass
    
    @abstractmethod
    def get_list(self, target_date: date) -> List[str]:
        """获取名单代码列表（去重）"""
        pass
    
    @abstractmethod
    def get_details(self, target_date: date) -> Dict[str, Dict]:
        """获取名单详情"""
        pass
    
    def delete_by_date(self, target_date: date) -> int:
        """
        删除指定日期的数据（多次生成时先删后插）
        
        Args:
            target_date: 目标日期
            
        Returns:
            删除的行数
        """
        from gs2026.utils.config_util import get_engine
        from sqlalchemy import text
        
        engine = get_engine()
        sql = text(f"DELETE FROM {self.table_name} WHERE buy_date = :date")
        
        with engine.begin() as conn:
            result = conn.execute(sql, {'date': target_date})
            rowcount = result.rowcount if result else 0
        
        logger.info(f'[{self.color}] 删除 {target_date} 数据: {rowcount} 行')
        return rowcount
