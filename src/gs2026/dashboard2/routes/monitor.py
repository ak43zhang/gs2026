"""

监控数据路由 - 支持股票、债券、行业三个排行榜

"""

from datetime import datetime

from typing import Dict, Optional

from flask import Blueprint, jsonify, request

import sys

from pathlib import Path

import pandas as pd

import time



# 添加项目根目录到路径

project_root = Path(__file__).parent.parent.parent.parent

if str(project_root) not in sys.path:

    sys.path.insert(0, str(project_root))



from gs2026.dashboard2.services.data_service import DataService

from gs2026.utils.stock_bond_mapping_cache import get_cache



monitor_bp = Blueprint('monitor', __name__)

data_service = DataService()



# ==================== 【P0】单例数据库引擎 ====================

_shared_engine = None



def _get_shared_engine():

    """获取共享数据库引擎（避免每次请求创建新引擎）"""

    global _shared_engine

    if _shared_engine is None:

        from sqlalchemy import create_engine

        from ..config import Config

        _shared_engine = create_engine(Config.MYSQL_URI, pool_recycle=3600, pool_pre_ping=True)

    return _shared_engine



# ==================== 表字段检测缓存（防止SQL写死字段崩溃）====================

_table_columns_cache = {}  # {table_name: set(columns)}


def _get_table_columns(table_name: str) -> set:

    """

    获取表的实际字段集合（带缓存）。

    用于查询前过滤SQL字段，避免"表缺列导致整条SQL崩溃"。

    历史表结构固定，缓存后零开销；当天表建成后结构也稳定。

    """

    if table_name in _table_columns_cache:

        return _table_columns_cache[table_name]

    try:

        from sqlalchemy import inspect

        engine = _get_shared_engine()

        inspector = inspect(engine)

        if not inspector.has_table(table_name):

            return set()  # 表不存在，不缓存（下次重试）

        cols = {c['name'] for c in inspector.get_columns(table_name)}

        _table_columns_cache[table_name] = cols

        return cols

    except Exception as e:

        print(f"检测表字段失败 {table_name}: {e}")

        return set()  # 检测失败返回空集，调用方会保守只查核心字段



# ==================== 【P2】买点候选保存 ====================

def save_buy_point_candidates(date: str, time_str: str, candidates: list, market_data: dict):

    """保存买点候选到数据库（使用MD5去重）

    

    支持两种数据源：

    - 前端POST：candidate含level/tags字段，market_data含conditions数组

    - 后端计算：candidate含score/cond_*字段

    """

    if not candidates:

        return

    

    try:

        import json, hashlib

        from sqlalchemy import text

        

        engine = _get_shared_engine()

        

        save_date = f"{date[:4]}-{date[4:6]}-{date[6:8]}" if len(date) == 8 and '-' not in date else date

        save_time = time_str or datetime.now().strftime('%H:%M:%S')

        

        sql = text("""

            INSERT INTO buy_point_candidates 

            (record_id, date, time, stock_code, stock_name, stock_price, stock_change_pct,

             bond_code, bond_price, bond_change_pct, level, star_color, condition_count, total_conditions,

             conditions, market_context)

            VALUES (:record_id, :date, :time, :stock_code, :stock_name, :stock_price, :stock_change_pct,

             :bond_code, :bond_price, :bond_change_pct, :level, :star_color, :condition_count, :total_conditions,

             :conditions, :market_context)

            ON DUPLICATE KEY UPDATE

            stock_price=VALUES(stock_price), stock_change_pct=VALUES(stock_change_pct),

            bond_price=VALUES(bond_price), bond_change_pct=VALUES(bond_change_pct),

            level=VALUES(level), star_color=VALUES(star_color), condition_count=VALUES(condition_count),

            conditions=VALUES(conditions), market_context=VALUES(market_context)

        """)

        

        market_ctx_json = json.dumps(market_data, ensure_ascii=False, default=str)

        

        with engine.connect() as conn:

            for c in candidates:

                try:

                    code = c.get('code', '')

                    record_id = hashlib.md5(f"{code}{save_date}{save_time}".encode()).hexdigest()

                    

                    # 优先使用前端传来的level，否则从score计算

                    level = c.get('level') or (3 if c.get('score', 0) >= 3 else (2 if c.get('score', 0) >= 2 else 1))

                    

                    # 条件信息：优先使用前端传来的tags

                    tags = c.get('tags', [])

                    if tags:

                        cond_list = [{'name': t, 'passed': True} for t in tags]

                    else:

                        cond_list = [

                            {'name': '主力净额/峰值', 'passed': bool(c.get('cond_net_ratio'))},

                            {'name': '行业排行', 'passed': bool(c.get('cond_industry'))},

                            {'name': '涨幅条件', 'passed': bool(c.get('cond_change_pct'))}

                        ]

                    condition_count = sum(1 for x in cond_list if x['passed'])

                    

                    conn.execute(sql, {

                        'record_id': record_id,

                        'date': save_date,

                        'time': save_time,

                        'stock_code': code,

                        'stock_name': c.get('name', ''),

                        'stock_price': c.get('price'),

                        'stock_change_pct': c.get('change_pct'),

                        'bond_code': c.get('bond_code') or '',

                        'bond_price': c.get('bond_price'),

                        'bond_change_pct': c.get('bond_chg'),

                        'level': level,

                        'star_color': c.get('starColor', 'yellow'),

                        'condition_count': condition_count,

                        'total_conditions': len(cond_list),

                        'conditions': json.dumps(cond_list, ensure_ascii=False),

                        'market_context': market_ctx_json

                    })

                except Exception as e3:

                    print(f"[保存单条失败] {c.get('code')}: {e3}")

            

            conn.commit()

    except Exception as e:

        print(f"[保存买点候选失败] {e}")


# ==================== 交易日判断 ====================
@monitor_bp.route('/latest-trading-date')
def get_latest_trading_date():
    """获取最近的交易日（如果今天不是交易日则返回上一个交易日）"""
    today = datetime.now().strftime('%Y-%m-%d')
    from sqlalchemy import text as sa_text
    sql = sa_text(
        "SELECT trade_date FROM data_jyrl "
        "WHERE trade_date <= :today AND trade_status = '1' "
        "ORDER BY trade_date DESC LIMIT 1"
    )
    try:
        engine = _get_shared_engine()
        with engine.connect() as conn:
            row = conn.execute(sql, {'today': today}).fetchone()
        trading_date = str(row[0]) if row else today
        is_today = (trading_date == today)
        return jsonify({'success': True, 'date': trading_date, 'is_today': is_today})
    except Exception as e:
        return jsonify({'success': True, 'date': today, 'is_today': True})


# ==================== 【P2】买点候选保存路由 ====================
@monitor_bp.route('/buy-points/save', methods=['POST'])
def save_buy_points():
    """保存买点候选（前端POST入口）"""
    try:
        data = request.get_json(silent=True) or {}
        date = data.get('date', '')
        time_str = data.get('time', '')
        candidates = data.get('candidates', [])
        market_context = data.get('market_context', {})
        
        if not date or not time_str:
            return jsonify(success=False, message='缺少日期或时间参数'), 400
        
        save_buy_point_candidates(date, time_str, candidates, market_context)
        return jsonify(success=True, message=f'已保存 {len(candidates)} 只')
    except Exception as e:
        print(f"[save_buy_points] {e}")
        import traceback; traceback.print_exc()
        return jsonify(success=False, message=str(e)), 500

# ==================== 【P1】DataFrame 进程级内存缓存 ====================

_df_cache = None

_df_cache_key = None



def get_cached_sssj_df(redis_key: str):

    """进程级缓存 DataFrame，同一 tick 内不重复加载"""

    global _df_cache, _df_cache_key

    if _df_cache_key == redis_key and _df_cache is not None:

        return _df_cache

    from gs2026.utils import redis_util

    df = redis_util.load_dataframe_by_key(redis_key, use_compression=False)

    if df is not None and not df.empty:

        _df_cache = df

        _df_cache_key = redis_key

    return df





def _enrich_stock_data(stocks: list, date: str = None, time_str: str = None) -> list:

    """

    为股票数据添加债券、行业信息，以及绿名单标记（三层缓存策略优化版）



    Args:

        stocks: 原始股票数据列表



    Returns:

        添加债券/行业/绿名单标记后的股票数据列表

    """

    if not stocks:

        return stocks



    try:

        # 获取映射缓存

        cache = get_cache()



        # 【新增】获取绿名单缓存

        from gs2026.dashboard2.routes.green_bond_list_cache import get_green_bond_list

        green_bond_set = get_green_bond_list()  # 返回 Set[str]



        # 【优化】使用三层缓存策略获取映射

        stock_codes = [stock.get('code', '') for stock in stocks if stock.get('code')]

        mappings = cache.get_mappings_smart(stock_codes)



        # 填充数据

        for stock in stocks:

            stock_code = stock.get('code', '')

            mapping = mappings.get(stock_code)



            if mapping:

                bond_code = mapping.get('bond_code', '-')

                stock['bond_code'] = bond_code

                stock['bond_name'] = mapping.get('bond_name', '-')

                stock['industry_name'] = mapping.get('industry_name', '-')

                # 【新增】绿名单标记：债券代码存在且在绿名单集合中

                stock['is_green_bond'] = (

                    bond_code != '-' and

                    bond_code in green_bond_set

                )

            else:

                stock['bond_code'] = '-'

                stock['bond_name'] = '-'

                stock['industry_name'] = '-'

                stock['is_green_bond'] = False



        # ??????????????window_count
        try:
            if date and time_str:
                stock_codes = [s.get('code', '') for s in stocks if s.get('code')]
                if stock_codes:
                    window_count_map = _get_stock_window_count_batch(date, time_str, stock_codes)
                    for stock in stocks:
                        stock['window_count'] = window_count_map.get(stock.get('code'), 0)
            else:
                for stock in stocks:
                    stock['window_count'] = 0
        except Exception as e:
            print(f"[window_count????] {e}")
            for stock in stocks:
                stock['window_count'] = 0

        return stocks



    except Exception as e:

        print(f"[绿名单标记失败] {e}")

        # 出错时返回原始数据（带空字段），确保 is_green_bond 有默认值

        for stock in stocks:

            stock['bond_code'] = '-'

            stock['bond_name'] = '-'

            stock['industry_name'] = '-'

            stock['is_green_bond'] = False

        return stocks





def _is_historical(date: str | None) -> bool:

    """判断传入的日期是否为历史日期（非今天），历史日期需要走 MySQL"""

    if not date:

        return False

    today = datetime.now().strftime('%Y%m%d')

    return date != today


# ====== 增量排行优化（进程级缓存）======
_rank_incremental = {}       # { 'stock:20260706': { code: {'name':x, 'count':n} } }
_rank_last_time = {}         # { 'stock:20260706': '09:32:06' }


# ====== 停攻时长计算（扣除午休 11:30-13:00）======
_LUNCH_START_SEC = 11 * 3600 + 30 * 60   # 41400  11:30:00
_LUNCH_END_SEC = 13 * 3600               # 46800  13:00:00
_LUNCH_SECONDS = _LUNCH_END_SEC - _LUNCH_START_SEC  # 5400


def _time_to_seconds(t: str) -> int:
    """'HH:MM:SS' -> 当日秒数。异常返回0"""
    try:
        parts = str(t).split(':')
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except Exception:
        return 0


def _trading_seconds_between(last_time: str, current_time: str) -> int:
    """计算 last_time 到 current_time 的交易秒数（扣除午休 11:30-13:00）

    规则:
    - 基础差 = current - last（自然秒数）
    - last 落在午休内 -> 从 13:00 起算
    - current 落在午休内 -> 算到 11:30 为止
    - 完整跨越午休 -> 扣除 5400 秒
    """
    if not last_time or not current_time:
        return 0
    t_last = _time_to_seconds(last_time)
    t_cur = _time_to_seconds(current_time)
    # 规整到交易时间边界
    if _LUNCH_START_SEC <= t_last < _LUNCH_END_SEC:
        t_last = _LUNCH_END_SEC
    if _LUNCH_START_SEC <= t_cur < _LUNCH_END_SEC:
        t_cur = _LUNCH_START_SEC
    gap = t_cur - t_last
    # 完整跨越午休，扣除90分钟
    if t_last < _LUNCH_START_SEC and t_cur >= _LUNCH_END_SEC:
        gap -= _LUNCH_SECONDS
    return max(0, gap)


def _format_stop_duration(seconds: int) -> str:
    """秒 -> '11分18秒' / '45秒' / '1时05分'"""
    seconds = int(seconds) if seconds else 0
    if seconds < 60:
        return f"{seconds}秒"
    if seconds < 3600:
        m, s = divmod(seconds, 60)
        return f"{m}分{s}秒"
    h, rem = divmod(seconds, 3600)
    m = rem // 60
    return f"{h}时{m:02d}分"


def _get_ranking_fast(asset_type, date, time_str, limit=0, use_cache=True):
    """
    通用增量排行查询（stock/bond共用）

    路径1 - 时间前进（实时tick/滑动前进）:
        只查 time > last AND time <= current（~10ms），内存累加
    路径2 - 后退/首次/重启 → 全量重建（~300ms）:
        共享引擎全量 GROUP BY 一次，重建计数器
    
    Args:
        asset_type: 'stock' | 'bond'
        date: 日期（YYYYMMDD 或 YYYY-MM-DD）
        time_str: 时间（HH:MM:SS）
        limit: 返回条数（0=全量）
        use_cache: 是否使用缓存（历史时间点应设为False以确保正确性）
    """
    from sqlalchemy import text

    engine = _get_shared_engine()
    prefix = 'gp' if asset_type == 'stock' else 'zq'
    table = f"monitor_{prefix}_top30_{date.replace('-', '')}"
    cache_key = f"{asset_type}:{date}"

    last_time = _rank_last_time.get(cache_key) if use_cache else None
    counters = _rank_incremental.get(cache_key) if use_cache else None

    if counters is not None and last_time and time_str > last_time:
        # ✅ 路径1: 时间前进 → 增量查询（~10ms）
        # 【停攻时长】SELECT 增加 time，进榜 code 更新 last_attack_time
        sql = text(f"SELECT code, name, time FROM {table} WHERE time > :last AND time <= :current ORDER BY time")
        with engine.connect() as conn:
            rows = conn.execute(sql, {'last': last_time, 'current': time_str}).fetchall()
        for r in rows:
            code, name, t = r[0], r[1], r[2]
            if code in counters:
                counters[code]['count'] += 1
                counters[code]['last_attack_time'] = t   # 更新为最近进榜tick
            else:
                counters[code] = {'name': name, 'count': 1, 'last_attack_time': t}
            # 未进榜 code: last_attack_time 保持不变（满足"用上一个时间"）
    else:
        # ⚠️ 路径2: 后退/首次/重启/历史时间点 → 全量重建（~300ms）
        # 【停攻时长】增加 MAX(time) as last_attack_time（同一次 GROUP BY，零额外开销）
        sql = text(f"""
            SELECT code, name, COUNT(*) as cnt, MAX(time) as last_attack_time FROM {table}
            WHERE time <= :time_str GROUP BY code, name
        """)
        with engine.connect() as conn:
            rows = conn.execute(sql, {'time_str': time_str}).fetchall()
        counters = {r[0]: {'name': r[1], 'count': r[2], 'last_attack_time': r[3]} for r in rows}

    # 更新缓存（仅当 use_cache=True 时）
    if use_cache:
        _rank_incremental[cache_key] = counters
        _rank_last_time[cache_key] = time_str

    # 排序输出
    sorted_items = sorted(counters.items(), key=lambda x: -x[1]['count'])
    if limit:
        sorted_items = sorted_items[:limit]
    result = []
    for i, (code, v) in enumerate(sorted_items):
        last_t = v.get('last_attack_time')
        gap = _trading_seconds_between(last_t, time_str) if last_t else 0
        result.append({
            'code': code, 'name': v['name'], 'count': v['count'], 'rank': i + 1,
            'last_attack_time': last_t,
            'stop_duration_seconds': gap,
            'stop_duration_str': _format_stop_duration(gap),
        })
    return result



def _enrich_stop_duration(data, asset_type, date, time_str=None):
    """为榜单数据补充停攻时长字段（实时模式用）

    用一次 GROUP BY MAX(time) 批量查询榜单内所有 code 的最后进榜时间，
    与 _get_ranking_fast 的路径2口径一致，效率一致（单次查询）。

    Args:
        data: 榜单列表（每项含 code）
        asset_type: 'stock' | 'bond'
        date: 日期（YYYYMMDD 或 YYYY-MM-DD）
        time_str: 参考时间点（None 用 top30 表最新时间）
    """
    if not data:
        return data
    from sqlalchemy import text
    try:
        engine = _get_shared_engine()
        prefix = 'gp' if asset_type == 'stock' else 'zq'
        table = f"monitor_{prefix}_top30_{date.replace('-', '')}"
        with engine.connect() as conn:
            # 参考时间：无 time_str 用表内最新时间
            ref_time = time_str
            if not ref_time:
                row = conn.execute(text(f"SELECT MAX(time) FROM {table}")).fetchone()
                ref_time = row[0] if row and row[0] else None
            if not ref_time:
                # 无数据，填默认
                for item in data:
                    item['last_attack_time'] = None
                    item['stop_duration_seconds'] = 0
                    item['stop_duration_str'] = '-'
                return data
            # 批量查询每个 code 的 MAX(time)（<= ref_time）
            sql = text(f"""
                SELECT code, MAX(time) as last_attack_time FROM {table}
                WHERE time <= :ref GROUP BY code
            """)
            rows = conn.execute(sql, {'ref': ref_time}).fetchall()
            last_map = {r[0]: r[1] for r in rows}
        for item in data:
            code = item.get('code')
            last_t = last_map.get(code)
            gap = _trading_seconds_between(last_t, ref_time) if last_t else 0
            item['last_attack_time'] = last_t
            item['stop_duration_seconds'] = gap
            item['stop_duration_str'] = _format_stop_duration(gap) if last_t else '-'
    except Exception as e:
        logger.warning(f"[停攻时长] 补充失败 ({asset_type}): {e}")
        for item in data:
            item.setdefault('stop_duration_seconds', 0)
            item.setdefault('stop_duration_str', '-')
    return data


