"""
Dashboard2 — OKX 合约监控 API 路由

端点：
  GET  /api/okx/status          — 监控器运行状态
  GET  /api/okx/instruments     — 合约列表
  GET  /api/okx/tickers         — 最新 ticker 快照（支持过滤）
  GET  /api/okx/tickers/<inst>  — 单个合约最新 ticker
  GET  /api/okx/top_movers      — 涨跌幅排行（按 24h 或 1m）
  GET  /api/okx/alerts          — 最近异常告警
  GET  /api/okx/funding_rate    — 资金费率排行
  GET  /api/okx/oi_ranking      — 持仓量排行
  POST /api/okx/start           — 启动监控（通过调度器）
  POST /api/okx/stop            — 停止监控
"""
from flask import Blueprint, request, jsonify
from datetime import datetime, timedelta
import logging

logger = logging.getLogger('dashboard2.okx')

okx_bp = Blueprint('okx', __name__, url_prefix='/api/okx')


def _get_monitor():
    """从 app.config 获取监控器实例"""
    from flask import current_app
    return current_app.config.get('OKX_MONITOR')


def _json_ok(data, code=200):
    return jsonify({'code': code, 'message': 'success', 'data': data}), code


def _json_err(msg, code=400):
    return jsonify({'code': code, 'message': msg, 'data': None}), code


# ================================================================
# 监控器控制
# ================================================================

@okx_bp.route('/status', methods=['GET'])
def get_status():
    """监控器运行状态"""
    monitor = _get_monitor()
    if not monitor:
        return _json_err('OKX监控器未初始化', 503)

    status = monitor.get_status()
    return _json_ok(status)


@okx_bp.route('/start', methods=['POST'])
def start_monitor():
    """启动监控（通过调度任务执行）"""
    from flask import current_app
    sched = current_app.config.get('SCHEDULER', {})
    service = sched.get('service')
    if not service:
        return _json_err('调度中心未初始化', 503)

    result = service.start_task('monitor_okx_futures')
    return _json_ok(result) if result.get('success') else _json_err(result.get('error', 'failed'), 500)


@okx_bp.route('/stop', methods=['POST'])
def stop_monitor():
    """停止监控"""
    from flask import current_app
    sched = current_app.config.get('SCHEDULER', {})
    service = sched.get('service')
    if not service:
        return _json_err('调度中心未初始化', 503)

    result = service.stop_task('monitor_okx_futures')
    return _json_ok(result) if result.get('success') else _json_err(result.get('error', 'failed'), 500)


# ================================================================
# 合约列表
# ================================================================

@okx_bp.route('/instruments', methods=['GET'])
def list_instruments():
    """获取 OKX 全量合约列表

    查询参数：
      inst_type: SWAP/FUTURES/OPTION（默认全部衍生品）
      state:     live/suspend（默认 live）
    """
    try:
        from gs2026.monitor.okx.okx_client import fetch_all_derivatives, fetch_instruments
        from gs2026.monitor.okx.constants import InstType

        inst_type = request.args.get('inst_type', '').upper()
        state     = request.args.get('state', 'live')

        if inst_type and inst_type in ('SWAP', 'FUTURES', 'OPTION'):
            instruments = fetch_instruments(inst_type=inst_type)
        else:
            instruments = fetch_all_derivatives()

        # 过滤状态
        if state:
            instruments = [i for i in instruments if i.get('instState') == state]

        # 精简输出（去掉大字段）
        slim = []
        for i in instruments:
            slim.append({
                'instId':        i.get('instId'),
                'instType':      i.get('instType'),
                'uly':           i.get('uly'),
                'ctType':        i.get('ctType'),
                'settleCcy':     i.get('settleCcy'),
                'tickSz':        i.get('tickSz'),
                'lotSz':         i.get('lotSz'),
                'lever':         i.get('lever'),
                'instState':     i.get('instState'),
                'expTime':       i.get('expTime'),
                'vol24h':        i.get('vol24h'),
                'vol24h_quote':  i.get('vol24h_quote'),
                'oi':            i.get('oi'),
                'fundingRate':   i.get('fundingRate'),
                'markPx':        i.get('markPx'),
            })

        return _json_ok({'instruments': slim, 'total': len(slim)})

    except Exception as e:
        logger.error(f"Fetch instruments error: {e}")
        return _json_err(str(e), 500)


# ================================================================
# Ticker 查询
# ================================================================

