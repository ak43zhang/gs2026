"""
债券-行业映射缓存
用于债券上攻排行的行业信息快速查询

设计思路:
- 直接从数据库查询债券→行业关系（不过滤价格）
- 以债券代码为 key，直接查询行业
- O(1) 时间复杂度，替代原有的 O(n*m) 反查

数据来源:
- data_bond_ths: 债券基础信息
- data_industry_code_component_ths: 行业成分股
"""

import json
from typing import Optional, Dict, List
from datetime import datetime

import pandas as pd
from sqlalchemy import create_engine, text

from gs2026.utils import redis_util, log_util, config_util

logger = log_util.setup_logger(__file__)

# Redis Key 常量
REDIS_KEY_PREFIX = "bond_industry_mapping"
REDIS_KEY_LATEST_DATE = f"{REDIS_KEY_PREFIX}:latest_date"
REDIS_KEY_META = f"{REDIS_KEY_PREFIX}:meta"


class BondIndustryCache:
    """债券行业映射缓存管理器"""
    
    def __init__(self, redis_client=None):
        if redis_client:
            self.redis = redis_client
        else:
            # 确保Redis已初始化
            if redis_util._redis_client is None:
                redis_util.init_redis()
            self.redis = redis_util._redis_client
    
    def _get_mapping_key(self, date: str) -> str:
        """获取指定日期的映射 Key"""
        return f"{REDIS_KEY_PREFIX}:{date}"
    
    def update_cache(self, force: bool = True) -> Dict:
        """
        更新债券行业映射缓存
        直接从数据库查询债券→行业关系（不过滤价格）
        
        Args:
            force: 是否强制更新（默认True，防止使用旧数据）
        
        Returns:
            更新结果信息
        """
        today = datetime.now().strftime('%Y-%m-%d')
        mapping_key = self._get_mapping_key(today)
        
        # 检查是否已存在（只有force=False时才跳过）
        if not force and self.redis.exists(mapping_key):
            meta = self.get_meta() or {}
            count = self.redis.hlen(mapping_key)
            created_at = meta.get('created_at', 'unknown')
            
            logger.info(f"债券行业缓存已存在: {created_at}, 共 {count} 条（跳过更新）")
            return {
                "success": True,
                "message": f"缓存已存在，共 {count} 条",
                "date": today,
                "exists": True,
                "count": count
            }
        
        # 强制更新模式（默认）：删除旧缓存，重新生成
        if self.redis.exists(mapping_key):
            logger.info("强制更新债券行业缓存（删除旧数据）")
            try:
                self.redis.delete(mapping_key)
            except Exception as e:
                logger.warning(f"删除旧缓存失败: {e}")
        
        try:
            # 直接从数据库查询，不过滤价格（方案二）
            logger.info("开始生成债券行业映射（直接从数据库查询）...")
            
            from sqlalchemy import create_engine, text
            from gs2026.utils import config_util
            
            url = config_util.get_config("common.url")
            engine = create_engine(url, pool_recycle=3600, pool_pre_ping=True)
            
            today = datetime.now().strftime('%Y-%m-%d')
            
            # 直接查询：债券 + 正股 + 行业，不过滤价格
            # 使用 DISTINCT 去重，避免 GROUP BY 的 SQL 模式问题
            sql = text("""
                SELECT DISTINCT
                    b.`债券代码` AS bond_code,
                    b.`债券简称` AS bond_name,
                    b.`正股代码` AS stock_code,
                    i.`code` AS industry_code,
                    i.`name` AS industry_name
                FROM data_bond_ths b
                LEFT JOIN data_industry_code_component_ths i 
                    ON b.`正股代码` = i.`stock_code`
                WHERE b.`债券代码` IS NOT NULL 
                  AND b.`债券代码` != ''
                  AND b.`上市日期` IS NOT NULL
                  AND DATE(b.`上市日期`) <= :today
            """)
            
            # 调试：检查 113618 的具体情况
            debug_sql = text("""
                SELECT 
                    b.`债券代码`, b.`债券简称`, b.`正股代码`, b.`上市日期`,
                    i.`code` as industry_code, i.`name` as industry_name
                FROM data_bond_ths b
                LEFT JOIN data_industry_code_component_ths i 
                    ON b.`正股代码` = i.`stock_code`
                WHERE b.`债券代码` = '113618'
                  AND b.`上市日期` IS NOT NULL
                  AND DATE(b.`上市日期`) <= :today
            """)
            
            with engine.connect() as conn:
                # 先检查表是否存在
                try:
                    show_tables = conn.execute(text("SHOW TABLES LIKE 'data_bond_ths'"))
                    if not show_tables.fetchone():
                        logger.error("表 data_bond_ths 不存在!")
                        return {
                            "success": False,
                            "message": "表 data_bond_ths 不存在",
                            "date": today,
                            "count": 0
                        }
                    logger.info("表 data_bond_ths 存在")
                except Exception as e:
                    logger.warning(f"检查表存在性失败: {e}")
                
                # 先检查表中的总记录数
                try:
                    count_result = conn.execute(text("SELECT COUNT(*) as total FROM data_bond_ths"))
                    total_count = count_result.fetchone()[0]
                    logger.info(f"data_bond_ths 表总记录数: {total_count}")
                    
                    if total_count == 0:
                        logger.error("data_bond_ths 表为空!")
                        return {
                            "success": False,
                            "message": "data_bond_ths 表为空",
                            "date": today,
                            "count": 0
                        }
                    
                    # 检查今天的日期条件
                    today_count_result = conn.execute(
                        text("SELECT COUNT(*) as total FROM data_bond_ths WHERE `上市日期` IS NOT NULL AND DATE(`上市日期`) <= :today"),
                        {'today': today}
                    )
                    today_count = today_count_result.fetchone()[0]
                    logger.info(f"data_bond_ths 表符合日期条件的记录数: {today_count} (today={today})")
                    
                    if today_count == 0:
                        # 检查日期范围
                        date_range_result = conn.execute(text("SELECT MIN(`上市日期`) as min_date, MAX(`上市日期`) as max_date FROM data_bond_ths WHERE `上市日期` IS NOT NULL"))
                        date_range = date_range_result.fetchone()
                        logger.warning(f"日期范围: {date_range[0]} ~ {date_range[1]}, today={today}")
                except Exception as e:
                    logger.warning(f"统计查询失败: {e}")
                
                # 检查行业成分表
                try:
                    industry_count_result = conn.execute(text("SELECT COUNT(*) as total FROM data_industry_code_component_ths"))
                    industry_count = industry_count_result.fetchone()[0]
                    logger.info(f"data_industry_code_component_ths 表总记录数: {industry_count}")
                except Exception as e:
                    logger.warning(f"行业成分表查询失败: {e}")
                
                df = pd.read_sql(sql, conn, params={'today': today})
                logger.info(f"SQL查询返回 {len(df)} 条记录")
                
                # 执行调试查询
                try:
                    debug_df = pd.read_sql(debug_sql, conn, params={'today': today})
                    if not debug_df.empty:
                        logger.info(f"调试 113618 原始数据: {debug_df.to_dict('records')}")
                    else:
                        logger.warning(f"113618 在 data_bond_ths 中不存在或不符合日期条件 (today={today})")
                except Exception as e:
                    logger.warning(f"调试查询失败: {e}")
            
            if df.empty:
                logger.error(f"无符合条件的债券数据 (today={today})")
                return {
                    "success": False,
                    "message": "无符合条件的债券数据",
                    "date": today,
                    "count": 0
                }
            
            # 调试：检查特定债券
            debug_bond = df[df['bond_code'] == '113618']
            if not debug_bond.empty:
                logger.info(f"调试 113618: {debug_bond.to_dict('records')}")
            else:
                logger.warning(f"113618 不在查询结果中")
            
            # 统计有行业和无行业的债券数量
            has_industry = df['industry_name'].notna()
            logger.info(f"从数据库查询到 {len(df)} 条债券记录（有行业: {has_industry.sum()}, 无行业: {(~has_industry).sum()}）")
            
            # 构建债券→行业映射
            bond_industry_map = {}
            for _, row in df.iterrows():
                # 统一债券代码格式（6位字符串）
                bond_code_raw = str(row['bond_code']) if pd.notna(row['bond_code']) else None
                if bond_code_raw and bond_code_raw.strip():
                    bond_code = bond_code_raw.strip().zfill(6)  # 统一为6位
                    bond_name = str(row['bond_name']) if pd.notna(row['bond_name']) else ''
                    industry_name = str(row['industry_name']) if pd.notna(row['industry_name']) else '-'
                    
                    bond_industry_map[bond_code] = {
                        "bond_code": bond_code,
                        "bond_name": bond_name,
                        "industry_name": industry_name if industry_name else '-'
                    }
            
            total_count = len(bond_industry_map)
            logger.info(f"生成债券行业映射: {total_count} 条（不过滤价格）")
            
            if total_count == 0:
                return {
                    "success": False,
                    "message": "无有效债券映射数据",
                    "date": today,
                    "count": 0
                }
            
            # 使用 Pipeline 批量写入
            pipe = self.redis.pipeline()
            
            for bond_code, data in bond_industry_map.items():
                pipe.hset(mapping_key, bond_code, json.dumps(data, ensure_ascii=False))
            
            # 设置 7 天过期
            pipe.expire(mapping_key, 7 * 24 * 3600)
            
            # 更新最新日期标记
            pipe.set(REDIS_KEY_LATEST_DATE, today)
            
            # 更新元数据
            meta = {
                "created_at": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                "total_count": total_count,
                "source": "stock_bond_mapping",
                "version": "1.0"
            }
            pipe.set(REDIS_KEY_META, json.dumps(meta))
            
            # 执行 Pipeline
            pipe.execute()
            
            logger.info(f"债券行业缓存更新成功: {mapping_key}, 共 {total_count} 条")
            
            return {
                "success": True,
                "message": "缓存更新成功",
                "date": today,
                "count": total_count,
                "exists": False
            }
            
        except Exception as e:
            logger.error(f"更新债券行业缓存失败: {e}")
            return {
                "success": False,
                "message": f"更新失败: {str(e)}",
                "date": today,
                "count": 0
            }
    
    def get_industry(self, bond_code: str, date: str = None) -> Optional[str]:
        """
        获取单个债券的行业（O(1)查询）
        
        Args:
            bond_code: 债券代码
            date: 指定日期，默认使用最新日期
        
        Returns:
            行业名称，不存在返回 None
        """
        if date is None:
            date = self.get_latest_date()
        
        if date is None:
            return None
        
        # 统一债券代码格式（6位字符串）
        bond_code = str(bond_code).strip().zfill(6)
        
        mapping_key = self._get_mapping_key(date)
        data = self.redis.hget(mapping_key, bond_code)
        
        if data:
            if isinstance(data, bytes):
                data = data.decode('utf-8')
            mapping = json.loads(data)
            return mapping.get('industry_name', '-')
        return None
    
    def get_industries_batch(self, bond_codes: List[str], date: str = None) -> Dict[str, str]:
        """
        批量获取债券行业（Pipeline优化）
        
        Args:
            bond_codes: 债券代码列表
            date: 指定日期，默认使用最新日期
        
        Returns:
            {bond_code: industry_name} 字典
        """
        if date is None:
            date = self.get_latest_date()
        
        if date is None or not bond_codes:
            return {code: '-' for code in bond_codes}
        
        mapping_key = self._get_mapping_key(date)
        
        # 统一债券代码格式（6位字符串）
        normalized_codes = [str(code).strip().zfill(6) for code in bond_codes]
        
        # 使用Pipeline批量查询
        pipe = self.redis.pipeline()
        for code in normalized_codes:
            pipe.hget(mapping_key, code)
        
        results = pipe.execute()
        
        # 构建结果字典（使用原始代码作为key，保持与输入一致）
        industry_map = {}
        for orig_code, data in zip(bond_codes, results):
            if data:
                if isinstance(data, bytes):
                    data = data.decode('utf-8')
                mapping = json.loads(data)
                industry_map[orig_code] = mapping.get('industry_name', '-')
            else:
                industry_map[orig_code] = '-'
        
        return industry_map
    
    def get_latest_date(self) -> Optional[str]:
        """获取最新映射日期"""
        date = self.redis.get(REDIS_KEY_LATEST_DATE)
        return date.decode('utf-8') if date else None
    
    def get_meta(self) -> Optional[Dict]:
        """获取缓存元数据"""
        meta = self.redis.get(REDIS_KEY_META)
        if meta:
            if isinstance(meta, bytes):
                meta = meta.decode('utf-8')
            return json.loads(meta)
        return None
    
    def is_cache_valid(self) -> bool:
        """
        检查缓存是否有效（是否为今天）
        
        Returns:
            True: 缓存有效
            False: 缓存不存在或过期
        """
        latest_date = self.get_latest_date()
        if latest_date is None:
            return False
        
        today = datetime.now().strftime('%Y-%m-%d')
        return latest_date == today
    
    def ensure_cache(self, **kwargs) -> bool:
        """
        确保缓存存在（不存在则自动创建）
        
        Returns:
            True: 缓存可用
            False: 创建失败
        """
        if self.is_cache_valid():
            return True
        
        result = self.update_cache(**kwargs)
        return result["success"]