def _get_change_pct_batch(date: str, time_str: str, stock_codes: list) -> dict:

    """

    批量获取指定时间点的涨跌幅（从monitor_gp_sssj表）



    Args:

        date: 日期 YYYYMMDD

        time_str: 时间 HH:MM:SS

        stock_codes: 股票代码列表



    Returns:

        {stock_code: change_pct} 字典

    """

    if not stock_codes:

        return {}



    try:

        from gs2026.utils import redis_util



        # 1. 优先从Redis批量获取

        sssj_table = f"monitor_gp_sssj_{date}"

        redis_key = f"{sssj_table}:{time_str}"



        df = redis_util.load_dataframe_by_key(redis_key, use_compression=False)



        if df is not None and not df.empty:

            # 构建字典 {stock_code: change_pct}

            code_col = 'stock_code' if 'stock_code' in df.columns else 'code'

            change_col = 'change_pct'



            df[code_col] = df[code_col].astype(str).str.zfill(6)

            return df.set_index(code_col)[change_col].to_dict()



        # 2. Redis未命中，从MySQL查询

        return _get_change_pct_from_mysql(date, time_str, stock_codes)



    except Exception as e:

        print(f"批量获取涨跌幅失败: {e}")

        return {}





def _get_change_pct_from_mysql(date: str, time_str: str, stock_codes: list) -> dict:

    """从MySQL批量查询涨跌幅"""

    try:

        from sqlalchemy import create_engine, text

        from ..config import Config



        engine = create_engine(Config.MYSQL_URI)

        table_name = f"monitor_gp_sssj_{date}"



        # 批量查询（使用IN语句）

        codes_str = ','.join([f"'{code}'" for code in stock_codes])

        sql = text(f"""

            SELECT stock_code, change_pct

            FROM {table_name}

            WHERE time = :time_str AND stock_code IN ({codes_str})

        """)



        with engine.connect() as conn:

            df = pd.read_sql(sql, conn, params={'time_str': time_str})

            if not df.empty:

                df['stock_code'] = df['stock_code'].astype(str).str.zfill(6)

                return df.set_index('stock_code')['change_pct'].to_dict()



        return {}



    except Exception as e:

        print(f"MySQL批量查询涨跌幅失败: {e}")

        return {}





def _get_bond_change_pct_batch(date: str, time_str: str, bond_codes: list) -> dict:

    """

    批量获取债券指定时间点的涨跌幅（从monitor_zq_sssj表）



    Args:

        date: 日期 YYYYMMDD

        time_str: 时间 HH:MM:SS

        bond_codes: 债券代码列表



    Returns:

        {bond_code: change_pct} 字典

    """

    if not bond_codes:

        return {}



    try:

        from gs2026.utils import redis_util



        # 1. 优先从Redis批量获取

        sssj_table = f"monitor_zq_sssj_{date}"

        redis_key = f"{sssj_table}:{time_str}"



        df = redis_util.load_dataframe_by_key(redis_key, use_compression=False)



        # Redis 无该时间点数据，直接从 MySQL 查询
        if df is None or df.empty:
            return _get_bond_change_pct_from_mysql(date, time_str, bond_codes)



        if df is not None and not df.empty:

            # 构建字典 {bond_code: change_pct}

            code_col = 'bond_code' if 'bond_code' in df.columns else 'code'

            change_col = 'change_pct'



            df[code_col] = df[code_col].astype(str)

            result = df.set_index(code_col)[change_col].to_dict()



            # 同时提取价格字段和金额字段

            if 'price' in df.columns:

                price_map = df.set_index(code_col)['price'].to_dict()

                amount_map = {}

                if 'amount' in df.columns:

                    amount_map = df.set_index(code_col)['amount'].to_dict()

                # 【新增】提取成交量
                volume_map = {}
                if 'volume' in df.columns:
                    volume_map = df.set_index(code_col)['volume'].to_dict()

                # 【新增】提取1分钟字段
                min1_pct_map = {}
                min1_amt_map = {}
                if 'min1_change_pct' in df.columns:
                    min1_pct_map = df.set_index(code_col)['min1_change_pct'].to_dict()
                if 'min1_amount' in df.columns:
                    min1_amt_map = df.set_index(code_col)['min1_amount'].to_dict()

                # 【新增】提取ext_indicators
                ext_indicators_map = {}
                if 'ext_indicators' in df.columns:
                    ext_indicators_map = df.set_index(code_col)['ext_indicators'].to_dict()

                for code in result:

                    result[code] = {
                        'change_pct': result[code],
                        'price': price_map.get(code, '-'),
                        'amount': amount_map.get(code, 0),
                        'volume': volume_map.get(code, 0),
                        'min1_change_pct': min1_pct_map.get(code),
                        'min1_amount': min1_amt_map.get(code),
                        'ext_indicators': ext_indicators_map.get(code),
                    }



            return result



        # 2. Redis未命中，从MySQL查询

        return _get_bond_change_pct_from_mysql(date, time_str, bond_codes)



    except Exception as e:

        print(f"批量获取债券涨跌幅失败: {e}")

        return {}






def _get_bond_industry_batch(bond_codes: list) -> dict:

    """

    批量获取债券所属行业（优化版：使用 bond_industry 缓存，O(1)查询）



    Args:

        bond_codes: 债券代码列表



    Returns:

        {bond_code: industry_name} 字典

    """

    if not bond_codes:

        return {}



    try:

        # 优化后：使用 bond_industry 缓存直接查询（O(1)）

        from gs2026.dashboard2.cache.bond_industry import get_cache



        cache = get_cache()

        if not cache.ensure_cache():

            # 降级：返回默认值

            return {code: '-' for code in bond_codes}



        # O(1) 批量查询

        return cache.get_industries_batch(bond_codes)



    except Exception as e:

        print(f"批量获取债券行业失败: {e}")

        # 降级：返回默认值

        return {code: '-' for code in bond_codes}







def _get_bond_window_count_batch(date: str, time_str: str, bond_codes: list) -> dict:
    """
    ???????window_count?????????????
    ????????????0?????????
    
    Args:
        date: ?? YYYYMMDD
        time_str: ???? HH:MM:SS
        bond_codes: ??????
    
    Returns:
        {bond_code: window_count} ??
    """
    if not bond_codes or not time_str:
        return {}
    
    try:
        from sqlalchemy import create_engine, text
        from gs2026.utils import config_util
        
        url = config_util.get_config('common.url')
        engine = create_engine(url, pool_recycle=3600, pool_pre_ping=True)
        table_name = f"monitor_zq_top30_{date}"
        
        # ????????10???????
        hh = time_str[:2]
        mm = int(time_str[3:5])
        window_start = f"{hh}:{(mm//10)*10:02d}:00"
        
        # ?????????????????? time >= window_start?
        codes_str = "','".join(bond_codes)
        sql = f"""
            SELECT t1.code, t1.window_count
            FROM {table_name} t1
            INNER JOIN (
                SELECT code, MAX(time) as max_time
                FROM {table_name}
                WHERE code IN ('{codes_str}') 
                  AND time >= '{window_start}'   -- ??????????
                  AND time <= '{time_str}'        -- ????
                GROUP BY code
            ) t2 ON t1.code = t2.code AND t1.time = t2.max_time
        """
        
        with engine.connect() as conn:
            result = conn.execute(text(sql))
            # ?????????????
            current_window_counts = {row[0]: row[1] for row in result}
            
            # ???????????????????0
            all_counts = {}
            for code in bond_codes:
                all_counts[code] = current_window_counts.get(code, 0)
            
            return all_counts
            
    except Exception as e:
        print(f"??????window_count??: {e}")
        return {}

def _get_stock_window_count_batch(date: str, time_str: str, stock_codes: list) -> dict:
    """
    ???????window_count?????????????
    ????????????0?????????
    """
    if not stock_codes or not time_str:
        return {}
    
    try:
        from sqlalchemy import text
        
        table_name = f"monitor_gp_top30_{date}"
        codes_str = "','".join(stock_codes)
        
        # ????????10???????
        hh = time_str[:2]
        mm = int(time_str[3:5])
        window_start = f"{hh}:{(mm//10)*10:02d}:00"
        
        # ?????????????????? time >= window_start?
        sql = f"""
            SELECT t1.code, t1.window_count
            FROM {table_name} t1
            INNER JOIN (
                SELECT code, MAX(time) as max_time
                FROM {table_name}
                WHERE code IN ('{codes_str}') 
                  AND time >= '{window_start}'   -- ??????????
                  AND time <= '{time_str}'        -- ????
                GROUP BY code
            ) t2 ON t1.code = t2.code AND t1.time = t2.max_time
        """
        
        engine = _get_shared_engine()
        with engine.connect() as conn:
            result = conn.execute(text(sql))
            # ?????????????
            current_window_counts = {row[0]: row[1] for row in result}
            
            # ???????????????????0
            all_counts = {}
            for code in stock_codes:
                all_counts[code] = current_window_counts.get(code, 0)
            
            return all_counts
            
    except Exception as e:
        print(f"??????window_count??: {e}")
        return {}

def _enrich_bond_data(bonds: list, date: str, time_str: str = None) -> list:

    """

    为债券数据添加涨跌幅和行业信息



    Args:

        bonds: 债券数据列表

        date: 日期 YYYYMMDD

        time_str: 时间 HH:MM:SS（可选）



    Returns:

        添加涨跌幅和行业信息后的债券数据列表

    """

    if not bonds:

        return bonds



    try:

        from gs2026.utils import redis_util

        client = redis_util._get_redis_client()



        # 确定查询时间

        if time_str:

            query_time = time_str

        else:

            # 获取最新时间戳

            sssj_table = f"monitor_zq_sssj_{date}"

            ts_key = f"{sssj_table}:timestamps"

            latest_ts = client.lindex(ts_key, 0)

            if latest_ts:

                query_time = latest_ts.decode('utf-8') if isinstance(latest_ts, bytes) else latest_ts

            else:

                # 无时间戳数据，全部设为"-"

                for bond in bonds:

                    bond['change_pct'] = '-'

                    bond['industry_name'] = '-'

                return bonds



        # 提取所有债券代码

        bond_codes = [b.get('code', '') for b in bonds if b.get('code')]



        # 批量获取涨跌幅和行业信息

        change_pct_map = _get_bond_change_pct_batch(date, query_time, bond_codes)

        industry_map = _get_bond_industry_batch(bond_codes)

        # 【新增】查询window_count（取截止时间的最新值）
        window_count_map = _get_bond_window_count_batch(date, query_time, bond_codes)



        # 填充数据

        for bond in bonds:

            code = bond.get('code', '')

            # 涨跌幅和价格（新格式是dict，旧格式是scalar）

            val = change_pct_map.get(code, '-')

            if isinstance(val, dict):

                bond['change_pct'] = val.get('change_pct', '-')

                bond['price'] = val.get('price', '-')

                bond['amount'] = float(val.get('amount', 0) or 0)

                bond['volume'] = float(val.get('volume', 0) or 0)

                bond['min1_change_pct'] = val.get('min1_change_pct')

                bond['min1_amount'] = val.get('min1_amount')

                # 【新增】ext_indicators
                bond['ext_indicators'] = val.get('ext_indicators')

            else:

                bond['change_pct'] = val

                bond['price'] = '-'

                bond['amount'] = 0

                bond['volume'] = 0

            bond['industry_name'] = industry_map.get(code, '-')

            # 【新增】window_count
            bond['window_count'] = window_count_map.get(code, 0)



        return bonds



    except Exception as e:

        print(f"添加债券涨跌幅和行业信息失败: {e}")

        # 出错时全部设为"-"

        for bond in bonds:

            bond['change_pct'] = '-'

            bond['industry_name'] = '-'

        return bonds





def _enrich_change_pct(stocks: list, date: str, time_str: str = None) -> list:

    """

    为股票数据添加涨跌幅（批量优化版）

    从monitor_gp_sssj表批量获取指定时间的change_pct

    - 1次批量查询替代60次逐个查询

    - 只取指定时间点数据，不查找历史

    - 缺失数据保持"-"

    """

    if not stocks:

        return stocks



    try:

        from gs2026.utils import redis_util

        client = redis_util._get_redis_client()



        # 确定查询时间

        if time_str:

            query_time = time_str

        else:

            # 【修复】统一用 _get_latest_sssj_time（Redis优先，MySQL回退）

            query_time = _get_latest_sssj_time(date, 'stock')

            if not query_time:

                for stock in stocks:

                    stock['change_pct'] = '-'

                return stocks



        # 提取所有股票代码

        stock_codes = [s['code'].zfill(6) for s in stocks if s.get('code')]



        # 批量获取涨跌幅（1次查询）

        change_pct_map = _get_change_pct_batch(date, query_time, stock_codes)



        # 填充数据（无数据则保持"-"）

        for stock in stocks:

            code = stock.get('code', '').zfill(6)

            change_pct = change_pct_map.get(code)



            if change_pct is not None:

                stock['change_pct'] = change_pct

            else:

                stock['change_pct'] = '-'  # 停牌/新股等保持"-"



        return stocks



    except Exception as e:

        print(f"添加涨跌幅失败: {e}")

        # 出错时全部设为"-"

        for stock in stocks:

            stock['change_pct'] = '-'

        return stocks





def _enrich_change_pct_and_main_net(stocks: list, date: str, time_str: str = None) -> list:

    """

    为股票数据添加涨跌幅和主力净额（批量优化版）

    从 monitor_gp_sssj 表批量获取 change_pct 和累计 main_net_amount

    【替代原 _enrich_change_pct 函数】

    """

    if not stocks:

        return stocks



    try:

        from gs2026.utils import redis_util

        client = redis_util._get_redis_client()



        # 确定查询时间

        if time_str:

            query_time = time_str

        else:

            # 【修复】统一用 _get_latest_sssj_time（Redis优先，MySQL回退）

            query_time = _get_latest_sssj_time(date, 'stock')

            if not query_time:

                for stock in stocks:

                    stock['change_pct'] = '-'

                    stock['main_net_amount'] = 0

                return stocks



        # 提取所有股票代码

        stock_codes = [s['code'].zfill(6) for s in stocks if s.get('code')]



        # 批量获取涨跌幅和主力净额（1次查询，已包含累计值和派生字段）

        change_pct_map, main_net_map, derived_maps = _get_change_pct_and_main_net_batch(date, query_time, stock_codes)



        # 填充数据

        for stock in stocks:

            code = stock.get('code', '').zfill(6)



            # 涨跌幅（当前时间点）

            change_pct = change_pct_map.get(code)

            stock['change_pct'] = change_pct if change_pct is not None else '-'



            # 主力净额（已从cumulative_main_net或main_net_amount获取）

            main_net = main_net_map.get(code)

            stock['main_net_amount'] = main_net if main_net is not None else 0

            stock['cumulative_main_net'] = main_net if main_net is not None else 0  # 前端峰值净额计算需要



            # 派生字段（自动填充）

            for fname, fmap in derived_maps.items():

                stock[fname] = fmap.get(code, 0)



            # 价格字段

            if 'price' in derived_maps:

                stock['price'] = derived_maps['price'].get(code, '-')



        return stocks



    except Exception as e:

        print(f"添加涨跌幅和主力净额失败: {e}")

        for stock in stocks:

            stock['change_pct'] = '-'

            stock['main_net_amount'] = 0

        return stocks