@okx_bp.route('/tickers', methods=['GET'])
def list_tickers():
    """查询最新 ticker 快照

    查询参数：
      inst_type: SWAP/FUTURES/OPTION
      limit:     返回数量限制（默认 50，最大 200）
      order_by:  vol24h / open24h_pct / oi24h_pct
      desc:      true/false（降序/升序）
    """
    try:
        from sqlalchemy import create_engine, text
        from gs2026.monitor.okx.constants import MYSQL_URL
        from gs2026.monitor.okx.data_writer import get_today_tables

        engine   = create_engine(MYSQL_URL, pool_pre_ping=True)
        today    = datetime.now().strftime('%Y%m%d')
        tbl_name = f"okx_futures_tick_{today}"

        inst_type = request.args.get('inst_type', '')
        limit     = min(int(request.args.get('limit', 50)), 200)
        order_by  = request.args.get('order_by', 'volume_24h')
        desc      = request.args.get('desc', 'true').lower() == 'true'

        # 检查表是否存在
        from sqlalchemy import inspect
        insp = inspect(engine)
        if tbl_name not in insp.get_table_names():
            return _json_ok({'tickers': [], 'total': 0, 'note': '今日数据表不存在，监控器可能未启动'})

        # 获取最新快照（每个 inst_id 取最新一条）
        sql = f"""
            SELECT t1.* FROM {tbl_name} t1
            INNER JOIN (
                SELECT inst_id, MAX(ts) AS max_ts
                FROM {tbl_name}
                GROUP BY inst_id
            ) t2 ON t1.inst_id = t2.inst_id AND t1.ts = t2.max_ts
            WHERE 1=1
        """
        params = {}

        if inst_type:
            # 需要关联 okx_instrument 表过滤
            sql = f"""
                SELECT t1.* FROM {tbl_name} t1
                INNER JOIN (SELECT inst_id, MAX(ts) AS max_ts FROM {tbl_name} GROUP BY inst_id) t2
                    ON t1.inst_id = t2.inst_id AND t1.ts = t2.max_ts
                INNER JOIN okx_instrument inst ON t1.inst_id = inst.inst_id
                WHERE inst.inst_type = :inst_type
            """
            params['inst_type'] = inst_type

        # 排序
        order_col = {
            'vol24h': 'volume_24h',
            'open24h_pct': 'open_24h_pct',
            'oi24h_pct': 'oi_24h_pct',
        }.get(order_by, 'volume_24h')
        sql += f" ORDER BY {order_col} {'DESC' if desc else 'ASC'} LIMIT :limit"
        params['limit'] = limit

        with engine.connect() as conn:
            rows = conn.execute(text(sql), params).mappings().all()

        tickers = []
        for r in rows:
            tickers.append({
                'inst_id':         r['inst_id'],
                'last':            float(r['last'])         if r['last']         else None,
                'open_24h_pct':    float(r['open_24h_pct'])  if r['open_24h_pct'] else None,
                'high_24h':        float(r['high_24h'])      if r['high_24h']     else None,
                'low_24h':         float(r['low_24h'])       if r['low_24h']      else None,
                'volume_24h':      float(r['volume_24h'])    if r['volume_24h']   else None,
                'oi':              float(r['oi'])            if r['oi']           else None,
                'oi_24h_pct':      float(r['oi_24h_pct'])    if r['oi_24h_pct']   else None,
                'funding_rate':    float(r['funding_rate'])  if r['funding_rate'] else None,
                'mark_px':         float(r['mark_px'])       if r['mark_px']      else None,
                'updated_at':      r['ts'],
            })

        return _json_ok({'tickers': tickers, 'total': len(tickers)})

    except Exception as e:
        logger.error(f"Query tickers error: {e}")
        return _json_err(str(e), 500)


@okx_bp.route('/tickers/<inst_id>', methods=['GET'])
def get_ticker(inst_id: str):
    """单个合约最新 ticker"""
    try:
        from sqlalchemy import create_engine, text
        engine  = create_engine(MYSQL_URL, pool_pre_ping=True)
        today   = datetime.now().strftime('%Y%m%d')
        tbl     = f"okx_futures_tick_{today}"

        from sqlalchemy import inspect
        insp = inspect(engine)
        if tbl not in insp.get_table_names():
            return _json_err('今日数据表不存在', 404)

        with engine.connect() as conn:
            row = conn.execute(text(f"""
                SELECT * FROM {tbl}
                WHERE inst_id = :iid
                ORDER BY ts DESC LIMIT 1
            """), {'iid': inst_id}).mappings().first()

        if not row:
            return _json_err(f'No data for {inst_id}', 404)

        return _json_ok(dict(row))

    except Exception as e:
        return _json_err(str(e), 500)