# 全局缓存实例
cache = None

def get_cache() -> BondIndustryCache:
    """获取全局缓存实例（单例模式）"""
    global cache
    if cache is None:
        cache = BondIndustryCache()
    return cache


def warmup_bond_industry() -> dict:
    """
    预热债券行业缓存（供 CacheManager 调用）
    
    Returns:
        {'success': bool, 'count': int, 'message': str}
    """
    try:
        cache = get_cache()
        if cache is None:
            return {
                'success': False,
                'message': '获取缓存实例失败',
                'count': 0
            }
        
        result = cache.update_cache()
        if result is None:
            return {
                'success': False,
                'message': 'update_cache() 返回 None',
                'count': 0
            }
        
        return {
            'success': result.get('success', False),
            'message': result.get('message', '未知状态'),
            'count': result.get('count', 0),
            'exists': result.get('exists', False)
        }
    except Exception as e:
        import traceback
        error_detail = traceback.format_exc()
        logger.error(f"债券行业缓存预热失败: {e}\n{error_detail}")
        return {
            'success': False,
            'message': f'预热失败: {str(e)}',
            'count': 0
        }


def init_cache():
    """注册到缓存管理器"""
    from .manager import cache_manager, CacheConfig, WarmupMode, CachePriority
    
    cache_manager.register(CacheConfig(
        name="bond_industry",
        warmup_func=warmup_bond_industry,
        mode=WarmupMode.ASYNC,
        priority=CachePriority.NORMAL,
        timeout=60,
        retry=2
    ))