def _get_change_pct_and_main_net_batch(date: str, time_str: str, stock_codes: list) -> tuple:

    """

    批量获取涨跌幅和主力净额和派生字段

    返回: (change_pct_map, main_net_map, derived_maps)

    """

    import pandas as pd

    from gs2026.utils import redis_util



    # 派生字段列表（与 monitor_derived_fields.py 同步）

    DERIVED_DISPLAY_FIELDS = ['consecutive_attacks', 'main_net_count', 'max_cumulative_main_net', 'min1_change_pct', 'min1_amount', 'amount', 'volume']



    if not stock_codes:

        return {}, {}, {f: {} for f in DERIVED_DISPLAY_FIELDS}



    change_pct_map = {}

    main_net_map = {}

    derived_maps = {f: {} for f in DERIVED_DISPLAY_FIELDS}



    def _extract_all_vectorized(df, code_col):

        """【性能优化】用向量化操作替代 iterrows，从 DataFrame 提取所有字段"""

        nonlocal change_pct_map, main_net_map, derived_maps



        # 确保 code 列已格式化

        codes = df[code_col].astype(str).str.zfill(6)



        # 涨跌幅（向量化）

        if 'change_pct' in df.columns:

            change_pct_map = dict(zip(codes, df['change_pct'].fillna(0).astype(float)))



        # 价格（向量化）

        if 'price' in df.columns:

            price_map = dict(zip(codes, df['price'].fillna(0).astype(float)))

            # 合并到 derived_maps 方便统一处理

            derived_maps['price'] = price_map



        # 主力净额（向量化，优先 cumulative_main_net）

        if 'cumulative_main_net' in df.columns:

            cum = df['cumulative_main_net'].fillna(0).astype(float)

            if 'main_net_amount' in df.columns:

                mna = df['main_net_amount'].fillna(0).astype(float)

                # cumulative_main_net 优先，为0时用 main_net_amount

                values = cum.where(cum != 0, mna)

            else:

                values = cum

            main_net_map = dict(zip(codes, values))

        elif 'main_net_amount' in df.columns:

            main_net_map = dict(zip(codes, df['main_net_amount'].fillna(0).astype(float)))



        # 派生字段（向量化）

        for fname in DERIVED_DISPLAY_FIELDS:

            if fname in df.columns:

                derived_maps[fname] = dict(zip(codes, df[fname].fillna(0).astype(float)))



    def _extract_derived(df, code_col):

        """从 DataFrame 提取派生字段（供 MySQL 路径使用）"""

        nonlocal derived_maps

        codes = df[code_col].astype(str).str.zfill(6)

        # 价格

        if 'price' in df.columns:

            derived_maps['price'] = dict(zip(codes, df['price'].fillna(0).astype(float)))

        # 其他派生字段

        for fname in DERIVED_DISPLAY_FIELDS:

            if fname in df.columns and fname != 'price':

                derived_maps[fname] = dict(zip(codes, df[fname].fillna(0).astype(float)))



    try:

        # 1. 【P1优化】优先从内存缓存获取 DataFrame

        sssj_table = f"monitor_gp_sssj_{date}"

        redis_key = f"{sssj_table}:{time_str}"



        df = get_cached_sssj_df(redis_key)



        if df is not None and not df.empty:

            code_col = 'stock_code' if 'stock_code' in df.columns else 'code'



            # 【性能优化】一次向量化操作提取所有字段（替代 3次 iterrows）

            _extract_all_vectorized(df, code_col)



            if change_pct_map and main_net_map:

                return change_pct_map, main_net_map, derived_maps

            # 如果Redis中没有主力净额字段，继续走MySQL查询



        # 2. Redis未命中或没有主力净额字段，从MySQL查询

        from sqlalchemy import text



        engine = _get_shared_engine()  # 【P0优化】使用单例引擎

        codes_str = ','.join([f"'{c}'" for c in stock_codes])

        table_name = f"monitor_gp_sssj_{date}"



        # 【容错修复】查询前检测表实际字段，只查存在的，避免"表缺列导致整条SQL崩溃"

        # 根因：历史某天(如20260727)建表时机异常缺consecutive_attacks列，

        #       写死字段的SQL会整条崩溃，导致change_pct/主力净额等核心字段全部归零。

        # 与Redis路径(_extract_all_vectorized逐字段判断)保持一致的容错能力。

        existing_cols = _get_table_columns(table_name)

        # 核心字段（缺失时用降级默认，但通常都在）

        base_cols = [c for c in ['stock_code', 'change_pct', 'cumulative_main_net', 'price'] if not existing_cols or c in existing_cols]

        # 派生字段：只查表中真实存在的

        safe_derived = [f for f in DERIVED_DISPLAY_FIELDS if not existing_cols or f in existing_cols]

        select_cols = base_cols + safe_derived

        # 兜底：至少要有stock_code

        if 'stock_code' not in select_cols:

            select_cols = ['stock_code'] + select_cols

        query = f"""

            SELECT {', '.join(select_cols)}

            FROM {table_name}

            WHERE time = '{time_str}' AND stock_code IN ({codes_str})

        """



        with engine.connect() as conn:

            df = pd.read_sql(query, conn)

            # 【P1优化】用向量化替代 iterrows 循环
            # 【容错】缺失的字段 _extract_all_vectorized 内部用 if col in df.columns 判断，自动跳过并保持默认0
            if not df.empty:
                _extract_all_vectorized(df, 'stock_code')



    except Exception as e:

        print(f"批量查询涨跌幅和主力净额失败: {e}")



    return change_pct_map, main_net_map, derived_maps





@monitor_bp.route('/attack-ranking/stock', methods=['GET'])

def get_stock_ranking():

    """获取股票上攻排行（含债券/行业信息，支持实时和时间轴）"""

    try:

        date = request.args.get('date')

        time_str = request.args.get('time')  # 时间轴参数

        limit = int(request.args.get('limit', 0))  # 0=全量

        use_mysql = _is_historical(date)



        # 如果时间参数存在，使用 at-time 查询（时间轴模式）

        if time_str:

            actual_date = (date or datetime.now().strftime('%Y%m%d')).replace('-', '')

            data = _get_ranking_fast('stock', actual_date, time_str, limit, use_cache=False)

            # 补充债券和行业信息

            data = _enrich_stock_data(data, actual_date, time_str)

            # 添加涨跌幅和主力净额（使用指定时间点）

            data = _enrich_change_pct_and_main_net(data, actual_date, time_str)

            # 标记红名单

            try:

                from gs2026.dashboard2.routes.red_list_cache import get_red_list

                red_list = get_red_list()

                for item in data:

                    item['is_red'] = item.get('code', '') in red_list

            except Exception:

                for item in data:

                    item['is_red'] = False

            # 排序：红名单优先，然后按次数倒序

            data.sort(key=lambda x: (-int(x.get('is_red', False)), -x.get('count', 0)))

            return jsonify({

                'success': True,

                'data': data,

                'count': len(data),

                'type': 'stock',

                'mode': 'timeline',

                'time': time_str

            })



        # 特殊处理1：历史日期（非今天）且未指定时间，自动使用15:00:00

        if date and _is_historical(date):

            data = _get_ranking_fast('stock', date, '15:00:00', limit)

            # 补充债券和行业信息

            data = _enrich_stock_data(data, date, '15:00:00')

            # 添加涨跌幅和主力净额

            data = _enrich_change_pct_and_main_net(data, date, '15:00:00')

            # 标记红名单

            try:

                from gs2026.dashboard2.routes.red_list_cache import get_red_list

                red_list = get_red_list()

                for item in data:

                    item['is_red'] = item.get('code', '') in red_list

            except Exception:

                for item in data:

                    item['is_red'] = False

            # 排序：红名单优先，然后按次数倒序

            data.sort(key=lambda x: (-int(x.get('is_red', False)), -x.get('count', 0)))

            return jsonify({

                'success': True,

                'data': data,

                'count': len(data),

                'type': 'stock',

                'mode': 'historical',

                'note': '历史日期自动使用15:00:00数据'

            })



        # 特殊处理2：如果未指定时间且当前时间 > 15:00:00，自动使用15:00:00

        if not date:

            now = datetime.now().strftime('%H:%M:%S')

            if now > '15:00:00':

                date = datetime.now().strftime('%Y%m%d')

                data = _get_ranking_fast('stock', date, '15:00:00', limit)
                # 补充债券和行业信息，以及window_count
                data = _enrich_stock_data(data, date, '15:00:00')

                # 添加涨跌幅和主力净额
                data = _enrich_change_pct_and_main_net(data, date, '15:00:00')

                # 标记红名单

                try:

                    from gs2026.dashboard2.routes.red_list_cache import get_red_list

                    red_list = get_red_list()

                    for item in data:

                        item['is_red'] = item.get('code', '') in red_list

                except Exception:

                    for item in data:

                        item['is_red'] = False

                # 排序：红名单优先，然后按次数倒序

                data.sort(key=lambda x: (-int(x.get('is_red', False)), -x.get('count', 0)))

                return jsonify({

                    'success': True,

                    'data': data,

                    'count': len(data),

                    'type': 'stock',

                    'note': '已自动回退到15:00:00数据'

                })



        # 获取原始股票数据（实时模式）

        data = data_service.get_stock_ranking(limit=limit, date=date, use_mysql=use_mysql)

        # 补充债券和行业信息，以及window_count
        actual_date = (date or datetime.now().strftime('%Y%m%d')).replace('-', '')
        data = _enrich_stock_data(data, actual_date, datetime.now().strftime("%H:%M:%S"))

        # 添加涨跌幅和主力净额

        data = _enrich_change_pct_and_main_net(data, actual_date)

        # 【停攻时长】实时模式补充停攻时长
        data = _enrich_stop_duration(data, 'stock', actual_date, None)



        # 标记红名单

        try:

            from gs2026.dashboard2.routes.red_list_cache import get_red_list

            red_list = get_red_list()

            for item in data:

                item['is_red'] = item.get('code', '') in red_list

        except Exception:

            # 红名单标记失败不影响主功能

            for item in data:

                item['is_red'] = False



        # 排序：按次数倒序

        data.sort(key=lambda x: -x.get('count', 0))



        # 【修复】格式化价格为2位小数字符串，避免前端精度问题

        for item in data:

            price = item.get('price')

            if price is not None and price != '-':

                try:

                    item['price'] = f"{float(price):.2f}"

                except:

                    item['price'] = '-'



        return jsonify({

            'success': True,

            'data': data,

            'count': len(data),

            'type': 'stock',

            'mode': 'realtime'

        })

    except Exception as e:

        return jsonify({

            'success': False,

            'error': str(e),

            'type': 'stock'

        }), 500





@monitor_bp.route('/attack-ranking/bond', methods=['GET'])

def get_bond_ranking():

    """获取债券上攻排行（含涨跌幅、行业信息和绿名单标记）"""

    try:

        date = request.args.get('date')

        time_str = request.args.get('time')  # 时间参数，支持时间轴点击

        limit = int(request.args.get('limit', 0))  # 0=全量

        actual_date = (date or datetime.now().strftime('%Y%m%d')).replace('-', '')

        # 如果时间参数存在，使用 at-time 查询（时间轴模式）
        # 确定查询时间（确保time_str不为None）
        if time_str:
            query_time = time_str
            data = _get_ranking_fast('bond', actual_date, time_str, limit, use_cache=False)
        elif date and _is_historical(date):
            # 历史日期且无time参数，自动使用15:00:00
            query_time = '15:00:00'
            data = _get_ranking_fast('bond', date, query_time, limit)
        else:
            # 【修复】当日模式：判断当前时间是否在15:00后
            # 如果是15:00后，使用15:00:00查询，确保返回完整数据（含涨跌幅）
            # 否则使用实时模式
            now = datetime.now()
            current_time = now.hour * 100 + now.minute  # 转换为 HHMM 格式
            if current_time >= 1500:  # 15:00 后
                query_time = '15:00:00'
                data = _get_ranking_fast('bond', actual_date, query_time, limit, use_cache=False)
            else:
                # 当日实时模式：不使用墙上时钟（datetime.now()）
                # 【修复】墙上时钟(如09:34:41)不在债券3秒采集网格(:03/:06/:09...)上，
                #        会导致查询 monitor_zq_sssj:09:34:41 未命中、涨跌幅全为'-'。
                #        使用 _get_ranking_fast 替代 data_service.get_bond_ranking，
                #        确保停攻时长(last_attack_time)正确计算和刷新。
                query_time = _get_latest_sssj_time(actual_date, 'bond') or datetime.now().strftime('%H:%M:%S')
                data = _get_ranking_fast('bond', actual_date, query_time, limit, use_cache=False)

        # 添加涨跌幅和行业信息
        data = _enrich_bond_data(data, actual_date, query_time)



        # 标记绿名单（唯一真相源，按 actual_date 选数据源：当天Redis/历史MySQL）

        try:

            from gs2026.dashboard2.routes.green_bond_list_cache import get_green_set_for_date_v2

            green_bond_list, green_status = get_green_set_for_date_v2(actual_date)

            if green_status == 'error':

                # 查询出错：不标记绿名单（避免误标所有债券为非绿），前端可提示重试

                logger.warning(f"绿名单查询出错，跳过标记: date={actual_date}")

                for item in data:

                    item['is_green'] = False

                    item['green_status'] = 'error'

            else:

                for item in data:

                    item['is_green'] = item.get('code', '') in green_bond_list

                    item['green_status'] = green_status

        except Exception as e:

            logger.warning(f"绿名单标记失败: {e}")

            for item in data:

                item['is_green'] = False

                item['green_status'] = 'error'



        # 【新增】标记3秒时间区间内的实时上攻数据并排序

        data = _mark_and_sort_realtime_attacks(data, actual_date, time_str)

        # 【停攻时长】实时模式补充停攻时长（时间轴模式已在_get_ranking_fast中计算）
        if not time_str:
            data = _enrich_stop_duration(data, 'bond', actual_date, query_time)
        
        # 【新增】通用名单标记：自动为每个item添加 list_colors/list_color/is_<color>
        # 新增颜色名单时零改动（注册执行器即可）
        try:
            from ..services.bond_list_registry import BondListRegistry
            from datetime import datetime as _dt
            # actual_date 是字符串('20260819')，转为 date 对象供名单查询
            _list_date = _dt.strptime(actual_date, '%Y%m%d').date()
            # 注意：is_green 已由上方绿名单专用逻辑标记，这里补充其他名单+list_color
            BondListRegistry.batch_mark_items(data, _list_date, code_key='code', skip_colors={'green'})
        except Exception as e:
            logger.warning(f"通用名单标记失败: {e}")
            for item in data:
                item.setdefault('list_colors', [])
                item.setdefault('list_color', 'none')
                item.setdefault('list_weight', 0)
                item.setdefault('is_blue', False)

        # 【修复】格式化价格为2位小数字符串，避免前端精度问题
        for item in data:
            price = item.get('price')
            if price is not None and price != '-':
                try:
                    item['price'] = f"{float(price):.2f}"
                except:
                    item['price'] = '-'

        return jsonify({

            'success': True,

            'data': data,

            'count': len(data),

            'type': 'bond'

        })

    except Exception as e:

        return jsonify({

            'success': False,

            'error': str(e),

            'type': 'bond'

        }), 500





@monitor_bp.route('/attack-ranking/industry', methods=['GET'])

def get_industry_ranking():

    """获取行业上攻排行（支持 time 参数）"""

    try:
        date = request.args.get('date')
        limit = int(request.args.get('limit', 0))  # 【改】0=全部行业（原30）；显式传limit的"仅前N行业"筛选不受影响
        sort_by = request.args.get('sort_by', 'avg_change_pct')  # 【改】默认按平均涨幅降序（原count）；count | avg_change_pct
        time_str = request.args.get('time')  # 【新增】支持时间轴
        use_mysql = True  # Redis优先，无数据自动回退MySQL（收盘后Redis过期场景）
        data = data_service.get_industry_ranking(limit=limit, date=date, use_mysql=use_mysql, sort_by=sort_by, time_str=time_str)

        return jsonify({

            'success': True,

            'data': data,

            'count': len(data),

            'type': 'industry'

        })

    except Exception as e:

        return jsonify({

            'success': False,

            'error': str(e),

            'type': 'industry'

        }), 500





@monitor_bp.route('/attack-ranking/all', methods=['GET'])

def get_all_rankings():

    """获取所有排行榜（股票、债券、行业）"""

    try:

        date = request.args.get('date')

        use_mysql = True  # Redis优先，无数据自动回退MySQL

        data = data_service.get_all_rankings(limit=30, date=date, use_mysql=use_mysql)

        return jsonify({

            'success': True,

            'data': data,

            'count': {

                'stock': len(data['stock']),

                'bond': len(data['bond']),

                'industry': len(data['industry'])

            }

        })

    except Exception as e:

        return jsonify({

            'success': False,

            'error': str(e)

        }), 500





@monitor_bp.route('/attack-ranking/<asset_type>/at-time', methods=['GET'])

def get_ranking_at_time(asset_type):

    """

    获取某个时间点的上攻排行



    Query Params:

        date: 日期 YYYYMMDD

        time: 截止时间 HH:MM:SS

        limit: 返回条数，默认0(全量)

    """

    try:

        date = request.args.get('date')

        time_str = request.args.get('time')

        limit = int(request.args.get('limit', 0))  # 0=全量

        data = data_service.get_ranking_at_time(

            asset_type=asset_type, limit=limit,

            date=date, time_str=time_str

        )

        # 【修复】为股票/债券添加停攻时长
        # 【关键修复】time_str 可能是空字符串，需要检查是否为 None
        if asset_type in ['stock', 'bond'] and data and time_str is not None:
            actual_date = (date or datetime.now().strftime('%Y%m%d')).replace('-', '')
            data = _enrich_stop_duration(data, asset_type, actual_date, time_str)

        # 【修复】为债券数据添加涨跌幅和行业信息
        # 【关键修复】time_str 可能是空字符串，需要检查是否为 None
        if asset_type == 'bond' and data and time_str is not None:

            actual_date = (date or datetime.now().strftime('%Y%m%d')).replace('-', '')

            data = _enrich_bond_data(data, actual_date, time_str)



            # 【修复】标记绿名单（唯一真相源，按 actual_date 选数据源：当天Redis/历史MySQL）

            try:

                from gs2026.dashboard2.routes.green_bond_list_cache import get_green_set_for_date_v2

                green_bond_list, green_status = get_green_set_for_date_v2(actual_date)

                if green_status == 'error':

                    logger.warning(f"at-time绿名单查询出错，跳过标记: date={actual_date}")

                    for item in data:

                        item['is_green'] = False

                        item['green_status'] = 'error'

                else:

                    for item in data:

                        item['is_green'] = item.get('code', '') in green_bond_list

                        item['green_status'] = green_status

            except Exception as e:

                logger.warning(f"at-time绿名单标记失败: {e}")

                for item in data:

                    item['is_green'] = False

                    item['green_status'] = 'error'

            # 【新增】标记蓝名单（与绿名单展示机制一致）

            # 【新增】通用名单标记：自动补充其他名单+list_color（is_green已由上方标记）

            try:

                from ..services.bond_list_registry import BondListRegistry

                from datetime import datetime as _dt

                _list_date = _dt.strptime(actual_date, '%Y%m%d').date()

                BondListRegistry.batch_mark_items(data, _list_date, code_key='code', skip_colors={'green'})

            except Exception as e:

                logger.warning(f"at-time通用名单标记失败: {e}")

                for item in data:

                    item.setdefault('list_colors', [])

                    item.setdefault('list_color', 'none')

                    item.setdefault('list_weight', 0)

                    item.setdefault('is_blue', False)



        return jsonify({

            'success': True,

            'data': data,

            'count': len(data),

            'type': asset_type,

            'time': time_str

        })

    except Exception as e:

        return jsonify({

            'success': False,

            'error': str(e)

        }), 500





