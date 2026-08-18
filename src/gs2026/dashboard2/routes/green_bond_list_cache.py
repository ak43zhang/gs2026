"""
债券绿名单 Redis 缓存管理
支持日期选择器切换日期
"""
from datetime import datetime
from typing import Set, Optional, Tuple
import pandas as pd
from gs2026.utils import redis_util, log_util

logger = log_util.setup_logger(__file__)

REDIS_KEY = "dict:green_bond_list"
REDIS_KEY_DATE = "dict:green_bond_list_date"  # 存储当前缓存对应的日期

# ===== 历史日期绿名单进程内缓存（方案A）=====
# 历史日期的绿名单一旦生成便不再变化（buy_date 已确定），可安全缓存，
# 避免时间轴拖动/tick 刷新时对同一历史日期反复查询 MySQL。
_history_green_cache: dict = {}   # {actual_date(YYYYMMDD): (frozenset[code], ts)}
_HISTORY_CACHE_TTL = 3600         # 缓存有效期(秒)，历史数据不变，1小时足够
_HISTORY_CACHE_MAX = 60           # 最多缓存的历史日期数（LRU 淘汰最老）


def clear_green_bond_list_cache() -> bool:
    """
    清理债券绿名单缓存
    删除 Redis 中的 dict:green_bond_list 键和Set
    """
    try:
        client = redis_util._get_redis_client()
        # 删除绿名单数据（DataFrame格式）
        client.delete(REDIS_KEY)
        # 删除Set格式
        client.delete(f"{REDIS_KEY}:set")
        # 删除日期标记
        client.delete(REDIS_KEY_DATE)
        logger.info("债券绿名单缓存已清理")
        return True
    except Exception as e:
        logger.error(f"清理债券绿名单缓存失败: {e}")
        return False


def update_green_bond_list_cache(date_str: str = None) -> dict:
    """
    更新债券绿名单缓存（优化版：使用Redis Set存储）
    
    Args:
        date_str: 日期字符串 YYYYMMDD，默认使用今天
    
    Returns:
        更新结果字典
    """
    # 确定日期
    if date_str is None:
        target_date = datetime.now()
        date_str = target_date.strftime("%Y%m%d")
    else:
        # 解析 YYYYMMDD 格式
        target_date = datetime.strptime(date_str, "%Y%m%d")
    
    date_sql = target_date.strftime("%Y-%m-%d")

    try:
        # 先清理旧缓存
        clear_green_bond_list_cache()

        # 查询指定日期的绿名单（使用DISTINCT去重）
        from gs2026.utils.mysql_util import get_mysql_tool
        mysql_tool = get_mysql_tool()

        sql = f"SELECT DISTINCT code FROM green_bond_list WHERE buy_date='{date_sql}'"
        df = pd.read_sql(sql, con=mysql_tool.engine)
        
        # 使用Redis Set存储（O(1)查询）
        client = redis_util._get_redis_client()
        set_key = f"{REDIS_KEY}:set"
        
        if not df.empty:
            # 批量添加到Set
            codes = df['code'].astype(str).str.zfill(6).tolist()
            client.sadd(set_key, *codes)
            client.expire(set_key, 24 * 3600)  # 1天过期（绿名单仅当天有效）
        
        # 同时保存DataFrame格式（兼容旧代码）
        redis_util.save_dataframe_to_redis_dict(df, REDIS_KEY)
        
        # 保存当前缓存对应的日期
        client.set(REDIS_KEY_DATE, date_str)

        # 绿名单已重新生成 → 清理历史进程内缓存，避免与库不一致
        clear_history_green_cache()

        count = len(df)
        
        logger.info(f"债券绿名单缓存更新成功: {count} 只, 日期: {date_str}")
        return {
            "success": True,
            "date": date_str,
            "count": count
        }
    except Exception as e:
        logger.error(f"债券绿名单缓存更新失败: {e}")
        return {"success": False, "error": str(e), "date": date_str}


def get_green_bond_list_cache_date() -> Optional[str]:
    """
    获取当前债券绿名单缓存对应的日期
    
    Returns:
        日期字符串 YYYYMMDD 或 None
    """
    try:
        client = redis_util._get_redis_client()
        date = client.get(REDIS_KEY_DATE)
        return date.decode('utf-8') if isinstance(date, bytes) else date
    except Exception as e:
        logger.error(f"获取债券绿名单缓存日期失败: {e}")
        return None


def get_green_bond_list() -> Set[str]:
    """
    获取债券绿名单代码集合（优化版：使用Redis Set）
    
    Returns:
        债券代码集合（6位字符串，补前导零）
    """
    try:
        client = redis_util._get_redis_client()
        set_key = f"{REDIS_KEY}:set"
        
        # 优先使用Set（O(1)查询）
        codes = client.smembers(set_key)
        if codes:
            return {code.decode('utf-8') if isinstance(code, bytes) else code 
                    for code in codes}
        
        # 回退到DataFrame格式（兼容旧代码）
        df = redis_util.get_dict("green_bond_list")
        if df is not None and "code" in df.columns:
            codes = df["code"].astype(str).str.zfill(6).tolist()
            return set(codes)
        return set()
    except Exception as e:
        logger.error(f"获取债券绿名单失败: {e}")
        return set()