# ================================================================
# 排行
# ================================================================

@okx_bp.route('/top_movers', methods=['GET'])
def top_movers():
    """涨跌幅排行

    查询参数：
      type:    gainers / losers（涨幅榜/跌幅榜）
      inst_type: SWAP/FUTURES
      limit:   数量（默认 20）
    """
    try:
        from sqlalchemy import create_engine, text
        engine  = create_engine(MYSQL_URL, pool_pre_ping=True)
        today   = datetime.now().strftime('%Y%m%d')
        tbl     = f"okx_futures_tick_{today}"

        mtype    = request.args.get('type', 'gainers')
        inst_type = request.args.get('inst_type', '')
        limit    = min(int(request.args.get('limit', 20)), 100)
        desc     = mtype == 'gainers'

        from sqlalchemy import inspect
        insp = inspect(engine)
        if tbl not in insp.get_table_names():
            return _json_ok({'movers': [], 'total': 0})

        sql = f"""
            SELECT t1.* FROM {tbl} t1
            INNER JOIN (SELECT inst_id, MAX(ts) AS max_ts FROM {tbl} GROUP BY inst_id) t2
                ON t1.inst_id = t2.inst_id AND t1.ts = t2.max_ts
        """
        params = {}

        if inst_type:
            sql += " INNER JOIN okx_instrument inst ON t1.inst_id = inst.inst_id WHERE inst.inst_type = :inst_type"
            params['inst_type'] = inst_type
        else:
            sql += " WHERE 1=1"

        sql += f" ORDER BY t1.open_24h_pct {'DESC' if desc else 'ASC'} LIMIT :limit"
        params['limit'] = limit

        with engine.connect() as conn:
            rows = conn.execute(text(sql), params).mappings().all()

        movers = [{
            'inst_id': r['inst_id'],
            'last':    float(r['last'])        if r['last']        else None,
            'open_24h_pct': float(r['open_24h_pct']) if r['open_24h_pct'] else None,
            'volume_24h':   float(r['volume_24h'])   if r['volume_24h']   else None,
            'high_24h':     float(r['high_24h'])     if r['high_24h']     else None,
            'low_24h':      float(r['low_24h'])      if r['low_24h']      else None,
        } for r in rows]

        return _json_ok({'movers': movers, 'total': len(movers), 'type': mtype})

    except Exception as e:
        return _json_err(str(e), 500)


@okx_bp.route('/alerts', methods=['GET'])
def list_alerts():
    """最近异常告警"""
    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(MYSQL_URL, pool_pre_ping=True)
        limit  = min(int(request.args.get('limit', 50)), 200)
        level  = request.args.get('level', '')

        sql = "SELECT * FROM okx_alert_log WHERE 1=1"
        params = {}
        if level:
            sql += " AND alert_level = :level"
            params['level'] = level
        sql += " ORDER BY alert_ts DESC LIMIT :limit"
        params['limit'] = limit

        with engine.connect() as conn:
            rows = conn.execute(text(sql), params).mappings().all()

        alerts = [{
            'id':          r['id'],
            'inst_id':     r['inst_id'],
            'alert_type':  r['alert_type'],
            'alert_level': r['alert_level'],
            'alert_ts':    r['alert_ts'].isoformat() if r['alert_ts'] else None,
            'payload':     json.loads(r['payload']) if r.get('payload') else None,
            'created_at':  r['created_at'].isoformat() if r['created_at'] else None,
        } for r in rows]

        return _json_ok({'alerts': alerts, 'total': len(alerts)})

    except Exception as e:
        return _json_ok({'alerts': [], 'total': 0, 'error': str(e)})


@okx_bp.route('/funding_rate', methods=['GET'])
def funding_ranking():
    """资金费率排行"""
    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(MYSQL_URL, pool_pre_ping=True)
        today  = datetime.now().strftime('%Y%m%d')
        tbl    = f"okx_funding_rate_{today}"
        limit  = min(int(request.args.get('limit', 20)), 100)

        from sqlalchemy import inspect
        insp = inspect(engine)
        if tbl not in insp.get_table_names():
            return _json_ok({'funding_rates': [], 'total': 0})

        with engine.connect() as conn:
            rows = conn.execute(text(f"""
                SELECT t1.* FROM {tbl} t1
                INNER JOIN (SELECT inst_id, MAX(funding_time) AS max_ft FROM {tbl} GROUP BY inst_id) t2
                    ON t1.inst_id = t2.inst_id AND t1.funding_time = t2.max_ft
                ORDER BY ABS(t1.funding_rate) DESC LIMIT :limit
            """), {'limit': limit}).mappings().all()

        rates = [{
            'inst_id':       r['inst_id'],
            'funding_rate':  float(r['funding_rate']) if r['funding_rate'] else None,
            'realized_rate': float(r['realized_rate']) if r.get('realized_rate') else None,
            'funding_time':  r['funding_time'],
        } for r in rows]

        return _json_ok({'funding_rates': rates, 'total': len(rates)})

    except Exception as e:
        return _json_err(str(e), 500)