def _query_market_avg_fast(engine, date):
    """轻量查询大盘均值（复用共享引擎，无DataService实例化开销）"""
    from sqlalchemy import text
    table_name = f"monitor_gp_apqd_{date.replace('-', '')}"
    sql = text(f"SELECT time, avg_change_pct as change_pct FROM {table_name} ORDER BY time")
    try:
        with engine.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [{'time': str(r[0]), 'change_pct': r[1]} for r in rows]
    except Exception as e:
        print(f'[market-overview] _query_market_avg_fast 失败: {e}')
        return []


def _query_bond_market_avg_fast(engine, date):
    """轻量查询债券大盘均值（复用共享引擎）"""
    from sqlalchemy import text
    table_name = f"monitor_zq_apqd_{date.replace('-', '')}"
    sql = text(f"SELECT time, avg_change_pct as change_pct FROM {table_name} ORDER BY time")
    try:
        with engine.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [{'time': str(r[0]), 'change_pct': r[1]} for r in rows]
    except Exception as e:
        print(f'[market-overview] _query_bond_market_avg_fast 失败: {e}')
        return []


@monitor_bp.route('/market-overview', methods=['GET'])

def get_market_overview():

    """获取大盘数据"""

    try:

        date = request.args.get('date')

        time_str = request.args.get('time')

        use_mysql = True

        data = data_service.get_market_stats(date=date, use_mysql=use_mysql, time_str=time_str)

        # 补充查询：复用共享引擎，避免DataService实例化开销
        engine = _get_shared_engine()
        actual_date = (date or datetime.now().strftime('%Y%m%d')).replace('-', '')

        if len(data.get('market_avg', [])) <= 1:
            data['market_avg'] = _query_market_avg_fast(engine, actual_date)

        if 'bond_market_avg' not in data or len(data.get('bond_market_avg', [])) <= 1:
            data['bond_market_avg'] = _query_bond_market_avg_fast(engine, actual_date)

        return jsonify({

            'success': True,

            'data': data

        })

    except Exception as e:

        return jsonify({

            'success': False,

            'error': str(e)

        }), 500





@monitor_bp.route('/timestamps', methods=['GET'])

def get_timestamps():

    """获取指定日期的所有数据时间点"""

    try:

        date = request.args.get('date')

        data = data_service.get_timestamps(date=date)

        return jsonify({

            'success': True,

            'data': data,

            'count': len(data)

        })

    except Exception as e:

        return jsonify({

            'success': False,

            'error': str(e)

        }), 500





@monitor_bp.route('/sector-distribution', methods=['GET'])

def get_sector_distribution():

    """获取板块分布数据"""

    try:

        date = request.args.get('date')

        use_mysql = True  # Redis优先，无数据自动回退MySQL

        data = data_service.get_industry_ranking(limit=30, date=date, use_mysql=use_mysql)

        return jsonify({

            'success': True,

            'data': data,

            'count': len(data)

        })

    except Exception as e:

        return jsonify({

            'success': False,

            'error': str(e)

        }), 500





@monitor_bp.route('/latest-messages', methods=['GET'])

def get_latest_messages():

    """获取最新消息（支持时间过滤）"""

    try:

        limit = 9999

        date = request.args.get("date")

        time_str = request.args.get("time")

        data = data_service.get_combine_ranking(limit=limit, date=date, time_str=time_str)

        return jsonify({

            'success': True,

            'data': data,

            'count': len(data)

        })

    except Exception as e:

        return jsonify({

            'success': False,

            'error': str(e)

        }), 500

@monitor_bp.route('/chart-data/<bond_code>/<stock_code>', methods=['GET'])

def get_chart_data(bond_code, stock_code):

    """

    获取债券和正股的分时图数据



    Args:

        bond_code: 债券代码

        stock_code: 正股代码



    Query Params:

        date: 日期 YYYYMMDD，默认今天



    Returns:

        {

            'success': True,

            'data': {

                'bond': [{'time': '09:30:00', 'price': 120.5, 'change_pct': 0.5}, ...],

                'stock': [{'time': '09:30:00', 'price': 15.2, 'change_pct': 1.2}, ...]

            }

        }

    """

    try:

        date = request.args.get('date')

        data = data_service.get_chart_data(

            bond_code=bond_code,

            stock_code=stock_code,

            date=date

        )

        return jsonify({

            'success': True,

            'data': data

        })

    except Exception as e:

        return jsonify({

            'success': False,

            'error': str(e)

        }), 500


# ==================== 债券日K线（直查 data_bond_daily_ods，含均线）====================
# 日K进程内 LRU 缓存：历史日期K线不变可长缓存；当日盘中会变用短TTL
_bond_kline_cache = {}       # {(code, end, n): (data, ts, ttl)}
_KLINE_CACHE_TTL_HISTORY = 3600   # 历史日期：1小时
_KLINE_CACHE_TTL_TODAY = 60       # 当日：60秒（盘中K线仍在变）
_KLINE_CACHE_MAX = 300            # 最多缓存 (券,日,根数) 组合


def clear_bond_kline_cache():
    """清空日K缓存（用于调试或数据更新后）"""
    global _bond_kline_cache
    _bond_kline_cache.clear()
    print('[日K缓存] 已清空')


def _get_bond_daily_kline(bond_code: str, end_date: str = None, n: int = 120):
    """获取债券日K数据（直查 data_bond_daily_ods）。

    Args:
        bond_code: 债券代码
        end_date: YYYYMMDD，返回该日及之前 n 根（支持历史回看）；空=最新
        n: 根数，默认120（约半年）

    Returns:
        list[dict]，时间升序，含 OHLC/volume/ma5/ma10/ma20/ma60/change_pct
    """
    import time as _t
    key = (str(bond_code), end_date or 'latest', int(n))
    now = _t.time()

    # 命中缓存
    hit = _bond_kline_cache.get(key)
    if hit is not None:
        data, ts, ttl = hit
        if now - ts < ttl:
            return data

    from sqlalchemy import text
    engine = _get_shared_engine()

    date_cond = ""
    params = {'code': str(bond_code), 'n': int(n)}
    today = datetime.now().strftime('%Y%m%d')
    is_history = bool(end_date) and end_date.replace('-', '') < today
    if end_date:
        ed = end_date.replace('-', '')
        params['end'] = f"{ed[:4]}-{ed[4:6]}-{ed[6:8]}"
        date_cond = "AND date <= :end"

    sql = text(f"""
        SELECT date, open, high, low, close, volume,
               ma5, ma10, ma20, ma60, pre_close, zf AS change_pct
        FROM data_bond_daily_ods
        WHERE bond_code = :code {date_cond}
        ORDER BY date DESC
        LIMIT :n
    """)
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params=params)

    if df is None or df.empty:
        data = []
    else:
        df = df.iloc[::-1].reset_index(drop=True)  # 倒序→时间升序
        # 日期转字符串
        df['date'] = df['date'].astype(str)
        # 数值列：NaN/inf 转 None（JSON 友好）
        num_cols = ['open', 'high', 'low', 'close', 'volume', 'ma5', 'ma10', 'ma20', 'ma60', 'pre_close', 'change_pct']
        for col in num_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
                # 关键：NaN/inf 转 None，确保 JSON 序列化正确
                df[col] = df[col].replace({float('nan'): None, float('inf'): None, float('-inf'): None})
                df[col] = df[col].where(pd.notna(df[col]), None)
        # 最终确保所有 NaN 都被替换（包括其他可能的列）
        df = df.replace({float('nan'): None, float('inf'): None, float('-inf'): None})
        data = df.where(pd.notna(df), None).to_dict('records')

    # 写缓存（LRU 淘汰最老）
    ttl = _KLINE_CACHE_TTL_HISTORY if is_history else _KLINE_CACHE_TTL_TODAY
    if len(_bond_kline_cache) >= _KLINE_CACHE_MAX:
        oldest = min(_bond_kline_cache.items(), key=lambda kv: kv[1][1])[0]
        del _bond_kline_cache[oldest]
    _bond_kline_cache[key] = (data, now, ttl)
    return data


@monitor_bp.route('/kline/bond/<bond_code>', methods=['GET'])
def get_bond_kline(bond_code):
    """债券日K线接口（直查 data_bond_daily_ods，含均线，支持历史回看）。

    Query Params:
        end: YYYYMMDD，返回该日及之前 n 根；空=最新
        n:   根数，默认120

    Returns:
        {success, data: [{date,open,high,low,close,volume,ma5,ma10,ma20,ma60,change_pct}], count}
    """
    try:
        end_date = request.args.get('end') or None
        n = int(request.args.get('n', 120) or 120)
        n = max(1, min(n, 500))  # 上限保护
        data = _get_bond_daily_kline(bond_code, end_date, n)
        return jsonify({'success': True, 'data': data, 'count': len(data)})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@monitor_bp.route('/bond-max-since', methods=['GET'])
def get_bond_max_since():
    """【回撤展示】查询某债券从某时间后的最高价（重启后恢复用）
    
    Query Params:
        code: 债券代码
        date: 日期（YYYYMMDD）
        time: 锚定时间（HH:MM:SS）
    
    Returns:
        {success, max_price}
    """
    try:
        code = request.args.get('code')
        date = request.args.get('date')
        anchor_time = request.args.get('time')
        
        if not code or not date or not anchor_time:
            return jsonify({'success': False, 'error': '缺少参数'}), 400
        
        date_nodash = date.replace('-', '')
        table = f"monitor_zq_sssj_{date_nodash}"
        
        from sqlalchemy import text
        engine = _get_shared_engine()
        
        sql = text(f"""
            SELECT MAX(price) as max_price 
            FROM {table} 
            WHERE code = :code AND time >= :anchor_time
        """)
        
        with engine.connect() as conn:
            row = conn.execute(sql, {'code': code, 'anchor_time': anchor_time}).fetchone()
            max_price = float(row[0]) if row and row[0] else None
        
        return jsonify({
            'success': True,
            'max_price': max_price,
            'code': code,
            'since': anchor_time
        })
    except Exception as e:
        logger.warning(f'[回撤展示] 查询最高价失败: {e}')
        return jsonify({'success': False, 'error': str(e)}), 500