def clear_history_green_cache() -> None:
    """清理历史日期绿名单进程内缓存（方案A）。

    绿名单被重新生成（rebuild）后调用，确保下次读取历史日期时
    重新从 MySQL 取最新数据，避免进程内缓存与库不一致。
    """
    _history_green_cache.clear()
    logger.info("历史日期绿名单进程内缓存已清理")


def _query_mysql_green_set(actual_date: str) -> Tuple[frozenset, str]:
    """从 MySQL 按 buy_date 查询绿名单（参数化查询，方案B）。

    Args:
        actual_date: YYYYMMDD

    Returns:
        (frozenset[code], status)
        status: 'ok'(有数据) | 'empty'(该日无绿名单) | 'error'(查询失败)
    """
    try:
        from gs2026.utils.mysql_util import get_mysql_tool
        from sqlalchemy import text
        mysql_tool = get_mysql_tool()
        date_sql = f"{actual_date[:4]}-{actual_date[4:6]}-{actual_date[6:8]}"
        df = pd.read_sql(
            text("SELECT DISTINCT code FROM green_bond_list WHERE buy_date=:d"),
            con=mysql_tool.engine,
            params={"d": date_sql},
        )
        if df.empty:
            return frozenset(), 'empty'
        return frozenset(df["code"].astype(str).str.zfill(6).tolist()), 'ok'
    except Exception as e:
        # 查询失败与"该日无数据"区分开：出错不应被当作"无绿名单"
        logger.error(f"查询绿名单MySQL失败(date={actual_date}): {e}")
        return frozenset(), 'error'


def get_green_set_for_date_v2(date_str: str) -> Tuple[Set[str], str]:
    """获取【指定日期】的绿名单 code 集合 + 查询状态。

    「按日期取绿名单」的唯一真相源。相比 v1，增加：
    - 方案A：历史日期进程内 LRU 缓存（历史数据不变，避免反复查 MySQL）
    - 方案B：MySQL 参数化查询
    - 问题4：区分「无绿名单(empty)」与「查询出错(error)」

    数据源判断：
    - 当天 & Redis 缓存命中  → Redis（O(1)），status='ok'
    - 当天 & Redis 未命中    → MySQL 兜底查询（当天数据仍在变，不进历史缓存）
    - 历史日期               → 优先历史缓存(status='cache')，否则查 MySQL 并回填

    Args:
        date_str: 日期字符串 YYYYMMDD（兼容 YYYY-MM-DD）

    Returns:
        (green_set, status)
        status: 'ok' | 'empty' | 'error' | 'cache'
    """
    try:
        actual_date = (date_str or "").replace("-", "")
        if not actual_date:
            return set(), 'empty'

        today = datetime.now().strftime("%Y%m%d")
        cache_date = get_green_bond_list_cache_date()

        # 当天：优先 Redis 缓存
        if actual_date == today:
            if cache_date == actual_date:
                return get_green_bond_list(), 'ok'
            # Redis 失效兜底查 MySQL（当天数据仍在变化，不写历史缓存）
            result, status = _query_mysql_green_set(actual_date)
            return set(result), status

        # 历史日期：优先进程内 LRU 缓存（方案A）
        now = datetime.now().timestamp()
        cached = _history_green_cache.get(actual_date)
        if cached is not None:
            cached_set, ts = cached
            if now - ts < _HISTORY_CACHE_TTL:
                return set(cached_set), 'cache'

        # 缓存未命中/过期 → 查 MySQL
        result, status = _query_mysql_green_set(actual_date)
        # 【关键】只有查询成功(ok/empty)才写缓存；出错(error)不缓存，下次可重试
        if status in ('ok', 'empty'):
            if len(_history_green_cache) >= _HISTORY_CACHE_MAX:
                oldest = min(_history_green_cache.items(), key=lambda kv: kv[1][1])[0]
                del _history_green_cache[oldest]
            _history_green_cache[actual_date] = (result, now)
        return set(result), status
    except Exception as e:
        logger.error(f"获取指定日期绿名单失败(date={date_str}): {e}")
        return set(), 'error'


def get_green_set_for_date(date_str: str) -> Set[str]:
    """获取【指定日期】的绿名单 code 集合（向后兼容接口，只返回 set）。

    内部委托 get_green_set_for_date_v2，保持旧调用方无需改动。
    需要区分「无数据/出错」状态的调用方请直接使用 v2 接口。

    Args:
        date_str: 日期字符串，YYYYMMDD（也兼容带连字符的 YYYY-MM-DD）

    Returns:
        绿名单 code 集合（6位字符串，补前导零）；异常或无数据时返回空集合。
    """
    green_set, _ = get_green_set_for_date_v2(date_str)
    return green_set


def is_in_green_bond_list(code: str) -> bool:
    """
    检查债券是否在绿名单中
    
    Args:
        code: 债券代码
    
    Returns:
        是否在绿名单中
    """
    return str(code) in get_green_bond_list()


def init_green_bond_list_on_startup() -> dict:
    """
    启动时初始化债券绿名单缓存
    先清理旧缓存，再更新为今天的绿名单
    
    Returns:
        初始化结果
    """
    logger.info("启动时初始化债券绿名单缓存...")
    # 先清理旧缓存
    clear_green_bond_list_cache()
    # 更新为今天的绿名单
    return update_green_bond_list_cache()