@okx_bp.route('/oi_ranking', methods=['GET'])
def oi_ranking():
    """持仓量排行"""
    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(MYSQL_URL, pool_pre_ping=True)
        today  = datetime.now().strftime('%Y%m%d')
        tbl    = f"okx_futures_tick_{today}"
        limit  = min(int(request.args.get('limit', 20)), 100)

        from sqlalchemy import inspect
        insp = inspect(engine)
        if tbl not in insp.get_table_names():
            return _json_ok({'oi_ranking': [], 'total': 0})

        with engine.connect() as conn:
            rows = conn.execute(text(f"""
                SELECT t1.* FROM {tbl} t1
                INNER JOIN (SELECT inst_id, MAX(ts) AS max_ts FROM {tbl} GROUP BY inst_id) t2
                    ON t1.inst_id = t2.inst_id AND t1.ts = t2.max_ts
                WHERE t1.oi IS NOT NULL
                ORDER BY t1.oi DESC LIMIT :limit
            """), {'limit': limit}).mappings().all()

        ranking = [{
            'inst_id': r['inst_id'],
            'oi':      float(r['oi']) if r['oi'] else None,
            'last':    float(r['last']) if r['last'] else None,
            'oi_24h_pct': float(r['oi_24h_pct']) if r.get('oi_24h_pct') else None,
        } for r in rows]

        return _json_ok({'oi_ranking': ranking, 'total': len(ranking)})

    except Exception as e:
        return _json_err(str(e), 500)


# ================================================================
# 跨期套利检测
# ================================================================

@okx_bp.route('/spread_analysis', methods=['GET'])
def spread_analysis():
    """跨期价差分析（同品种不同到期日合约的价差）

    查询参数：
      uly: 标的，如 BTC-USDT（默认全部）
    """
    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(MYSQL_URL, pool_pre_ping=True)
        today  = datetime.now().strftime('%Y%m%d')
        tbl    = f"okx_futures_tick_{today}"
        uly    = request.args.get('uly', '')

        from sqlalchemy import inspect
        insp = inspect(engine)
        if tbl not in insp.get_table_names():
            return _json_ok({'spreads': [], 'total': 0})

        sql = f"""
            SELECT inst_id, last, oi FROM {tbl} t1
            INNER JOIN (SELECT inst_id, MAX(ts) AS max_ts FROM {tbl} GROUP BY inst_id) t2
                ON t1.inst_id = t2.inst_id AND t1.ts = t2.max_ts
            WHERE inst_id LIKE '%%-FUTURES%%'
        """
        params = {}
        if uly:
            sql += " AND inst_id LIKE :uly"
            params['uly'] = f"{uly}-%"

        with engine.connect() as conn:
            rows = conn.execute(text(sql), params).mappings().all()

        # 按 uly 分组，计算同品种不同到期日的价差
        from collections import defaultdict
        groups = defaultdict(list)
        for r in rows:
            # 提取 uly 部分: BTC-USDT-250328 → BTC-USDT
            parts = r['inst_id'].split('-')
            if len(parts) >= 2:
                key = f"{parts[0]}-{parts[1]}"
                groups[key].append(r)

        spreads = []
        for uly_key, contracts in groups.items():
            if len(contracts) < 2:
                continue
            contracts.sort(key=lambda x: x.get('last') or 0)
            low  = contracts[0]
            high = contracts[-1]
            spread_pct = ((float(high['last']) - float(low['last'])) / float(low['last']) * 100) if low['last'] else 0
            spreads.append({
                'uly':         uly_key,
                'low_inst':    low['inst_id'],
                'high_inst':   high['inst_id'],
                'low_price':   float(low['last'])   if low['last']   else None,
                'high_price':  float(high['last'])  if high['last']  else None,
                'spread_pct':  round(spread_pct, 4),
                'contracts':   len(contracts),
            })

        spreads.sort(key=lambda x: abs(x['spread_pct']), reverse=True)
        return _json_ok({'spreads': spreads[:30], 'total': len(spreads)})

    except Exception as e:
        return _json_err(str(e), 500)