@monitor_bp.route('/chart-data/bond-batch', methods=['POST'])
def get_bond_charts_batch():
    """批量获取多只债券分时数据（债券榜单批量分时图弹窗，扩展功能）。

    纯新增路由，不影响既有 /chart-data/<bond>/<stock> 单券接口。

    Request JSON:
        {
            "codes": ["113050", "127084", ...],   # 债券代码列表，最多16
            "date": "20260812",                    # 可选，默认今天
            "since": {"113050": "10:23:15", ...}   # 可选增量游标
        }

    Returns:
        { "success": true, "data": {code: [ticks...]}, "count": N }
    """
    MAX_CODES = 16
    try:
        payload = request.get_json(silent=True) or {}
        codes = payload.get('codes') or []
        if not isinstance(codes, list):
            codes = []
        # 去重保序 + 上限截断（后端硬保险）
        seen = set()
        uniq = []
        for c in codes:
            cs = str(c).strip()
            if cs and cs not in seen:
                seen.add(cs)
                uniq.append(cs)
        uniq = uniq[:MAX_CODES]

        date = payload.get('date')
        since = payload.get('since') if isinstance(payload.get('since'), dict) else None

        date = payload.get('date')
        since = payload.get('since') if isinstance(payload.get('since'), dict) else None

        # 【调试计时】
        import time as _time
        _t0 = _time.time()
        data = data_service.get_bond_ticks_batch(uniq, date=date, since=since)
        _dt = (_time.time() - _t0) * 1000

        return jsonify({
            'success': True,
            'data': data,
            'count': len(data),
            '_v': 'clean-1',
            '_debug': {'service_ms': int(_dt), 'codes': len(uniq)}
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@monitor_bp.route('/bond-market-avg', methods=['GET'])
def get_bond_market_avg():
    """获取债券大盘均值分时数据（用于债券榜单批量分时图弹窗）
    
    Query Params:
        date: 日期 YYYYMMDD，默认今天
    
    Returns:
        { 'success': True, 'data': [{'time': '09:30:00', 'change_pct': 0.5}, ...] }
    """
    try:
        date = request.args.get('date')
        data = data_service.get_bond_market_avg(date)
        return jsonify({
            'success': True,
            'data': data,
            'count': len(data)
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


# ==================== 债券数据增强函数 ====================



# 【新增】时间查询缓存（5秒有效，避免重复查询）

_time_cache: Dict[str, tuple] = {}

_TIME_CACHE_TTL = 5  # 秒



def _get_cached_time(date: str, asset_type: str) -> Optional[str]:

    """获取缓存的时间（带TTL）"""

    key = f"{date}:{asset_type}"

    now = time.time()



    if key in _time_cache:

        cached_time, timestamp = _time_cache[key]

        if now - timestamp < _TIME_CACHE_TTL:

            return cached_time



    return None



def _set_cached_time(date: str, asset_type: str, time_str: str):

    """设置缓存的时间"""

    key = f"{date}:{asset_type}"

    _time_cache[key] = (time_str, time.time())





def _get_latest_sssj_time(date: str, asset_type: str = 'bond') -> str:

    """

    获取最新的实时数据时间，Redis优先，MySQL回退（带缓存优化）



    Args:

        date: 日期 YYYYMMDD

        asset_type: 'bond' 或 'stock'



    Returns:

        最新时间 HH:MM:SS，如果没有数据返回 None

    """

    # 【优化】先查缓存

    cached = _get_cached_time(date, asset_type)

    if cached:

        return cached



    try:

        from gs2026.utils import redis_util



        # 1. Redis timestamps list

        table_prefix = 'monitor_zq_sssj' if asset_type == 'bond' else 'monitor_gp_sssj'

        ts_key = f"{table_prefix}_{date}:timestamps"



        client = redis_util._get_redis_client()

        latest_ts = client.lindex(ts_key, 0)



        if latest_ts:

            result = latest_ts.decode('utf-8') if isinstance(latest_ts, bytes) else latest_ts

            _set_cached_time(date, asset_type, result)  # 【优化】缓存结果

            return result



        # 2. MySQL回退：收盘后Redis过期时从MySQL获取最后时间

        try:

            from sqlalchemy import text as sa_text

            engine = _get_shared_engine()  # 【P2优化】使用共享引擎

            table_name = f"{table_prefix}_{date}"

            with engine.connect() as conn:

                r = conn.execute(sa_text(f"SELECT MAX(`time`) FROM {table_name}"))

                row = r.fetchone()

                if row and row[0]:

                    result = str(row[0])

                    _set_cached_time(date, asset_type, result)  # 【优化】缓存结果

                    return result

        except Exception as e2:

            print(f"MySQL获取最新时间失败: {e2}")



        return None

    except Exception as e:

        print(f"获取最新实时数据时间失败: {e}")

        return None





def _get_bond_change_pct_from_mysql(date: str, time_str: str, bond_codes: list) -> dict:

    """从MySQL批量查询债券涨跌幅和价格"""

    try:

        from sqlalchemy import create_engine, text

        from ..config import Config



        engine = create_engine(Config.MYSQL_URI)

        table_name = f"monitor_zq_sssj_{date}"



        # 【容错修复】查询前检测表实际字段，只查存在的，避免"表缺列导致整条SQL崩溃"

        # 与股票路径保持一致的容错能力（债券表列数波动大28~38列，同样有建表时机隐患）

        existing_cols = _get_table_columns(table_name)

        want_cols = ['bond_code', 'change_pct', 'price', 'amount', 'volume', 'min1_change_pct', 'min1_amount', 'ext_indicators']

        safe_cols = [c for c in want_cols if not existing_cols or c in existing_cols]

        if 'bond_code' not in safe_cols:

            safe_cols = ['bond_code'] + safe_cols

        # 批量查询（使用IN语句）

        codes_str = ','.join([f"'{code}'" for code in bond_codes])

        sql = text(f"""

            SELECT {', '.join(safe_cols)}

            FROM {table_name}

            WHERE time = :time_str AND bond_code IN ({codes_str})

        """)



        with engine.connect() as conn:

            df = pd.read_sql(sql, conn, params={'time_str': time_str})

            if not df.empty:

                df['bond_code'] = df['bond_code'].astype(str)

                result = df.set_index('bond_code')['change_pct'].to_dict()

                # 同时提取价格和金额

                if 'price' in df.columns:

                    price_map = df.set_index('bond_code')['price'].to_dict()

                    amount_map = {}

                    if 'amount' in df.columns:

                        amount_map = df.set_index('bond_code')['amount'].to_dict()
                    # 【新增】提取成交量
                    volume_map = df.set_index('bond_code')['volume'].to_dict() if 'volume' in df.columns else {}
                    min1_pct_map = df.set_index('bond_code')['min1_change_pct'].to_dict() if 'min1_change_pct' in df.columns else {}
                    min1_amt_map = df.set_index('bond_code')['min1_amount'].to_dict() if 'min1_amount' in df.columns else {}

                    # 【新增】提取ext_indicators
                    ext_indicators_map = df.set_index('bond_code')['ext_indicators'].to_dict() if 'ext_indicators' in df.columns else {}

                    for code in result:

                        result[code] = {'change_pct': result[code], 'price': price_map.get(code, '-'), 'amount': amount_map.get(code, 0), 'volume': volume_map.get(code, 0), 'min1_change_pct': min1_pct_map.get(code), 'min1_amount': min1_amt_map.get(code), 'ext_indicators': ext_indicators_map.get(code)}

                return result



        return {}



    except Exception as e:

        print(f"MySQL批量查询债券涨跌幅失败: {e}")

        return {}







def _mark_and_sort_realtime_attacks(bonds: list, date: str, time_str: str = None) -> list:

    """

    标记3秒时间区间内的实时上攻数据并排序



    排序逻辑：

    1. 3秒时间区间内的实时上攻数据优先（带"实"标记）

    2. 实时数据内部按上攻次数降序

    3. 非实时数据按上攻次数降序



    Args:

        bonds: 债券数据列表

        date: 日期 YYYYMMDD

        time_str: 时间 HH:MM:SS（可选）



    Returns:

        标记并排序后的债券数据列表

    """

    if not bonds:

        return bonds



    try:

        from gs2026.utils import redis_util

        from datetime import datetime, timedelta

        from gs2026.utils.mysql_util import MysqlTool

        import pandas as pd



        client = redis_util._get_redis_client()



        # 确定查询时间

        if time_str:

            query_time = time_str

        else:

            # 【修复】Redis优先，MySQL回退

            query_time = _get_latest_sssj_time(date, 'bond')

            if not query_time:

                for bond in bonds:

                    bond['is_realtime'] = False

                return sorted(bonds, key=lambda x: x.get('count', 0), reverse=True)



        # 解析查询时间为datetime

        query_dt = datetime.strptime(f"{date} {query_time}", "%Y%m%d %H:%M:%S")



        # 计算3秒时间区间（当前时间往前推3秒）

        start_time = (query_dt - timedelta(seconds=3)).strftime("%H:%M:%S")

        end_time = query_time



        # 【修复】从MySQL top30表查询3秒区间内的债券

        realtime_codes = set()



        try:

            # 构建表名

            table_name = f"monitor_zq_top30_{date}"



            # 查询3秒区间内的债券代码

            query = f"""

                SELECT DISTINCT code

                FROM {table_name}

                WHERE time >= '{start_time}' AND time <= '{end_time}'

            """



            mysql_tool = MysqlTool()

            with mysql_tool.engine.connect() as conn:

                df = pd.read_sql(query, conn)

                if not df.empty:

                    realtime_codes = set(df['code'].astype(str).tolist())

                    print(f"[DEBUG] 3秒区间({start_time}-{end_time})内实时上攻债券: {len(realtime_codes)} 个")



        except Exception as e:

            print(f"[DEBUG] 查询实时上攻数据失败: {e}")



        # 标记实时数据

        for bond in bonds:

            code = str(bond.get('code', ''))

            is_realtime = code in realtime_codes

            bond['is_realtime'] = is_realtime





        # 【修改】默认排序不再减去 tick 上涨，仅按上攻次数降序

        # tick 上涨通过背景色标记，不再优先排序

        bonds.sort(key=lambda x: -x.get('count', 0))



        return bonds



    except Exception as e:

        import traceback

        print(f"[ERROR] 标记实时上攻数据失败: {e}")

        traceback.print_exc()

        # 返回原始数据，全部标记为非实时

        for bond in bonds:

            bond['is_realtime'] = False

        return sorted(bonds, key=lambda x: x.get('count', 0), reverse=True)








def _time_to_seconds(t):

    """时间/timedelta转秒数"""

    if t is None:

        return 0

    if hasattr(t, 'total_seconds'):

        return int(t.total_seconds())

    s = str(t)

    parts = s.split(':')

    if len(parts) == 3:

        return int(parts[0])*3600 + int(parts[1])*60 + int(float(parts[2]))

    return 0



def _find_nearest_price(prices, signal_time, offset_min):

    """在sssj价格序列中找 signal_time + offset_min 最近的价格"""

    sig_sec = _time_to_seconds(signal_time)

    target_sec = sig_sec + offset_min * 60

    # 午休调整: 11:30(41400) ~ 13:00(46800)

    if 41400 < target_sec < 46800:

        target_sec = 46800 + (target_sec - 41400)

    best_price = None

    best_diff = 999999

    for ts, price in prices:

        diff = abs(ts - target_sec)

        if diff < best_diff and diff < 300:

            best_diff = diff

            best_price = price

    return best_price



def _find_close_price(prices):

    """取最后一条价格作为收盘价"""

    if not prices:

        return None

    return prices[-1][1]


def _find_peak_price(prices, signal_time):
    """找到信号时间之后的最高价格"""
    sig_sec = _time_to_seconds(signal_time)
    peak = None
    for sec, price in prices:
        if sec > sig_sec:
            if peak is None or price > peak:
                peak = price
    return peak


# 【修复】改为返回涨跌幅而非价格
def _find_nearest_change_pct(prices, signal_time, offset_min):
    """在sssj价格序列中找 signal_time + offset_min 最近的涨跌幅"""
    sig_sec = _time_to_seconds(signal_time)
    target_sec = sig_sec + offset_min * 60
    # 午休调整: 11:30(41400) ~ 13:00(46800)
    if 41400 < target_sec < 46800:
        target_sec = 46800 + (target_sec - 41400)
    best_change_pct = None
    best_diff = 999999
    for ts, price, change_pct in prices:
        diff = abs(ts - target_sec)
        if diff < best_diff and diff < 300:
            best_diff = diff
            best_change_pct = change_pct
    return best_change_pct


def _find_close_change_pct(prices):
    """取最后一条的涨跌幅作为收盘涨跌幅"""
    if not prices:
        return None
    # 返回最后一条的 change_pct
    return prices[-1][2] if len(prices[-1]) > 2 else None





@monitor_bp.route('/buy-points/generate-effects', methods=['POST'])

def generate_effects():

    """为指定日期的买点候选填充效果追踪数据（股票+债券）"""

    from sqlalchemy import text

    try:

        data = request.get_json(silent=True) or {}

        target_date = data.get('date', '')

        # 支持星级筛选

        levels = data.get('levels', [1, 2, 3])

        if not isinstance(levels, list):

            levels = [1, 2, 3]

        # 修复：如果levels为空，返回空结果
        if not levels:
            return jsonify(success=True, filled=0, skipped=0, details=[], stats={})

        if not target_date:

            return jsonify(success=False, message='缺少date参数'), 400



        if '-' in target_date:

            save_date = target_date

            date_compact = target_date.replace('-', '')

        else:

            date_compact = target_date

            save_date = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:8]}"



        engine = _get_shared_engine()

        filled = 0

        skipped = 0

        details = []



        # 自动检测并添加效果追踪字段（股票+债券）

        _ensure_effect_columns(engine)



        with engine.connect() as conn:

            # 1. 获取该日期所有买点候选（支持星级筛选）

            level_placeholders = ','.join([str(l) for l in levels])

            candidates = conn.execute(text(f"""

                SELECT record_id, stock_code, stock_name, stock_price, time, level,

                       bond_code, bond_price, stock_change_pct, bond_change_pct, star_color

                FROM buy_point_candidates WHERE date = :d AND level IN ({level_placeholders})

                ORDER BY time ASC

            """), {'d': save_date}).fetchall()



            if not candidates:

                return jsonify(success=True, filled=0, skipped=0, details=[], stats={})



            # 2. 提取所有股票代码和债券代码

            stock_codes = list(set(str(c[1]) for c in candidates if c[1]))

            bond_codes = list(set(str(c[6]) for c in candidates if c[6] and str(c[6]) != '-'))



            # 3. 批量获取股票分时价格（从 monitor_gp_sssj_{date}）

            stock_sssj = _batch_get_sssj_prices(conn, f"monitor_gp_sssj_{date_compact}", stock_codes, 'stock_code')



            # 4. 批量获取债券分时价格（从 monitor_zq_sssj_{date}）

            bond_sssj = _batch_get_sssj_prices(conn, f"monitor_zq_sssj_{date_compact}", bond_codes, 'bond_code')



            # 5. 逐条计算效果

            for c in candidates:

                record_id = c[0]

                stock_code = str(c[1])

                stock_name = c[2]

                stock_signal_price = float(c[3]) if c[3] else None

                signal_time = c[4]

                level = c[5]

                bond_code = str(c[6]) if c[6] else '-'

                bond_signal_price = float(c[7]) if c[7] else None

                # 命中涨跌幅（信号出现时的涨跌幅）

                signal_change_pct = float(c[8]) if c[8] is not None else None

                bond_signal_change_pct = float(c[9]) if c[9] is not None else None

                star_color = c[10] or 'yellow'



                # --- 股票效果 ---

                s5, s15, s30, sc, s_peak = None, None, None, None, None

                sp5, sp15, sp30, spc, sp_peak = None, None, None, None, None

                if stock_signal_price and stock_signal_price > 0 and signal_change_pct is not None:

                    stock_prices = stock_sssj.get(stock_code, [])

                    if not stock_prices:

                        print(f"[DEBUG] No sssj data for stock {stock_code} on {date_compact}")

                    else:

                        # 【修复】计算昨日收盘价，然后用价格计算绝对涨跌幅

                        # 昨日收盘价 = 信号价格 / (1 + 信号涨跌幅/100)

                        pre_close = stock_signal_price / (1 + signal_change_pct / 100)

                        

                        sp5 = _find_nearest_price(stock_prices, signal_time, 5)

                        sp15 = _find_nearest_price(stock_prices, signal_time, 15)

                        sp30 = _find_nearest_price(stock_prices, signal_time, 30)

                        spc = _find_close_price(stock_prices)

                        sp_peak = _find_peak_price(stock_prices, signal_time)

                        

                        # 计算绝对涨跌幅: (价格 - 昨日收盘) / 昨日收盘 * 100

                        def calc_abs_change(p):

                            return round((p - pre_close) / pre_close * 100, 4) if p else None

                        

                        s5 = calc_abs_change(sp5)

                        s15 = calc_abs_change(sp15)

                        s30 = calc_abs_change(sp30)

                        sc = calc_abs_change(spc)

                        s_peak = calc_abs_change(sp_peak)

                        print(f"[DEBUG] Stock {stock_code} at {signal_time}: pre_close={pre_close:.2f}, s5={s5}, s15={s15}, s30={s30}, sc={sc}")



                # --- 债券效果 ---

                b5, b15, b30, bc, b_peak = None, None, None, None, None

                bp5, bp15, bp30, bpc, bp_peak = None, None, None, None, None

                if bond_code != '-' and bond_signal_price and bond_signal_price > 0 and bond_signal_change_pct is not None:

                    bond_prices = bond_sssj.get(bond_code, [])

                    if bond_prices:

                        # 【修复】计算昨日收盘价，然后用价格计算绝对涨跌幅

                        bond_pre_close = bond_signal_price / (1 + bond_signal_change_pct / 100)

                        

                        bp5 = _find_nearest_price(bond_prices, signal_time, 5)

                        bp15 = _find_nearest_price(bond_prices, signal_time, 15)

                        bp30 = _find_nearest_price(bond_prices, signal_time, 30)

                        bpc = _find_close_price(bond_prices)

                        bp_peak = _find_peak_price(bond_prices, signal_time)

                        

                        def calc_bond_abs_change(p):

                            return round((p - bond_pre_close) / bond_pre_close * 100, 4) if p else None

                        

                        b5 = calc_bond_abs_change(bp5)

                        b15 = calc_bond_abs_change(bp15)

                        b30 = calc_bond_abs_change(bp30)

                        bc = calc_bond_abs_change(bpc)

                        b_peak = calc_bond_abs_change(bp_peak)



                # 有任一效果数据才算filled

                if any(v is not None for v in [s5, s15, s30, sc, s_peak, b5, b15, b30, bc, b_peak]):

                    conn.execute(text("""

                        UPDATE buy_point_candidates SET

                            after_5m_price=:sp5, after_5m_change_pct=:s5,

                            after_15m_price=:sp15, after_15m_change_pct=:s15,

                            after_30m_price=:sp30, after_30m_change_pct=:s30,

                            after_close_price=:spc, after_close_change_pct=:sc,

                            after_peak_price=:sp_peak, after_peak_change_pct=:s_peak,

                            bond_after_5m_price=:bp5, bond_after_5m_change_pct=:b5,

                            bond_after_15m_price=:bp15, bond_after_15m_change_pct=:b15,

                            bond_after_30m_price=:bp30, bond_after_30m_change_pct=:b30,

                            bond_after_close_price=:bpc, bond_after_close_change_pct=:bc,

                            bond_after_peak_price=:bp_peak, bond_after_peak_change_pct=:b_peak

                        WHERE record_id=:rid

                    """), {'sp5':sp5,'s5':s5,'sp15':sp15,'s15':s15,

                           'sp30':sp30,'s30':s30,'spc':spc,'sc':sc,

                           'sp_peak':sp_peak,'s_peak':s_peak,

                           'bp5':bp5,'b5':b5,'bp15':bp15,'b15':b15,

                           'bp30':bp30,'b30':b30,'bpc':bpc,'bc':bc,

                           'bp_peak':bp_peak,'b_peak':b_peak,

                           'rid':record_id})

                    filled += 1

                else:

                    skipped += 1



                details.append({

                    'time': str(signal_time), 'code': stock_code, 'name': stock_name,

                    'bond_code': bond_code, 'level': level, 'star_color': star_color,

                    'stock_signal_price': stock_signal_price,

                    'stock_signal_change_pct': signal_change_pct,  # 命中涨跌幅

                    'stock_5m': s5, 'stock_15m': s15, 'stock_30m': s30, 'stock_close': sc, 'stock_peak': s_peak,

                    'bond_signal_price': bond_signal_price,

                    'bond_signal_change_pct': bond_signal_change_pct,  # 债券命中涨跌幅

                    'bond_5m': b5, 'bond_15m': b15, 'bond_30m': b30, 'bond_close': bc, 'bond_peak': b_peak

                })



            conn.commit()



        # 6. 分段统计（股票+债券分别统计）

        stats = {

            'stock': _calc_effect_stats(details, 'stock_'),

            'bond': _calc_effect_stats(details, 'bond_')

        }



        return jsonify(success=True, filled=filled, skipped=skipped,

                       details=details, stats=stats)

    except Exception as e:

        print(f"[generate-effects] {e}")

        import traceback; traceback.print_exc()

        return jsonify(success=False, message=str(e)), 500



def _batch_get_sssj_prices(conn, table_name: str, codes: list, code_column: str) -> dict:
    """批量从sssj表获取价格序列，返回 {code: [(seconds, price), ...]}"""
    from sqlalchemy import text
    result = {}
    if not codes:
        return result
    try:
        placeholders = ','.join([f"'{c}'" for c in codes])
        rows = conn.execute(text(f"""
            SELECT {code_column}, time, price FROM {table_name}
            WHERE {code_column} IN ({placeholders})
            ORDER BY {code_column}, time
        """)).fetchall()
        for row in rows:
            result.setdefault(str(row[0]), []).append(
                (_time_to_seconds(row[1]), float(row[2]))
            )
    except Exception as e:
        print(f"[EFFECT] 查询{table_name}失败: {e}")
    return result



def _calc_effect_stats(details: list, prefix: str) -> dict:

    """计算分段统计（prefix='stock_'或'bond_'）"""

    stats = {}

    for period, suffix in [('5m', '5m'), ('15m', '15m'), ('30m', '30m'), ('close', 'close'), ('peak', 'peak')]:

        key = f'{prefix}{suffix}'

        valid = [d[key] for d in details if d.get(key) is not None]

        stats[period] = {

            'total': len(valid),

            'success': sum(1 for v in valid if v > 0),

            'success_rate': round(sum(1 for v in valid if v > 0) / len(valid) * 100, 1) if valid else 0,

            'avg_return': round(sum(valid) / len(valid), 4) if valid else 0

        }

    return stats



def _ensure_effect_columns(engine):

    """自动检测并添加效果追踪字段（股票+债券共16个字段）"""

    from sqlalchemy import text

    all_columns = [

        # 股票效果字段

        ('after_5m_price', 'DECIMAL(10,2)'),

        ('after_5m_change_pct', 'DECIMAL(6,4)'),

        ('after_15m_price', 'DECIMAL(10,2)'),

        ('after_15m_change_pct', 'DECIMAL(6,4)'),

        ('after_30m_price', 'DECIMAL(10,2)'),

        ('after_30m_change_pct', 'DECIMAL(6,4)'),

        ('after_close_price', 'DECIMAL(10,2)'),

        ('after_close_change_pct', 'DECIMAL(6,4)'),
        ('after_peak_price', 'DECIMAL(10,3)'),
        ('after_peak_change_pct', 'DECIMAL(6,4)'),

        # 债券效果字段

        ('bond_after_5m_price', 'DECIMAL(10,3)'),

        ('bond_after_5m_change_pct', 'DECIMAL(6,4)'),

        ('bond_after_15m_price', 'DECIMAL(10,3)'),

        ('bond_after_15m_change_pct', 'DECIMAL(6,4)'),

        ('bond_after_30m_price', 'DECIMAL(10,3)'),

        ('bond_after_30m_change_pct', 'DECIMAL(6,4)'),

        ('bond_after_close_price', 'DECIMAL(10,3)'),

        ('bond_after_close_change_pct', 'DECIMAL(6,4)'),
        ('bond_after_peak_price', 'DECIMAL(10,3)'),
        ('bond_after_peak_change_pct', 'DECIMAL(6,4)'),

    ]

    try:

        with engine.connect() as conn:

            for col_name, col_type in all_columns:

                exists = conn.execute(text("""

                    SELECT COUNT(*) FROM information_schema.COLUMNS

                    WHERE TABLE_NAME = 'buy_point_candidates'

                    AND COLUMN_NAME = :col

                """), {'col': col_name}).scalar()

                if exists == 0:

                    print(f"[EFFECT] 添加字段: {col_name} {col_type}")

                    conn.execute(text(f"ALTER TABLE buy_point_candidates ADD COLUMN {col_name} {col_type} DEFAULT NULL"))

            conn.commit()

    except Exception as e:

        print(f"[EFFECT] 检测/添加字段失败: {e}")



        return jsonify(success=False, message=str(e)), 500



@monitor_bp.route('/buy-points/recent', methods=['GET'])
def get_recent_buy_points():
    """获取近期买点候选（去重：每只股票只取最新一条，附带命中次数）"""
    from sqlalchemy import text
    try:
        date = request.args.get('date', '')
        limit = int(request.args.get('limit', '20'))
        before = request.args.get('before', '')
        if limit > 50: limit = 50

        save_date = date if '-' in date else (f'{date[:4]}-{date[4:6]}-{date[6:8]}' if len(date) == 8 else '')
        if not save_date:
            now = datetime.now()
            save_date = f'{now.year}-{now.month:02d}-{now.day:02d}'

        engine = _get_shared_engine()

        with engine.connect() as conn:
            # 构建WHERE条件
            where_clause = "date = :d"
            params = {'d': save_date, 'l': limit}
            if before:
                where_clause += " AND time <= :before"
                params['before'] = before

            # 查询：每只股票最新一条 + 命中次数（仅2星及以上）
            sql = f"""
                WITH latest AS (
                    SELECT stock_code, stock_name, stock_price, stock_change_pct,
                           bond_code, bond_price, bond_change_pct,
                           level, time, condition_count, total_conditions, conditions, star_color,
                           ROW_NUMBER() OVER (PARTITION BY stock_code ORDER BY time DESC) as rn
                    FROM buy_point_candidates
                    WHERE {where_clause} AND level >= 2
                ),
                counts AS (
                    SELECT stock_code, COUNT(*) as hit_count
                    FROM buy_point_candidates
                    WHERE {where_clause} AND level >= 2
                    GROUP BY stock_code
                )
                SELECT l.*, c.hit_count
                FROM latest l
                JOIN counts c ON l.stock_code = c.stock_code
                WHERE l.rn = 1
                ORDER BY l.time DESC
                LIMIT :l
            """

            result = conn.execute(text(sql), params)
            rows = result.fetchall()

            if not rows:
                return jsonify(success=True, items=[])

            # 组装返回数据
            items = []
            for row in rows:
                items.append({
                    'stock_code': row[0],
                    'stock_name': row[1],
                    'stock_price': float(row[2]) if row[2] else None,
                    'stock_change_pct': float(row[3]) if row[3] else 0,
                    'bond_code': row[4] or '',
                    'bond_price': float(row[5]) if row[5] else None,
                    'bond_change_pct': float(row[6]) if row[6] else 0,
                    'level': row[7] or 1,
                    'time': str(row[8]) if row[8] else '',
                    'condition_count': row[9] or 0,
                    'total_conditions': row[10] or 0,
                    'conditions': row[11] or '[]',
                    'star_color': row[12] or 'yellow',
                    'hit_count': row[14] or 1
                })

            return jsonify(success=True, items=items)

    except Exception as e:
        print(f"[get_recent_buy_points] {e}")
        import traceback; traceback.print_exc()
        return jsonify(success=False, message=str(e)), 500




# ==================== 【买点候选回溯】 ====================

@monitor_bp.route('/buy-points/backtest/query-timepoints', methods=['POST'])
def query_backtest_timepoints():
    """查询日期范围内每天的时间点数量"""
    try:
        from gs2026.dashboard2.routes.backtest_worker import task_manager
        data = request.get_json(silent=True) or {}
        start_date = data.get('start_date', '')
        end_date = data.get('end_date', '')
        if not start_date or not end_date:
            return jsonify(success=False, message='缺少日期参数'), 400

        result = task_manager.query_timepoints(start_date, end_date)
        result['success'] = True
        return jsonify(result)
    except Exception as e:
        print(f'[backtest/query-timepoints] {e}')
        return jsonify(success=False, message=str(e)), 500


@monitor_bp.route('/buy-points/backtest', methods=['POST'])
def start_backtest():
    """启动买点候选回溯任务"""
    try:
        from gs2026.dashboard2.routes.backtest_worker import task_manager
        data = request.get_json(silent=True) or {}
        start_date = data.get('start_date', '')
        end_date = data.get('end_date', '')
        conditions = data.get('conditions', {})

        if not start_date or not end_date:
            return jsonify(success=False, message='缺少日期参数'), 400
        if not conditions:
            return jsonify(success=False, message='缺少条件参数'), 400

        task_id = task_manager.submit(start_date, end_date, conditions)
        task = task_manager.get_status(task_id)

        return jsonify({
            'success': True,
            'task_id': task_id,
            'message': f'回溯任务已启动',
            'total_points': task.total_points if task else 0
        })
    except Exception as e:
        print(f'[backtest/start] {e}')
        return jsonify(success=False, message=str(e)), 500


@monitor_bp.route('/buy-points/backtest/status', methods=['GET'])
def get_backtest_status():
    """获取回溯任务状态"""
    try:
        from gs2026.dashboard2.routes.backtest_worker import task_manager
        task_id = request.args.get('task_id', '')
        if not task_id:
            return jsonify(success=False, message='缺少task_id'), 400

        task = task_manager.get_status(task_id)
        if not task:
            return jsonify(success=False, message='任务不存在'), 404

        return jsonify({
            'success': True,
            'task_id': task.task_id,
            'status': task.status,
            'progress': round(task.progress, 4),
            'current_date': task.current_date,
            'current_time': task.current_time,
            'processed': task.processed_points,
            'total': task.total_points,
            'status_detail': getattr(task, 'status_detail', ''),
            'error': task.error,
            'result': {
                'total_candidates': task.total_candidates,
                'completed_at': task.completed_at
            } if task.status == 'completed' else None
        })
    except Exception as e:
        print(f'[backtest/status] {e}')
        return jsonify(success=False, message=str(e)), 500


# ==================== 【买点条件配置 API】 ====================
import json
import os

_BP_CONFIG_PATH = os.path.join(os.path.dirname(__file__), '..', 'config', 'bp_conditions.json')
_BP_CONFIG_CACHE = None

def _load_bp_config():
    """加载买点条件配置"""
    global _BP_CONFIG_CACHE
    if _BP_CONFIG_CACHE is not None:
        return _BP_CONFIG_CACHE
    try:
        with open(_BP_CONFIG_PATH, 'r', encoding='utf-8') as f:
            _BP_CONFIG_CACHE = json.load(f)
        return _BP_CONFIG_CACHE
    except Exception as e:
        print(f"[MONITOR] 加载条件配置失败: {e}")
        return {'conditions': []}

@monitor_bp.route('/api/bp_conditions', methods=['GET'])
def get_bp_conditions():
    """获取买点条件配置（供前端加载）"""
    config = _load_bp_config()
    return jsonify(config)


# ====== 债券量化回测 ======

# ====== 实时量化选债 ======

def _get_current_sssj(date=None, time=None):
    """获取指定时间点的全量sssj数据（共享引擎直查MySQL）
    
    Args:
        date: 日期 YYYYMMDD
        time: 时间点 HHMMSS，为None时取最新
    """
    from sqlalchemy import text as sa_text
    engine = _get_shared_engine()
    if not date:
        date = datetime.now().strftime('%Y%m%d')
    table = f"monitor_zq_sssj_{date}"
    try:
        with engine.connect() as conn:
            if time:
                # 获取指定时间点数据
                df = pd.read_sql(
                    sa_text(f"SELECT * FROM {table} WHERE time = :t"),
                    conn, params={'t': time}
                )
            else:
                # 获取最新时间点
                row = conn.execute(sa_text(f"SELECT MAX(time) FROM {table}")).fetchone()
                if not row or not row[0]:
                    return None
                latest_time = str(row[0])
                df = pd.read_sql(
                    sa_text(f"SELECT * FROM {table} WHERE time = :t"),
                    conn, params={'t': latest_time}
                )
        return df
    except Exception as e:
        print(f"[quant-screen] _get_current_sssj error: {e}")
        return None


@monitor_bp.route('/quant-screen', methods=['POST'])
def quant_screen():
    """实时量化选债：对当前tick数据应用MySQL中勾选的方案(is_active=1)"""
    import pandas as pd
    from sqlalchemy import text
    from gs2026.dashboard2.services.quant_screen_core import (
        apply_scheme_conditions,
        save_quant_screen_hits,
        get_bond_hit_sequence
    )
    
    # 从请求获取日期
    data = request.get_json() or {}
    
    # 从MySQL加载在用方案(is_active=1且use_realtime=1)
    try:
        engine = _get_shared_engine()
        sql = text("""
            SELECT scheme_name, conditions_json, stop_loss_pct, take_profit_pct, 
                   max_hold_time, price_offset, offset_mode
            FROM quant_screen_schemes 
            WHERE is_active = 1 AND use_realtime = 1
        """)
        with engine.connect() as conn:
            result = conn.execute(sql)
            schemes = []
            for row in result:
                import json
                schemes.append({
                    'name': row.scheme_name,
                    'conditions': json.loads(row.conditions_json) if row.conditions_json else [],
                    'stop_loss': float(row.stop_loss_pct) if row.stop_loss_pct else 3.0,
                    'take_profit': float(row.take_profit_pct) if row.take_profit_pct else 5.0,
                    'max_hold_time': row.max_hold_time,
                    'price_offset': float(row.price_offset) if row.price_offset else 0.0,
                    'offset_mode': row.offset_mode or 'fixed'
                })
    except Exception as e:
        print(f"[quant-screen] 加载方案失败: {e}")
        return jsonify({'success': False, 'error': f'加载方案失败: {e}'}), 500
    
    if not schemes:
        return jsonify({'success': True, 'matches': [], 'stats': {}, 'time': '', 'schemes': [], 'message': '没有在用方案'})

    # 获取指定时间点的tick数据（支持时间轴回放）
    date = data.get('date') or datetime.now().strftime('%Y%m%d')
    time = data.get('time')  # 可选：时间点 HHMMSS，为空则取最新
    df = _get_current_sssj(date, time)
    if df is None or df.empty:
        return jsonify({'success': True, 'matches': [], 'stats': {}, 'time': time or ''})

    current_time = str(df['time'].iloc[0]) if 'time' in df.columns else (time or '')

    # 使用统一筛选引擎
    matches, stats = apply_scheme_conditions(df, schemes)
    
    # 保存命中记录到数据库（使用统一保存逻辑）
    try:
        save_quant_screen_hits(date, current_time, matches, schemes, df, engine)
    except Exception as e:
        print(f"[quant-screen] 保存命中记录失败: {e}")
        # 不影响返回结果

    # 为每个匹配添加该债券当天的命中序号
    try:
        for match in matches:
            bond_code = match['bond_code']
            match['hit_seq_today'] = get_bond_hit_sequence(bond_code, date, current_time, engine)
    except Exception as e:
        print(f"[quant-screen] 计算命中序号失败: {e}")
        for match in matches:
            match['hit_seq_today'] = 1

    return jsonify({
        'success': True,
        'time': current_time,
        'matches': matches,
        'stats': stats,
        'schemes': schemes,  # 返回使用的方案供前端显示
    })


def _save_quant_screen_hits(trade_date, tick_time, matches, schemes, df):
    """保存量化选债命中记录到数据库"""
    from sqlalchemy import text
    
    if not matches:
        return
    
    # 转换tick_time格式: "10:16:57" -> "101657"
    if ':' in str(tick_time):
        tick_time = tick_time.replace(':', '')
    
    engine = _get_shared_engine()
    
    # 构建方案参数字典
    scheme_params = {}
    for scheme in schemes:
        name = scheme.get('name', '')
        scheme_params[name] = {
            'stop_loss_pct': scheme.get('stop_loss', 0),
            'take_profit_pct': scheme.get('take_profit', 0),
            'max_hold_time': scheme.get('max_hold_time'),
            'price_offset': scheme.get('price_offset', 0.0),
            'offset_mode': scheme.get('offset_mode', 'fixed'),
        }
    
    # 获取当前tick数据用于查找完整信息
    tick_data = {}
    if df is not None and not df.empty:
        for _, row in df.iterrows():
            code = row.get('bond_code', '')
            if code:
                tick_data[code] = row
    
    with engine.connect() as conn:
        for match in matches:
            bond_code = match.get('bond_code', '')
            scheme_names = match.get('scheme_names', [])
            
            for scheme_name in scheme_names:
                params = scheme_params.get(scheme_name, {})
                
                # 获取该债券在当前tick的数据
                row = tick_data.get(bond_code, {})
                signal_price = match.get('price', 0)
                
                # 应用价格偏移计算实际入场价
                price_offset = params.get('price_offset', 0.0)
                offset_mode = params.get('offset_mode', 'fixed')
                if offset_mode == 'percent':
                    entry_price = signal_price * (1 + price_offset / 100)
                else:
                    entry_price = signal_price + price_offset
                
                # 计算止损止盈价格（基于实际入场价）
                stop_loss_pct = params.get('stop_loss_pct', 0)
                take_profit_pct = params.get('take_profit_pct', 0)
                stop_loss_price = entry_price * (1 - stop_loss_pct / 100) if stop_loss_pct else None
                take_profit_price = entry_price * (1 + take_profit_pct / 100) if take_profit_pct else None
                
                sql = text("""
                    INSERT INTO quant_screen_hits (
                        trade_date, tick_time, scheme_name, bond_code, bond_name,
                        entry_price, entry_change_pct, entry_amount,
                        stop_loss_pct, take_profit_pct, stop_loss_price, take_profit_price, max_hold_time,
                        current_price, current_return_pct, signal_status,
                        is_locked
                    ) VALUES (
                        :trade_date, :tick_time, :scheme_name, :bond_code, :bond_name,
                        :entry_price, :entry_change_pct, :entry_amount,
                        :stop_loss_pct, :take_profit_pct, :stop_loss_price, :take_profit_price, :max_hold_time,
                        :current_price, :current_return_pct, :signal_status,
                        :is_locked
                    )
                    ON DUPLICATE KEY UPDATE
                        current_price = VALUES(current_price),
                        current_return_pct = VALUES(current_return_pct),
                        updated_at = CURRENT_TIMESTAMP
                """)
                
                conn.execute(sql, {
                    'trade_date': trade_date,
                    'tick_time': tick_time,
                    'scheme_name': scheme_name,
                    'bond_code': bond_code,
                    'bond_name': match.get('bond_name', ''),
                    'entry_price': entry_price,
                    'entry_change_pct': match.get('change_pct', 0),
                    'entry_amount': match.get('amount', 0),
                    'stop_loss_pct': stop_loss_pct,
                    'take_profit_pct': take_profit_pct,
                    'stop_loss_price': stop_loss_price,
                    'take_profit_price': take_profit_price,
                    'max_hold_time': params.get('max_hold_time'),
                    'current_price': entry_price,
                    'current_return_pct': 0,
                    'signal_status': 'entry',
                    'is_locked': 0
                })
        
        conn.commit()
        import logging
        logger = logging.getLogger(__name__)
        logger.info(f"[quant-screen] 保存了 {len(matches)} 条命中记录")


@monitor_bp.route('/quant-screen/live', methods=['GET'])
def get_quant_screen_live():
    """获取量化选债实时快照（从Redis读取，<1ms）"""
    import json
    from gs2026.utils import redis_util

    date = request.args.get('date') or datetime.now().strftime('%Y%m%d')
    redis_key = f"quant_screen_live:{date}"

    try:
        data = redis_util._get_redis_client().get(redis_key)
        if data:
            return jsonify({'success': True, **json.loads(data)})
        else:
            return jsonify({'success': True, 'time': '', 'matches': [], 'stats': {}, 'message': '暂无数据'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@monitor_bp.route('/quant-screen/hits', methods=['GET'])
def get_quant_screen_hits():
    """查询量化选债历史命中记录"""
    from sqlalchemy import text
    
    date = request.args.get('date', datetime.now().strftime('%Y%m%d'))
    scheme = request.args.get('scheme')  # 可选：筛选特定方案
    limit = request.args.get('limit', 100, type=int)
    after_id = request.args.get('after_id', type=int)  # 增量刷新：只返回id > after_id的记录
    time_str = request.args.get('time')  # 可选：筛选该时间点之前的记录（HH:MM:SS）
    
    try:
        engine = _get_shared_engine()
        
        # 构建查询条件
        where_clauses = ['trade_date = :date']
        params = {'date': date, 'limit': limit}
        
        if scheme:
            where_clauses.append('scheme_name = :scheme')
            params['scheme'] = scheme
        
        if after_id:
            where_clauses.append('id > :after_id')
            params['after_id'] = after_id
        
        # 【修复】支持按时间过滤：展示该时间点之前的所有历史数据
        if time_str:
            # tick_time 是 varchar(6) 格式如 "100509"，直接字符串比较即可
            where_clauses.append('tick_time <= :time')
            params['time'] = time_str.replace(':', '')
        
        sql = text(f"""
            SELECT * FROM quant_screen_hits 
            WHERE {' AND '.join(where_clauses)}
            ORDER BY id DESC
            LIMIT :limit
        """)
        
        with engine.connect() as conn:
            df = pd.read_sql(sql, conn, params=params)
        
        if df.empty:
            return jsonify({'success': True, 'hits': [], 'count': 0, 'last_id': after_id or 0})
        
        # 替换NaN为None，避免JSON序列化错误
        df = df.replace({float('nan'): None, float('inf'): None, float('-inf'): None})
        
        # 转换数据
        hits = df.to_dict('records')
        
        # 格式化时间
        for hit in hits:
            if 'tick_time' in hit:
                hit['tick_time'] = str(hit['tick_time'])
            if 'created_at' in hit:
                hit['created_at'] = str(hit['created_at'])
            if 'locked_at' in hit and hit['locked_at']:
                hit['locked_at'] = str(hit['locked_at'])
        
        # 动态计算current_price和current_return_pct（仅非锁定记录）
        try:
            active_codes = list(set(
                h['bond_code'] for h in hits 
                if not h.get('is_locked') and h.get('signal_status') == 'entry'
            ))
            if active_codes:
                # 从最新tick数据获取当前价格
                sssj_table = f"monitor_zq_sssj_{date}"
                price_sql = text(f"""
                    SELECT bond_code, price FROM {sssj_table}
                    WHERE time = (SELECT MAX(time) FROM {sssj_table})
                      AND bond_code IN :codes
                """)
                with engine.connect() as conn2:
                    price_result = conn2.execute(price_sql, {'codes': tuple(active_codes)})
                    price_map = {row[0]: float(row[1]) for row in price_result}
                
                for hit in hits:
                    if not hit.get('is_locked') and hit.get('signal_status') == 'entry':
                        code = hit.get('bond_code', '')
                        if code in price_map:
                            hit['current_price'] = round(price_map[code], 3)
                            entry_p = float(hit.get('entry_price') or 0)
                            if entry_p > 0:
                                hit['current_return_pct'] = round(
                                    (price_map[code] - entry_p) / entry_p * 100, 2
                                )
        except Exception as e:
            print(f"[quant-screen/hits] 计算当前价格失败: {e}")
        
        # 动态计算hit_seq_today（按bond_code分组，按tick_time正序递增）
        from collections import defaultdict
        bond_seq = defaultdict(int)
        sorted_hits = sorted(hits, key=lambda x: x.get('tick_time', ''))
        for hit in sorted_hits:
            bond_seq[hit.get('bond_code', '')] += 1
            hit['hit_seq_today'] = bond_seq[hit.get('bond_code', '')]
        
        # 获取最新id
        last_id = max([h.get('id', 0) for h in hits]) if hits else (after_id or 0)
        
        return jsonify({
            'success': True,
            'hits': hits,
            'count': len(hits),
            'date': date,
            'last_id': last_id
        })
        
    except Exception as e:
        print(f"[quant-screen/hits] 查询失败: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@monitor_bp.route('/backtest/bond/fields', methods=['GET'])
def get_backtest_bond_fields():
    """获取回测可用字段列表"""
    from gs2026.dashboard2.services.backtest_bond import BACKTEST_FIELDS
    return jsonify({'success': True, 'fields': BACKTEST_FIELDS})


@monitor_bp.route('/backtest/bond', methods=['POST'])
def run_backtest_bond():
    """执行债券量化回测（支持单日/区间/时间线模式）"""
    from gs2026.dashboard2.services.backtest_bond import (
        run_bond_backtest, run_bond_backtest_timeline, run_bond_backtest_range
    )
    from gs2026.dashboard2.services.backtest_cache import BacktestCache
    from gs2026.utils import redis_util
    
    try:
        data = request.get_json()
        if not data:
            return jsonify({'success': False, 'error': '请求体为空'}), 400
        
        # 是否跳过缓存（pop出来不影响hash计算）
        skip_cache = data.pop('skip_cache', False)
        
        # 初始化缓存（使用现有redis连接）
        try:
            redis_client = redis_util._get_redis_client()
            cache = BacktestCache(redis_client, _get_shared_engine())
        except Exception as e:
            print(f"[Backtest] Cache init failed: {e}, will run without cache")
            cache = None
        
        # 检查缓存
        if cache and not skip_cache:
            cached_result = cache.get(data)
            if cached_result:
                return jsonify({
                    'success': True,
                    'cached': True,
                    'cache_hash': cached_result['meta']['hash'],
                    'summary': cached_result['result']['summary'],
                    'trades': cached_result['result']['trades'],
                    'elapsed_seconds': 0
                })
        
        # 【计时开始】
        t_start = time.time()
        
        # 执行回测
        engine = _get_shared_engine()
        
        # 判断是单日还是区间
        date_start = data.get('date_start')
        date_end = data.get('date_end')
        
        # 处理时间线模式参数
        timeline_mode = data.get('timeline_mode', False)
        if isinstance(timeline_mode, str):
            timeline_mode = timeline_mode.lower() == 'true'
        
        if date_start and date_end and date_start != date_end:
            # 区间回测
            import logging
            logging.getLogger(__name__).info(f"[Backtest] Range mode: {date_start} ~ {date_end}, timeline={timeline_mode}")
            summary, trades, daily_results = run_bond_backtest_range(
                engine=engine,
                date_start=date_start,
                date_end=date_end,
                conditions=data.get('conditions', []),
                tp_pct=float(data.get('take_profit_pct', 0.5)),
                sl_pct=float(data.get('stop_loss_pct', 0.3)),
                window_minutes=int(data.get('window_minutes', 5)),
                dedup=data.get('dedup', 'first_per_minute'),
                time_start=data.get('time_start', '09:30:00'),
                time_end=data.get('time_end', '15:00:00'),
                price_offset=float(data.get('price_offset', 0.0)),
                offset_mode=data.get('offset_mode', 'fixed'),
                timeline_mode=timeline_mode,
                initial_capital=float(data.get('initial_capital', 1000000)),
                return_calc_method=data.get('return_calc_method', 'compound'),
                fill_timeout_seconds=int(data.get('fill_timeout_seconds', 0))
            )
        else:
            # 单日回测（原有逻辑）
            date = data.get('date') or date_start or date_end
            import logging
            logging.getLogger(__name__).info(f"[Backtest] Single day mode: {date}, timeline={timeline_mode}")
            
            if timeline_mode:
                summary, trades = run_bond_backtest_timeline(
                    engine=engine,
                    date=date,
                    conditions=data.get('conditions', []),
                    tp_pct=float(data.get('take_profit_pct', 0.5)),
                    sl_pct=float(data.get('stop_loss_pct', 0.3)),
                    window_minutes=int(data.get('window_minutes', 5)),
                    dedup=data.get('dedup', 'first_per_minute'),
                    time_start=data.get('time_start', '09:30:00'),
                    time_end=data.get('time_end', '15:00:00'),
                    price_offset=float(data.get('price_offset', 0.0)),
                    offset_mode=data.get('offset_mode', 'fixed'),
                    initial_capital=float(data.get('initial_capital', 1000000)),
                    groups=data.get('groups', []),
                    fill_timeout_seconds=int(data.get('fill_timeout_seconds', 0)),
                )
            else:
                summary, trades = run_bond_backtest(
                    engine=engine,
                    date=date,
                    conditions=data.get('conditions', []),
                    tp_pct=float(data.get('take_profit_pct', 0.5)),
                    sl_pct=float(data.get('stop_loss_pct', 0.3)),
                    window_minutes=int(data.get('window_minutes', 5)),
                    dedup=data.get('dedup', 'first_per_minute'),
                    time_start=data.get('time_start', '09:30:00'),
                    time_end=data.get('time_end', '15:00:00'),
                    price_offset=float(data.get('price_offset', 0.0)),
                    offset_mode=data.get('offset_mode', 'fixed'),
                    return_calc_method=data.get('return_calc_method', 'compound'),
                    groups=data.get('groups', []),
                    fill_timeout_seconds=int(data.get('fill_timeout_seconds', 0)),
                )
            
            daily_results = None
        
        # 写入缓存
        result = {
            'summary': summary,
            'trades': trades,
            'daily_results': daily_results
        }
        hash_key = None
        if cache:
            try:
                hash_key = cache.set(data, result)
            except Exception as e:
                print(f"[Backtest] Cache write failed: {e}")
        
        # 【计时结束】
        elapsed_seconds = round(time.time() - t_start, 2)
        
        return jsonify({
            'success': True,
            'cached': False,
            'cache_hash': hash_key,
            'summary': summary,
            'trades': trades,
            'elapsed_seconds': elapsed_seconds
        })
        
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@monitor_bp.route('/backtest/history', methods=['GET'])
def get_backtest_history():
    """获取回测历史记录"""
    from gs2026.dashboard2.services.backtest_cache import BacktestCache
    from gs2026.utils import redis_util
    
    try:
        redis_client = redis_util._get_redis_client()
        cache = BacktestCache(redis_client, _get_shared_engine())
        history = cache.get_history()
        return jsonify({'success': True, 'history': history})
    except Exception as e:
        print(f"[BacktestHistory] Error: {e}")
        return jsonify({'success': True, 'history': []})  # 出错返回空列表，不影响功能


@monitor_bp.route('/backtest/history/<hash_key>', methods=['GET'])
def get_backtest_by_hash(hash_key):
    """通过hash获取缓存的回测结果"""
    from gs2026.dashboard2.services.backtest_cache import BacktestCache
    from gs2026.utils import redis_util
    
    try:
        redis_client = redis_util._get_redis_client()
        cache = BacktestCache(redis_client, _get_shared_engine())
        cached = cache.get_by_hash(hash_key)
        
        if not cached:
            return jsonify({'success': False, 'error': '缓存已过期或不存在'}), 404
        
        return jsonify({
            'success': True,
            'from_cache': True,
            'result': cached  # 返回完整数据包括 meta 和 result
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@monitor_bp.route('/backtest/history/<hash_key>', methods=['DELETE'])
def delete_backtest_history(hash_key):
    """删除历史记录"""
    from gs2026.dashboard2.services.backtest_cache import BacktestCache
    from gs2026.utils import redis_util
    
    try:
        redis_client = redis_util._get_redis_client()
        cache = BacktestCache(redis_client, _get_shared_engine())
        success = cache.delete_history(hash_key)
        if success:
            return jsonify({'success': True})
        return jsonify({'success': False, 'error': '记录不存在'}), 404
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@monitor_bp.route('/backtest/history/<hash_key>', methods=['PATCH'])
def update_backtest_history(hash_key):
    """更新备注/排除标记"""
    from gs2026.dashboard2.services.backtest_cache import BacktestCache
    from gs2026.utils import redis_util
    
    try:
        data = request.get_json()
        note = data.get('note')
        is_excluded = data.get('is_excluded')
        
        redis_client = redis_util._get_redis_client()
        cache = BacktestCache(redis_client, _get_shared_engine())
        success = cache.update_history_note(hash_key, note, is_excluded)
        if success:
            return jsonify({'success': True})
        return jsonify({'success': False, 'error': '更新失败'}), 400
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@monitor_bp.route('/trade-dates', methods=['GET'])
def get_trade_dates_api():
    """获取区间内的交易日"""
    from gs2026.dashboard2.services.backtest_bond import get_trade_dates
    
    try:
        date_start = request.args.get('start')
        date_end = request.args.get('end')
        
        print(f"[TradeDates] Request: start={date_start}, end={date_end}")
        
        if not date_start or not date_end:
            return jsonify({'success': False, 'error': '缺少start或end参数'}), 400
        
        engine = _get_shared_engine()
        dates = get_trade_dates(engine, date_start, date_end)
        
        print(f"[TradeDates] Result: {len(dates)} dates, first={dates[0] if dates else None}, last={dates[-1] if dates else None}")
        
        return jsonify({
            'success': True,
            'count': len(dates),
            'dates': dates
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ==================== 量化选债方案管理API ====================

@monitor_bp.route('/quant-schemes', methods=['GET'])
def get_quant_schemes():
    """获取方案列表"""
    from sqlalchemy import text
    
    active_only = request.args.get('active_only', '0') == '1'
    scene = request.args.get('scene')  # backtest, realtime, replay
    
    try:
        engine = _get_shared_engine()
        
        # 构建查询
        where_clauses = ['1=1']
        params = {}
        
        if active_only:
            where_clauses.append('is_active = 1')
        
        if scene:
            scene_map = {
                'backtest': 'use_backtest',
                'realtime': 'use_realtime',
                'replay': 'use_replay'
            }
            if scene in scene_map:
                where_clauses.append(f'{scene_map[scene]} = 1')
        
        sql = text(f"""
            SELECT id, scheme_name, scheme_desc, conditions_json,
                   stop_loss_pct, take_profit_pct, max_hold_time,
                   price_offset, offset_mode, return_calc_method, time_start, time_end,
                   is_active, use_backtest, use_realtime, use_replay,
                   created_at, updated_at
            FROM quant_screen_schemes
            WHERE {' AND '.join(where_clauses)}
            ORDER BY updated_at DESC
        """)
        
        with engine.connect() as conn:
            df = pd.read_sql(sql, conn, params=params)
        
        if df.empty:
            return jsonify({'success': True, 'schemes': []})
        
        # 转换数据
        schemes = []
        for _, row in df.iterrows():
            try:
                conditions = json.loads(row['conditions_json']) if row['conditions_json'] else []
            except:
                conditions = []
            
            schemes.append({
                'id': int(row['id']),
                'scheme_name': row['scheme_name'],
                'scheme_desc': row['scheme_desc'] or '',
                'conditions': conditions,
                'stop_loss_pct': float(row['stop_loss_pct']) if pd.notna(row['stop_loss_pct']) else 3.0,
                'take_profit_pct': float(row['take_profit_pct']) if pd.notna(row['take_profit_pct']) else 5.0,
                'max_hold_time': int(row['max_hold_time']) if pd.notna(row['max_hold_time']) else 30,
                'price_offset': float(row['price_offset']) if pd.notna(row['price_offset']) else 0.0,
                'offset_mode': row['offset_mode'] or 'fixed',
                'return_calc_method': row['return_calc_method'] or 'compound',
                'time_start': row['time_start'] or '09:30',
                'time_end': row['time_end'] or '15:00',
                'is_active': int(row['is_active']),
                'use_backtest': int(row['use_backtest']),
                'use_realtime': int(row['use_realtime']),
                'use_replay': int(row['use_replay']),
                'created_at': str(row['created_at']) if pd.notna(row['created_at']) else '',
                'updated_at': str(row['updated_at']) if pd.notna(row['updated_at']) else ''
            })
        
        return jsonify({'success': True, 'schemes': schemes})
        
    except Exception as e:
        print(f"[quant-schemes] 查询失败: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@monitor_bp.route('/quant-schemes', methods=['POST'])
def save_quant_scheme():
    """保存方案（新增或覆盖）- 带重试机制处理锁等待超时"""
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError
    import time
    
    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'error': '请求体为空'}), 400
    
    scheme_name = data.get('scheme_name', '').strip()
    if not scheme_name:
        return jsonify({'success': False, 'error': '方案名称不能为空'}), 400
    
    # 重试配置
    max_retries = 3
    retry_delay = 0.5  # 秒
    
    for attempt in range(max_retries):
        try:
            engine = _get_shared_engine()
            
            conditions = data.get('conditions', [])
            conditions_json = json.dumps(conditions, ensure_ascii=False)
            
            sql = text("""
                INSERT INTO quant_screen_schemes 
                (scheme_name, scheme_desc, conditions_json, stop_loss_pct, take_profit_pct, max_hold_time,
                 price_offset, offset_mode, return_calc_method, time_start, time_end,
                 is_active, use_backtest, use_realtime, use_replay)
                VALUES 
                (:scheme_name, :scheme_desc, :conditions_json, :stop_loss_pct, :take_profit_pct, :max_hold_time,
                 :price_offset, :offset_mode, :return_calc_method, :time_start, :time_end,
                 :is_active, :use_backtest, :use_realtime, :use_replay)
                ON DUPLICATE KEY UPDATE
                    scheme_desc = VALUES(scheme_desc),
                    conditions_json = VALUES(conditions_json),
                    stop_loss_pct = VALUES(stop_loss_pct),
                    take_profit_pct = VALUES(take_profit_pct),
                    max_hold_time = VALUES(max_hold_time),
                    price_offset = VALUES(price_offset),
                    offset_mode = VALUES(offset_mode),
                    return_calc_method = VALUES(return_calc_method),
                    time_start = VALUES(time_start),
                    time_end = VALUES(time_end),
                    is_active = VALUES(is_active),
                    use_backtest = VALUES(use_backtest),
                    use_realtime = VALUES(use_realtime),
                    use_replay = VALUES(use_replay)
            """)
            
            with engine.connect() as conn:
                conn.execute(sql, {
                    'scheme_name': scheme_name,
                    'scheme_desc': data.get('scheme_desc', ''),
                    'conditions_json': conditions_json,
                    'stop_loss_pct': data.get('stop_loss_pct', 3.0),
                    'take_profit_pct': data.get('take_profit_pct', 5.0),
                    'max_hold_time': data.get('max_hold_time', 30),
                    'price_offset': data.get('price_offset', 0.0),
                    'offset_mode': data.get('offset_mode', 'fixed'),
                    'return_calc_method': data.get('return_calc_method', 'compound'),
                    'time_start': data.get('time_start', '09:30'),
                    'time_end': data.get('time_end', '15:00'),
                    'is_active': data.get('is_active', 1),
                    'use_backtest': data.get('use_backtest', 1),
                    'use_realtime': data.get('use_realtime', 1),
                    'use_replay': data.get('use_replay', 1)
                })
                conn.commit()
            
            return jsonify({'success': True, 'message': '方案保存成功'})
            
        except OperationalError as e:
            error_msg = str(e)
            if 'Lock wait timeout' in error_msg or '1205' in error_msg:
                if attempt < max_retries - 1:
                    print(f"[quant-schemes] 锁等待超时，第{attempt+1}次重试...")
                    time.sleep(retry_delay)
                    continue
                else:
                    print(f"[quant-schemes] 重试{max_retries}次后仍失败")
                    return jsonify({
                        'success': False, 
                        'error': '数据库繁忙，请稍后重试',
                        'detail': 'Lock wait timeout after retries'
                    }), 503
            else:
                # 其他OperationalError直接抛出
                raise
        except Exception as e:
            # 非OperationalError异常，跳出重试循环
            break
    
    # 处理其他异常
    print(f"[quant-schemes] 保存失败: {e}")
    import traceback
    traceback.print_exc()
    return jsonify({'success': False, 'error': str(e)}), 500


@monitor_bp.route('/quant-schemes/<int:scheme_id>/status', methods=['PUT'])
def update_scheme_status(scheme_id):
    """更新方案状态（在用/停用）"""
    from sqlalchemy import text
    
    data = request.get_json()
    is_active = data.get('is_active')
    
    if is_active not in [0, 1]:
        return jsonify({'success': False, 'error': 'is_active必须是0或1'}), 400
    
    try:
        engine = _get_shared_engine()
        
        sql = text("""
            UPDATE quant_screen_schemes 
            SET is_active = :is_active 
            WHERE id = :id
        """)
        
        with engine.connect() as conn:
            result = conn.execute(sql, {'is_active': is_active, 'id': scheme_id})
            conn.commit()
            
            if result.rowcount == 0:
                return jsonify({'success': False, 'error': '方案不存在'}), 404
        
        return jsonify({'success': True, 'message': '状态更新成功'})
        
    except Exception as e:
        print(f"[quant-schemes] 更新状态失败: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500




@monitor_bp.route('/current-filters', methods=['GET'])
def get_current_filters():
    """【新增】获取当前监控页面的过滤条件
    
    供 backtrace 页面同步使用，返回当前 monitor 的过滤配置
    """
    try:
        # 从请求参数中获取当前条件（前端传递）
        # 或者从 session / 缓存中读取
        stock_filters = {
            'bond_mode': request.args.get('stock_bond_mode', 'false').lower() == 'true',
            'topn_industry': int(request.args.get('stock_topn_industry', 0) or 0),
            'topn_industry_pct': int(request.args.get('stock_topn_industry_pct', 0) or 0),
            'topn_window': int(request.args.get('stock_topn_window', 0) or 0),
            'topn_count': int(request.args.get('stock_topn_count', 0) or 0),
            'topn_change_pct': int(request.args.get('stock_topn_change_pct', 0) or 0),
            'min1_amount_topn': int(request.args.get('stock_min1_amount_topn', 0) or 0),
        }
        
        # 区间条件
        stock_change_min = request.args.get('stock_change_min')
        stock_change_max = request.args.get('stock_change_max')
        if stock_change_min or stock_change_max:
            stock_filters['change_range'] = {
                'min': float(stock_change_min) if stock_change_min else None,
                'max': float(stock_change_max) if stock_change_max else None,
                'mode': request.args.get('stock_change_range_mode', 'ranking')
            }
        
        stock_min1_change_min = request.args.get('stock_min1_change_min')
        stock_min1_change_max = request.args.get('stock_min1_change_max')
        if stock_min1_change_min or stock_min1_change_max:
            stock_filters['min1_change_range'] = {
                'min': float(stock_min1_change_min) if stock_min1_change_min else None,
                'max': float(stock_min1_change_max) if stock_min1_change_max else None,
                'mode': request.args.get('stock_min1_change_range_mode', 'ranking')
            }
        
        bond_filters = {
            'green_list': request.args.get('bond_green_list', 'false').lower() == 'true',
            'topn_industry': int(request.args.get('bond_topn_industry', 0) or 0),
            'topn_industry_pct': int(request.args.get('bond_topn_industry_pct', 0) or 0),
            'topn_amount': int(request.args.get('bond_topn_amount', 0) or 0),
            'topn_window': int(request.args.get('bond_topn_window', 0) or 0),
            'topn_count': int(request.args.get('bond_topn_count', 0) or 0),
            'topn_change_pct': int(request.args.get('bond_topn_change_pct', 0) or 0),
            'min1_amount_topn': int(request.args.get('bond_min1_amount_topn', 0) or 0),
        }
        
        # 债券区间条件
        bond_change_min = request.args.get('bond_change_min')
        bond_change_max = request.args.get('bond_change_max')
        if bond_change_min or bond_change_max:
            bond_filters['change_range'] = {
                'min': float(bond_change_min) if bond_change_min else None,
                'max': float(bond_change_max) if bond_change_max else None,
                'mode': request.args.get('bond_change_range_mode', 'ranking')
            }
        
        bond_min1_change_min = request.args.get('bond_min1_change_min')
        bond_min1_change_max = request.args.get('bond_min1_change_max')
        if bond_min1_change_min or bond_min1_change_max:
            bond_filters['min1_change_range'] = {
                'min': float(bond_min1_change_min) if bond_min1_change_min else None,
                'max': float(bond_min1_change_max) if bond_min1_change_max else None,
                'mode': request.args.get('bond_min1_change_range_mode', 'ranking')
            }
        
        return jsonify({
            'code': 0,
            'message': 'success',
            'data': {
                'stock': stock_filters,
                'bond': bond_filters
            }
        })
        
    except Exception as e:
        print(f"[get_current_filters] 获取过滤条件失败: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({
            'code': -1,
            'message': str(e),
            'data': None
        }), 500


# ==================== 全债模式API ====================

@monitor_bp.route('/all-bond-ranking', methods=['GET'])
def get_all_bond_ranking():
    """
    获取全债模式数据（方案B：严格以sssj表为主）
    
    数据流：
    1. 从sssj表获取所有股票代码（主数据源，Redis优先，MySQL回退）
    2. 使用stock_bond_mapping缓存过滤：只保留有债券映射的股票
    3. 复用 _enrich_change_pct_and_main_net 补充涨跌幅/主力净额/派生字段
       （consecutive_attacks、main_net_count、max_cumulative_main_net、min1_change_pct、min1_amount）
    4. 复用 _enrich_stock_data 补充债券映射/行业/绿名单/window_count
    5. 从top30表聚合补充 count（上攻次数）和 stop_duration（停攻时长）
    6. 债券列表：从sssj表获取全部债券，同样复用债券enrich逻辑
    
    字段与股票上攻排行完全一致，确保前端展示同构。
    
    Query Args:
        time: 时间字符串 (可选)
        date: 日期 (可选，默认今天)
        limit: 限制条数 (可选，默认500)
    """
    try:
        from sqlalchemy import text
        import pandas as pd
        from gs2026.utils import redis_util
        
        date = request.args.get('date')
        time_str = request.args.get('time')
        limit = int(request.args.get('limit', 500))
        
        if not date:
            date = datetime.now().strftime('%Y%m%d')
        date = date.replace('-', '')
        
        if not time_str:
            time_str = _get_latest_sssj_time(date, 'stock') or datetime.now().strftime('%H:%M:%S')
        
        # ========== 1. 从sssj表获取所有股票（主数据源）==========
        stock_sssj_table = f"monitor_gp_sssj_{date}"
        stock_sssj_df = None
        
        # Redis优先
        redis_key = f"{stock_sssj_table}:{time_str}"
        try:
            stock_sssj_df = redis_util.load_dataframe_by_key(redis_key, use_compression=False)
        except Exception as e:
            print(f"[AllBond] Redis获取股票sssj失败: {e}")
        
        # MySQL回退：只查询 stock_code（其余字段由enrich函数补充）
        if stock_sssj_df is None or stock_sssj_df.empty:
            engine = _get_shared_engine()
            sql = text(f"SELECT stock_code FROM {stock_sssj_table} WHERE time = :time_str")
            with engine.connect() as conn:
                stock_sssj_df = pd.read_sql(sql, conn, params={'time_str': time_str})
            print(f"[AllBond] MySQL获取股票sssj: {len(stock_sssj_df)}条")
        else:
            print(f"[AllBond] Redis获取股票sssj: {len(stock_sssj_df)}条")
        
        # 提取股票代码（兼容 stock_code / code 两种列名）
        if stock_sssj_df is not None and not stock_sssj_df.empty:
            code_col = 'stock_code' if 'stock_code' in stock_sssj_df.columns else 'code'
            all_codes = [str(c).zfill(6) for c in stock_sssj_df[code_col].tolist()]
        else:
            all_codes = []
        
        # ========== 2. 使用映射缓存过滤：只保留有债券的股票 ==========
        cache = get_cache()
        mappings = cache.get_mappings_smart(all_codes)
        
        # 【健壮性】跨天场景：is_cache_valid()为False会导致smart降级到不存在的DB表
        # 若smart结果为空或全部bond_code为空，回退用latest_date直接读Redis缓存
        def _has_valid_bond(m):
            return any(v.get('bond_code') for v in m.values()) if m else False
        
        if not _has_valid_bond(mappings):
            latest_date = cache.get_latest_date()
            if latest_date:
                print(f"[AllBond] smart映射为空，回退用latest_date={latest_date}读取Redis")
                mappings = cache.get_mappings_batch(all_codes, date=latest_date)
        
        stocks = []
        for code in all_codes:
            mapping = mappings.get(code)
            if mapping and mapping.get('bond_code') and mapping.get('bond_code') != '-':
                # 只构建 code 基础字段，其余由enrich函数统一补充
                stocks.append({'code': code})
        
        print(f"[AllBond] 有债券映射的股票: {len(stocks)}条")
        
        # ========== 3. 复用enrich函数补充涨跌幅/主力净额/派生字段 ==========
        # 补充: change_pct, price, main_net_amount, cumulative_main_net,
        #       consecutive_attacks, main_net_count, max_cumulative_main_net, min1_change_pct, min1_amount
        stocks = _enrich_change_pct_and_main_net(stocks, date, time_str)
        
        # ========== 4. 复用enrich函数补充债券映射/行业/绿名单/window_count ==========
        # 补充: bond_code, bond_name, industry_name, is_green_bond, window_count
        stocks = _enrich_stock_data(stocks, date, time_str)
        
        # ========== 5. 从top30表聚合补充 count（上攻次数）和 name ==========
        # 复用 _get_ranking_fast 的聚合结果（count、name、stop_duration）
        try:
            attack_ranking = _get_ranking_fast('stock', date, time_str, limit=0, use_cache=False)
            attack_map = {item['code']: item for item in attack_ranking}
            for stock in stocks:
                code = stock['code']
                atk = attack_map.get(code) or attack_map.get(code.lstrip('0')) or attack_map.get(code.zfill(6))
                if atk:
                    stock['name'] = atk.get('name', stock.get('name', '-'))
                    stock['count'] = atk.get('count', 0)
                    stock['stop_duration_seconds'] = atk.get('stop_duration_seconds', 0)
                    stock['stop_duration_str'] = atk.get('stop_duration_str', '-')
                    stock['last_attack_time'] = atk.get('last_attack_time')
                    stock['has_attack'] = True
                else:
                    # 无上攻数据：count为0，停攻时长视为无穷大（None）
                    # 【业务】从未上攻过 ≠ 停攻0秒，应为None，避免"小于N秒"过滤误保留
                    stock.setdefault('name', mappings.get(code, {}).get('stock_name', '-'))
                    stock['count'] = 0
                    stock['stop_duration_seconds'] = None
                    stock['stop_duration_str'] = '-'
                    stock['has_attack'] = False
        except Exception as e:
            print(f"[AllBond] 补充上攻数据失败: {e}")
            for stock in stocks:
                stock.setdefault('count', 0)
                stock.setdefault('stop_duration_seconds', None)  # 无上攻=无穷大语义
                stock.setdefault('stop_duration_str', '-')
                stock.setdefault('name', '-')
        
        # 补充 industry 字段（前端列名为 industry，取 industry_name）
        for stock in stocks:
            if 'industry' not in stock or not stock.get('industry'):
                stock['industry'] = stock.get('industry_name', '-')
        
        # ========== 6. 红名单标记 ==========
        try:
            from gs2026.dashboard2.routes.red_list_cache import get_red_list
            red_list = get_red_list()
            for stock in stocks:
                stock['is_red'] = stock.get('code', '') in red_list
        except Exception:
            for stock in stocks:
                stock['is_red'] = False
        
        # ========== 7. 排序（按涨跌幅降序）并限制条数 ==========
        def _sort_key(s):
            v = s.get('change_pct')
            try:
                return float(v)
            except (ValueError, TypeError):
                return -999
        stocks.sort(key=_sort_key, reverse=True)
        if limit > 0:
            stocks = stocks[:limit]
        
        # ========== 8. 债券列表：从sssj表获取全部债券 ==========
        bonds = _get_all_bonds_from_sssj(date, time_str, limit)
        
        print(f"[AllBond] 最终返回: 股票{len(stocks)}条, 债券{len(bonds)}条")
        
        return jsonify({
            'success': True,
            'data': {
                'stocks': stocks,
                'bonds': bonds,
                'count': {
                    'stocks': len(stocks),
                    'bonds': len(bonds)
                }
            },
            'time': time_str
        })
        
    except Exception as e:
        import traceback
        print(f"[AllBond] API错误: {e}")
        print(traceback.format_exc())
        return jsonify({
            'success': False,
            'message': str(e),
            'data': {'stocks': [], 'bonds': []}
        }), 500


def _get_all_bonds_from_sssj(date, time_str, limit=500):
    """
    从债券sssj表获取全部债券数据（全债模式辅助函数）
    
    数据流：
    1. 从 monitor_zq_sssj 表获取全部债券（Redis优先，MySQL回退）
    2. 复用 _enrich_bond_data 补充行业/window_count
    3. 从 top30 表聚合补充 count（上攻次数）
    
    返回字段与债券上攻排行一致，确保前端展示同构。
    """
    from sqlalchemy import text
    import pandas as pd
    from gs2026.utils import redis_util
    
    bond_sssj_table = f"monitor_zq_sssj_{date}"
    bonds = []
    
    # 1. 获取债券sssj数据
    bond_df = None
    redis_key = f"{bond_sssj_table}:{time_str}"
    try:
        bond_df = redis_util.load_dataframe_by_key(redis_key, use_compression=False)
    except Exception:
        pass
    
    if bond_df is None or bond_df.empty:
        engine = _get_shared_engine()
        # 债券sssj表实际字段：无 main_net_amount（主力净额对债券不适用，前端默认隐藏）
        # 查询表中实际存在的字段：amount(成交额)、volume(成交量)、min1_*、ext_indicators(JSON派生指标)
        sql = text(f"""
            SELECT bond_code, bond_name, price, change_pct, amount, volume,
                   min1_change_pct, min1_amount, ext_indicators
            FROM {bond_sssj_table}
            WHERE time = :time_str
        """)
        with engine.connect() as conn:
            bond_df = pd.read_sql(sql, conn, params={'time_str': time_str})
    
    # 2. 构建债券基础数据
    if bond_df is not None and not bond_df.empty:
        code_col = 'bond_code' if 'bond_code' in bond_df.columns else 'code'
        name_col = 'bond_name' if 'bond_name' in bond_df.columns else 'name'
        for _, row in bond_df.iterrows():
            code = str(row[code_col])
            bonds.append({
                'code': code,
                'name': str(row[name_col]) if pd.notna(row.get(name_col)) else '-',
                'price': float(row['price']) if pd.notna(row.get('price')) else None,
                'change_pct': float(row['change_pct']) if pd.notna(row.get('change_pct')) else None,
                'amount': float(row['amount']) if pd.notna(row.get('amount')) else 0,
                'volume': float(row['volume']) if pd.notna(row.get('volume')) else 0,
                'min1_change_pct': float(row['min1_change_pct']) if pd.notna(row.get('min1_change_pct')) else None,
                'min1_amount': float(row['min1_amount']) if pd.notna(row.get('min1_amount')) else None,
                'ext_indicators': row['ext_indicators'] if pd.notna(row.get('ext_indicators')) else None,
                'main_net_amount': 0,  # 债券无主力净额，前端默认隐藏
                'count': 0,
                'stop_duration_seconds': None,  # 初始无上攻=无穷大，匹配上攻表后再更新
                'has_attack': False
            })
    
    # 3. 复用债券enrich补充行业信息
    try:
        bonds = _enrich_bond_data(bonds, date, time_str)
    except Exception as e:
        print(f"[AllBond] 债券enrich失败: {e}")
    
    # 4. 从top30表聚合补充上攻次数count
    try:
        bond_attack = _get_ranking_fast('bond', date, time_str, limit=0, use_cache=False)
        attack_map = {item['code']: item for item in bond_attack}
        for bond in bonds:
            atk = attack_map.get(bond['code'])
            if atk:
                bond['count'] = atk.get('count', 0)
                bond['stop_duration_seconds'] = atk.get('stop_duration_seconds', 0)
                bond['stop_duration_str'] = atk.get('stop_duration_str', '-')
                bond['last_attack_time'] = atk.get('last_attack_time')
                bond['has_attack'] = True
            else:
                # 无上攻数据：停攻时长视为无穷大（None）
                bond['count'] = 0
                bond['stop_duration_seconds'] = None
                bond['stop_duration_str'] = '-'
                bond['has_attack'] = False
    except Exception as e:
        print(f"[AllBond] 债券上攻数据补充失败: {e}")
    
    # 6. 绿名单标记（全债模式债券榜，按 buy_date 精确匹配当前日期）
    try:
        from gs2026.dashboard2.routes.green_bond_list_cache import get_green_set_for_date_v2
        green_set, green_status = get_green_set_for_date_v2(date)
        if green_status == 'error':
            print(f"[AllBond] 绿名单查询出错，跳过标记: date={date}")
            for bond in bonds:
                bond['is_green'] = False
                bond['green_status'] = 'error'
        else:
            for bond in bonds:
                bond['is_green'] = str(bond.get('code', '')) in green_set
                bond['green_status'] = green_status
    except Exception as e:
        print(f"[AllBond] 债券绿名单标记失败: {e}")
        for bond in bonds:
            bond['is_green'] = False
    
    # 6.5 通用名单标记（补充蓝名单等，绿名单已由上方标记，skip避免覆盖）
    #     新增颜色名单时零改动（注册执行器即可）
    try:
        from gs2026.dashboard2.services.bond_list_registry import BondListRegistry
        from datetime import datetime as _dt
        _list_date = _dt.strptime(date, '%Y%m%d').date()
        BondListRegistry.batch_mark_items(bonds, _list_date, code_key='code', skip_colors={'green'})
    except Exception as e:
        print(f"[AllBond] 债券通用名单标记失败: {e}")
        for bond in bonds:
            bond.setdefault('list_colors', [])
            bond.setdefault('list_color', 'none')
            bond.setdefault('list_weight', 0)
            bond.setdefault('is_blue', False)
    
    # 7. 排序（按涨跌幅降序）并限制条数
    def _sort_key(b):
        v = b.get('change_pct')
        try:
            return float(v)
        except (ValueError, TypeError):
            return -999
    bonds.sort(key=_sort_key, reverse=True)
    if limit > 0:
        bonds = bonds[:limit]
    
    return bonds
