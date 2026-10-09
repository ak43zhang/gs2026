"""盘中异动 AI 分析进程

独立运行，每3秒轮询 stock_anomaly 表中 ai_status='pending' 的记录，
使用 DeepSeek 逐条分析，更新分析结果。

用法:
    python -m gs2026.analysis.worker.realtime.anomaly_analyzer
"""
import json
import signal
import time
import re
from datetime import datetime, date, time as dt_time
from typing import Optional

import pandas as pd
import redis
from loguru import logger
from sqlalchemy import create_engine, text

from gs2026.utils import config_util, string_util
from gs2026.utils.account_pool_util import DistributedAccountPool
from gs2026.analysis.worker.message.prompts import build_anomaly_prompt, build_correlation_prompt

# AI引擎配置：volcengine（火山方舟API）| deepseek（浏览器自动化）
AI_ENGINE = config_util.get_config('common.anomaly_ai_engine') or 'volcengine'

# 全局变量
_should_exit = False
MAX_RETRY_COUNT = 3  # 最大重试次数


def _call_ai(prompt: str, process_name: str = "anomaly_analyzer") -> Optional[str]:
    """统一AI调用入口，根据配置切换引擎

    支持的引擎：
      - volcengine: 火山方舟HTTP API（默认，稳定快速）
      - deepseek: DeepSeek浏览器自动化（备用）

    Args:
        prompt: AI分析的prompt文本
        process_name: 进程名（用于AI调用次数限制）
    """
    if AI_ENGINE == 'volcengine':
        from gs2026.analysis.worker.message.huoshanfangzhou.volcengine_client import volcengine_analysis
        return volcengine_analysis(prompt)
    else:
        from gs2026.analysis.worker.message.deepseek.proxy import ensure_proxy_daemon
        from gs2026.analysis.worker.message.deepseek.deepseek_analysis_event_driven import deepseek_analysis
        ensure_proxy_daemon()
        return deepseek_analysis(prompt, _headless=True, process_name=process_name)


def _signal_handler(signum, frame):
    """信号处理：收到SIGINT/SIGTERM时标记退出"""
    global _should_exit
    _should_exit = True
    logger.info("[异动分析] 收到退出信号，准备停止...")


def _get_engine():
    return config_util.get_engine()


def _get_redis():
    return redis.Redis(host='localhost', port=6379, decode_responses=True)


def _get_bk_gn_dicts(engine) -> tuple:
    """获取板块和概念字典字符串"""
    with engine.connect() as conn:
        bk_df = pd.read_sql("SELECT name FROM data_industry_code_ths", conn)
        gn_df = pd.read_sql("SELECT name FROM ths_gn_names_rq WHERE flag='1'", conn)
    bk_dic_str = ','.join(bk_df['name'].astype(str))
    gn_dic_str = ','.join(gn_df['name'].astype(str))
    return bk_dic_str, gn_dic_str


def _watchdog_thread(engine, check_interval=60):
    """守护线程：每60秒检查一次，超过30分钟的 processing/correlating 自动重置
    
    - processing 超时 → 重置为 pending（等待Phase 1重新分析）
    - correlating 超时 → 重置为 analyzed（等待Phase 2重新归类）
    
    【锁冲突修复】原方案直接用 UPDATE 扫全表，与 Phase 1 的行锁争抢导致 1205 超时。
    修复：先 SELECT ... FOR UPDATE SKIP LOCKED 取出超时记录 ID（跳过 Phase 1 正在处理的锁行），
    再按主键批量 UPDATE——两阶段无重叠，彻底消除锁竞争。
    """
    TIMEOUT_MINUTES = 30

    while not _should_exit:
        try:
            with engine.connect() as conn:
                # 第一步：找出超时记录 ID，SKIP LOCKED 跳过 Phase 1 正在处理的锁行
                select_sql = text("""
                    SELECT id FROM stock_anomaly 
                    WHERE ai_status IN ('processing', 'correlating')
                      AND ai_started_at < DATE_SUB(NOW(), INTERVAL :timeout MINUTE)
                    FOR UPDATE SKIP LOCKED
                """)
                result = conn.execute(select_sql, {'timeout': TIMEOUT_MINUTES})
                timeout_ids = [row[0] for row in result.fetchall()]

                if not timeout_ids:
                    conn.commit()  # 释放 SELECT 的 MVCC 快照
                    time.sleep(check_interval)
                    continue

                # 第二步：按主键批量更新（只碰我们选中的 ID，不与 Phase 1 争抢）
                update_sql = text("""
                    UPDATE stock_anomaly 
                    SET ai_status = CASE 
                            WHEN ai_status = 'processing' THEN 'pending'
                            WHEN ai_status = 'correlating' THEN 'analyzed'
                        END,
                        forecast_note = CONCAT(IFNULL(forecast_note,''), ' [超时重置]')
                    WHERE id IN :ids
                """)
                result = conn.execute(update_sql, {'ids': tuple(timeout_ids)})
                conn.commit()

                if result.rowcount > 0:
                    logger.warning(f"[守护线程] 重置 {result.rowcount} 条超时记录(>{TIMEOUT_MINUTES}分钟)")

        except Exception as e:
            if '1205' in str(e):
                logger.debug(f"[守护线程] 锁等待超时，下次重试")
            else:
                logger.error(f"[守护线程] 异常: {e}")

        time.sleep(check_interval)


def _query_pending(engine, limit: int = 1, target_date: str = None) -> list:
    """查询待分析的异动记录（按涨停时间排序，保证多进程全局顺序）"""
    if target_date is None:
        target_date = date.today().strftime('%Y-%m-%d')
    sql = text("""
        SELECT id, trading_date, stock_code, stock_name, anomaly_type, 
               anomaly_time, price, change_pct, continuous_zt,
               related_industries, related_concepts, pre_forecast_messages,
               retry_count
        FROM stock_anomaly 
        WHERE trading_date = :target_date
          AND ai_status = 'pending'
          AND stock_name NOT LIKE '%ST%'
        ORDER BY anomaly_time ASC, created_at ASC
        LIMIT :limit
    """)
    with engine.connect() as conn:
        result = conn.execute(sql, {'target_date': target_date, 'limit': limit})
        columns = list(result.keys())
        rows = result.fetchall()
    return [dict(zip(columns, row)) for row in rows]


def _update_result(engine, anomaly_id: int, analysis: dict):
    """更新分析结果（Phase 1完成，标记为analyzed，等待Phase 2归类）"""
    forecast_match = analysis.get('预判吻合度', 'none')
    forecast_note = analysis.get('预判吻合说明', '')
    
    sql = text("""
        UPDATE stock_anomaly 
        SET ai_analysis = :analysis,
            ai_status = 'analyzed',
            ai_completed_at = :completed_at,
            forecast_match = :match,
            forecast_note = :note
        WHERE id = :id
    """)
    with engine.connect() as conn:
        conn.execute(sql, {
            'analysis': json.dumps(analysis, ensure_ascii=False),
            'completed_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'match': forecast_match if forecast_match in ('exact', 'partial', 'none') else 'none',
            'note': forecast_note,
            'id': anomaly_id
        })
        conn.commit()


def _mark_processing(engine, anomaly_id: int):
    """标记为处理中"""
    sql = text("UPDATE stock_anomaly SET ai_status='processing', ai_started_at=:t WHERE id=:id AND ai_status='pending'")
    with engine.connect() as conn:
        result = conn.execute(sql, {'t': datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'id': anomaly_id})
        conn.commit()
        return result.rowcount > 0


MAX_RETRY_COUNT = 3  # 最大重试次数


def _mark_retry(engine, anomaly_id: int, error_msg: str, retry_count: int = 0):
    """分析失败时回退到 pending 状态（不再有 failed 状态）"""
    new_retry_count = retry_count + 1
    sql = text("""
        UPDATE stock_anomaly 
        SET ai_status='pending', 
            forecast_note=:note,
            retry_count=:retry_count
        WHERE id=:id
    """)
    with engine.connect() as conn:
        conn.execute(sql, {
            'note': f'分析失败(第{new_retry_count}次)，等待重试: {error_msg[:200]}',
            'retry_count': new_retry_count,
            'id': anomaly_id
        })
        conn.commit()
    logger.info(f"[异动分析] 回退pending(第{new_retry_count}次): id={anomaly_id}")


def _mark_failed(engine, anomaly_id: int, error_msg: str):
    """分析失败回退到 pending（不再有 failed 状态）"""
    sql = text("UPDATE stock_anomaly SET ai_status='pending', forecast_note=:note WHERE id=:id")
    with engine.connect() as conn:
        conn.execute(sql, {'note': f'分析异常，回退pending: {error_msg[:200]}', 'id': anomaly_id})
        conn.commit()
    logger.info(f"[异动分析] 回退pending: id={anomaly_id}")


def _parse_json_field(val):
    """解析JSON字段"""
    if val is None:
        return None
    if isinstance(val, (list, dict)):
        return val
    if isinstance(val, str):
        try:
            return json.loads(val)
        except (json.JSONDecodeError, ValueError):
            return None
    return None


# ==================== 增量关联分析辅助函数 ====================

def _get_today_all_zt(engine, trading_date: str, exclude_id: int = None) -> list:
    """获取当天所有涨停记录（含已分析和未分析），按涨停时间排序"""
    sql = """
        SELECT id, stock_code, stock_name, anomaly_type, anomaly_time,
               change_pct, continuous_zt, ai_status, ai_analysis, mainline_names
        FROM stock_anomaly
        WHERE trading_date = :date AND anomaly_type IN ('zt_hit', 'zt_break')
        ORDER BY anomaly_time ASC
    """
    with engine.connect() as conn:
        result = conn.execute(text(sql), {'date': trading_date})
        columns = list(result.keys())
        rows = result.fetchall()

    items = []
    for row in rows:
        item = dict(zip(columns, row))
        if exclude_id and item['id'] == exclude_id:
            continue
        items.append(item)
    return items


def _extract_reason_from_analysis(ai_analysis) -> str:
    """从 ai_analysis JSON 中提取异动原因关键词"""
    try:
        if not ai_analysis:
            return ''
        if isinstance(ai_analysis, str):
            analysis = json.loads(ai_analysis)
        else:
            analysis = ai_analysis
        reason = analysis.get('异动原因', '') or analysis.get('涨停原因', '')
        return reason[:60] if reason else ''
    except (json.JSONDecodeError, AttributeError, TypeError):
        return ''


def _build_full_stocks_summary(all_stocks: list) -> str:
    """构建全部涨停股票完整摘要（无数量限制）"""
    lines = []
    for i, s in enumerate(all_stocks, 1):
        code = s.get('stock_code', '')
        name = s.get('stock_name', '')
        atime = str(s.get('anomaly_time', ''))[:5]  # HH:MM
        ai_status = s.get('ai_status', '')

        if ai_status == 'done':
            # 已分析：完整摘要
            reason = _extract_reason_from_analysis(s.get('ai_analysis'))
            mainline_names = s.get('mainline_names')
            if isinstance(mainline_names, str):
                try:
                    mainline_names = json.loads(mainline_names)
                except (json.JSONDecodeError, ValueError):
                    mainline_names = []
            mainlines_str = ', '.join(mainline_names) if mainline_names else '无（独立个股）'
            lines.append(f"{i}. {atime} | {code} {name} | 原因：{reason or '未提取'} | 主线：{mainlines_str}")
        else:
            # 未分析：标注
            lines.append(f"{i}. {atime} | {code} {name} | ⚠️未分析")

    return '\n'.join(lines) if lines else '（今日无涨停股票）'


def _get_existing_mainlines(engine, trading_date: str) -> str:
    """获取当天已识别的活跃主线，格式化为文本"""
    sql = """
        SELECT mainline_name, mainline_reason, catalyst, 
               related_stocks, confidence, stock_count
        FROM stock_anomaly_mainline
        WHERE trading_date = :date AND status = 'active'
        ORDER BY confidence DESC
    """
    with engine.connect() as conn:
        result = conn.execute(text(sql), {'date': trading_date})
        columns = list(result.keys())
        rows = result.fetchall()

    if not rows:
        return '暂无已识别主线，请独立分析当前股票并判断是否可与之前股票形成新主线。'

    lines = []
    for row in rows:
        item = dict(zip(columns, row))
        name = item['mainline_name']
        reason = item.get('mainline_reason', '') or ''
        catalyst = item.get('catalyst', '') or ''
        confidence = item.get('confidence', 0)
        stock_count = item.get('stock_count', 0)

        # 解析成员
        related = item.get('related_stocks')
        if isinstance(related, str):
            try:
                related = json.loads(related)
            except (json.JSONDecodeError, ValueError):
                related = []
        members = ', '.join(f"{s.get('name','')}({s.get('role','')})" for s in (related or []))

        lines.append(
            f"主线：{name} | 置信度{confidence}% | {stock_count}只 | 催化：{catalyst or '未明确'}\n"
            f"  成员：{members}\n"
            f"  逻辑：{reason}"
        )

    return '\n\n'.join(lines)


def _update_mainlines(engine, anomaly_id: int, trading_date: str, anomaly_data: dict, mainline_results: list):
    """根据AI返回的主线归属结果，更新主线表和关联关系"""
    import hashlib

    mainline_names_list = []

    for ml in mainline_results:
        ml_type = ml.get('type', 'independent')
        ml_name = ml.get('mainline_name', '独立个股')
        ml_reason = ml.get('mainline_reason', '')
        ml_catalyst = ml.get('catalyst', '')
        ml_role = ml.get('role', '跟风')
        ml_evidence = ml.get('evidence', '')
        ml_confidence_delta = ml.get('confidence_delta', 15)

        if ml_type == 'independent':
            # 独立个股不写主线表
            mainline_names_list.append('独立个股')
            continue

        # 生成主线ID
        mainline_id = hashlib.md5(f"{ml_name}_{trading_date}".encode()).hexdigest()
        mainline_names_list.append(ml_name)

        # 当前股票信息
        stock_info = {
            'code': anomaly_data.get('stock_code', ''),
            'name': anomaly_data.get('stock_name', ''),
            'time': str(anomaly_data.get('anomaly_time', ''))[:5],
            'role': ml_role
        }

        with engine.connect() as conn:
            # 检查主线是否已存在
            existing = conn.execute(text(
                "SELECT id, related_stocks, confidence, stock_count FROM stock_anomaly_mainline "
                "WHERE trading_date = :date AND mainline_id = :ml_id"
            ), {'date': trading_date, 'ml_id': mainline_id}).fetchone()

            if existing:
                # 更新已有主线
                existing_dict = dict(zip(['id', 'related_stocks', 'confidence', 'stock_count'], existing))
                related = existing_dict.get('related_stocks')
                if isinstance(related, str):
                    try:
                        related = json.loads(related)
                    except (json.JSONDecodeError, ValueError):
                        related = []
                elif related is None:
                    related = []

                # 添加当前股票（避免重复）
                existing_codes = [s.get('code', '') for s in related]
                if stock_info['code'] not in existing_codes:
                    related.append(stock_info)

                new_count = len(related)
                # 置信度规则
                if new_count >= 5:
                    new_confidence = min(95, 85 + (new_count - 5) * 2)
                elif new_count == 4:
                    new_confidence = 75
                elif new_count == 3:
                    new_confidence = 60
                elif new_count == 2:
                    new_confidence = 40
                else:
                    new_confidence = 20

                conn.execute(text("""
                    UPDATE stock_anomaly_mainline 
                    SET related_stocks = :related, confidence = :conf, 
                        stock_count = :count, last_updated_time = CURTIME(),
                        mainline_reason = COALESCE(NULLIF(:reason, ''), mainline_reason),
                        catalyst = COALESCE(NULLIF(:catalyst, ''), catalyst)
                    WHERE trading_date = :date AND mainline_id = :ml_id
                """), {
                    'related': json.dumps(related, ensure_ascii=False),
                    'conf': new_confidence,
                    'count': new_count,
                    'reason': ml_reason,
                    'catalyst': ml_catalyst,
                    'date': trading_date,
                    'ml_id': mainline_id
                })
            else:
                # 创建新主线
                new_confidence = 40 if ml_type == 'new' else 20
                conn.execute(text("""
                    INSERT INTO stock_anomaly_mainline 
                    (trading_date, mainline_id, mainline_name, mainline_reason, catalyst,
                     related_stocks, confidence, stock_count, first_seen_time, last_updated_time, status)
                    VALUES (:date, :ml_id, :name, :reason, :catalyst,
                            :related, :conf, 1, CURTIME(), CURTIME(), 'active')
                """), {
                    'date': trading_date,
                    'ml_id': mainline_id,
                    'name': ml_name,
                    'reason': ml_reason,
                    'catalyst': ml_catalyst,
                    'related': json.dumps([stock_info], ensure_ascii=False),
                    'conf': new_confidence
                })

            # 写入关联关系
            conn.execute(text("""
                INSERT INTO stock_anomaly_mainline_rel 
                (anomaly_id, mainline_id, role, evidence, confidence_contribution)
                VALUES (:aid, :ml_id, :role, :evidence, :delta)
            """), {
                'aid': anomaly_id,
                'ml_id': mainline_id,
                'role': ml_role,
                'evidence': ml_evidence,
                'delta': ml_confidence_delta
            })

            conn.commit()

    # 更新 stock_anomaly 的 mainline_names 字段
    if mainline_names_list:
        with engine.connect() as conn:
            conn.execute(text("""
                UPDATE stock_anomaly SET mainline_names = :names WHERE id = :id
            """), {'names': json.dumps(mainline_names_list, ensure_ascii=False), 'id': anomaly_id})
            conn.commit()


def analyze_one(engine, anomaly: dict, bk_dic_str: str, gn_dic_str: str, redis_client) -> bool:
    """分析单条异动记录"""
    anomaly_id = anomaly['id']
    stock_code = anomaly['stock_code']
    trading_date = str(anomaly['trading_date'])

    # 分布式锁
    lock_key = f"anomaly_ai_lock:{stock_code}:{trading_date}"
    if not redis_client.set(lock_key, '1', nx=True, ex=900):
        return False  # 被其他进程锁定

    try:
        # 标记为处理中（乐观锁）
        if not _mark_processing(engine, anomaly_id):
            return False  # 已被其他进程处理

        # 构造 watchlist_info
        watchlist_info = None
        pre_messages = _parse_json_field(anomaly.get('pre_forecast_messages'))
        if pre_messages:
            industries = _parse_json_field(anomaly.get('related_industries')) or []
            concepts = _parse_json_field(anomaly.get('related_concepts')) or []
            watchlist_info = {
                'messages': pre_messages,
                'sectors': industries,
                'concepts': concepts,
                'direction': '利好'
            }

        # 构造 prompt
        anomaly_data = {
            'stock_code': stock_code,
            'stock_name': anomaly.get('stock_name', ''),
            'anomaly_type': anomaly.get('anomaly_type', 'zt_hit'),
            'anomaly_time': str(anomaly.get('anomaly_time', '')),
            'price': anomaly.get('price'),
            'change_pct': anomaly.get('change_pct'),
            'continuous_zt': anomaly.get('continuous_zt', 0),
        }
        prompt = build_anomaly_prompt(anomaly_data, watchlist_info, bk_dic_str, gn_dic_str)

        # 调用AI引擎分析
        logger.info(f"[异动分析] 开始分析: {stock_code} {anomaly.get('stock_name', '')} "
                   f"({anomaly.get('anomaly_type', '')} {anomaly.get('anomaly_time', '')}) "
                   f"重试次数={anomaly.get('retry_count', 0)} 引擎={AI_ENGINE}")
        
        response = _call_ai(prompt)
        
        if not response or response == '{}':
            _mark_retry(engine, anomaly_id, f'{AI_ENGINE}返回空响应', anomaly.get('retry_count', 0))
            return False

        # 清理AI返回的无用标记（[citation:N]、:ml-citation、【N†source】、```json等）
        from gs2026.utils.string_util import clean_ai_response
        response = clean_ai_response(response)

        # 移除 <think>...</think> 思考过程（火山方舟API的DeepSeek模型可能输出）
        response = re.sub(r'<think>[\s\S]*?</think>', '', response).strip()

        # 使用 repair_llm_json 修复格式问题（与火山方舟新闻分析一致）
        from gs2026.analysis.worker.message.huoshanfangzhou.volcengine_client import repair_llm_json
        response = repair_llm_json(response)

        # 解析 JSON 结果
        try:
            # 尝试直接解析
            analysis = json.loads(response)
        except json.JSONDecodeError:
            # 尝试提取 JSON 块
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                try:
                    analysis = json.loads(json_match.group())
                except json.JSONDecodeError:
                    _mark_retry(engine, anomaly_id, f'JSON解析失败: {response[:100]}', anomaly.get('retry_count', 0))
                    return False
            else:
                _mark_retry(engine, anomaly_id, f'未找到JSON: {response[:100]}', anomaly.get('retry_count', 0))
                return False

        # 防御性类型检查：AI可能多包一层[]
        if isinstance(analysis, list):
            if len(analysis) > 0 and isinstance(analysis[0], dict):
                analysis = analysis[0]
            else:
                _mark_retry(engine, anomaly_id, '解析结果为空列表', anomaly.get('retry_count', 0))
                return False
        if not isinstance(analysis, dict):
            _mark_retry(engine, anomaly_id, f'解析结果非字典: {type(analysis).__name__}', anomaly.get('retry_count', 0))
            return False

        # 更新结果（标记为 analyzed，等待 Phase 2 归类）
        _update_result(engine, anomaly_id, analysis)

        logger.info(f"[Phase1] 基础分析完成: {stock_code} {anomaly.get('stock_name', '')} "
                   f"forecast_match={analysis.get('预判吻合度', 'unknown')}")
        return True

    except Exception as e:
        logger.error(f"[异动分析] 异常: {stock_code} {e}")
        _mark_retry(engine, anomaly_id, str(e), anomaly.get('retry_count', 0))
        return False
    finally:
        try:
            redis_client.delete(lock_key)
        except Exception:
            pass


# ==================== 龙头识别优化：批量更新role辅助函数 ====================

def _get_mainline_all_stocks(engine, mainline_name: str, trading_date: str) -> list:
    """
    获取指定主线的所有股票
    """
    import hashlib
    mainline_id = hashlib.md5(f"{mainline_name}_{trading_date}".encode()).hexdigest()
    
    with engine.connect() as conn:
        result = conn.execute(text("""
            SELECT 
                a.id as anomaly_id,
                a.stock_code,
                a.stock_name,
                a.anomaly_time,
                a.continuous_zt,
                a.price,
                a.change_pct,
                r.role,
                r.evidence,
                r.confidence_contribution
            FROM stock_anomaly_mainline_rel r
            JOIN stock_anomaly a ON r.anomaly_id = a.id
            JOIN stock_anomaly_mainline m ON r.mainline_id = m.mainline_id
            WHERE m.mainline_id = :mainline_id
              AND a.trading_date = :date
            ORDER BY a.anomaly_time ASC
        """), {'mainline_id': mainline_id, 'date': trading_date})
        
        columns = list(result.keys())
        return [dict(zip(columns, row)) for row in result.fetchall()]


def _recalculate_roles_by_rule(engine, stocks: list, trading_date: str) -> list:
    """
    基于规则重新计算role（简化版）
    
    逻辑：
    1. 检查AI是否已定义龙头（龙头/权重龙头/板块中军/小盘情绪龙）
    2. 如果有AI龙头，不修改任何role
    3. 如果没有AI龙头，按时间分配role：
       - 第1只涨停 → 龙头
       - 第2-3只涨停 → 补涨
       - 第4只以后 → 跟风
    
    Args:
        engine: 数据库引擎（简化版未使用，保留参数兼容性）
        stocks: 主线股票列表
        trading_date: 交易日期（简化版未使用，保留参数兼容性）
        
    Returns:
        更新后的role列表
    """
    if not stocks:
        return []
    
    # 按时间排序
    sorted_stocks = sorted(stocks, key=lambda x: str(x['anomaly_time']))
    
    # 检查AI是否已定义龙头
    ai_leader_roles = ['龙头', '权重龙头', '板块中军', '小盘情绪龙']
    ai_leader = [s for s in sorted_stocks if s.get('role') in ai_leader_roles]
    has_ai_leader = len(ai_leader) > 0
    
    result = []
    
    if has_ai_leader:
        # 有AI定义的龙头，不修改任何role
        logger.info(f"[龙头识别] 主线已有AI定义的龙头{len(ai_leader)}只，保持原role不变")
        
        for stock in sorted_stocks:
            old_role = stock.get('role')
            result.append({
                'anomaly_id': stock['anomaly_id'],
                'stock_code': stock['stock_code'],
                'stock_name': stock['stock_name'],
                'old_role': old_role,
                'new_role': old_role,  # 保持不变
                'score': stock.get('confidence_contribution', 20) or 20,
                'reason': f'AI已定义龙头，保持原role: {old_role}'
            })
    else:
        # 没有AI定义的龙头，按时间分配role
        logger.info(f"[龙头识别] 主线无AI定义的龙头，按时间分配role")
        
        for i, stock in enumerate(sorted_stocks):
            old_role = stock.get('role')
            
            if i == 0:
                new_role = '龙头'
                reason = f'按时间第1只涨停，判定为龙头'
            elif i <= 2:
                new_role = '补涨'
                reason = f'按时间第{i+1}只涨停，判定为补涨'
            else:
                new_role = '跟风'
                reason = f'按时间第{i+1}只涨停，判定为跟风'
            
            # 连板数修正：2连板以上可从跟风提升为补涨
            continuous_zt = stock.get('continuous_zt', 0) or 0
            if continuous_zt >= 2 and new_role == '跟风':
                new_role = '补涨'
                reason += f'，{continuous_zt}连板提升为补涨'
            
            # 评分计算
            score = _calculate_leader_score(i, continuous_zt)
            
            result.append({
                'anomaly_id': stock['anomaly_id'],
                'stock_code': stock['stock_code'],
                'stock_name': stock['stock_name'],
                'old_role': old_role,
                'new_role': new_role,
                'score': score,
                'reason': reason
            })
    
    return result


def _calculate_leader_score(rank: int, continuous_zt: int) -> int:
    """计算龙头强度评分"""
    # 基础分
    base_score = max(100 - rank * 15, 20)  # 第1只100分，第2只85分...
    
    # 连板加分
    zt_bonus = continuous_zt * 10  # 每连板+10分
    
    return min(base_score + zt_bonus, 100)


def _batch_update_roles(engine, updated_roles: list, mainline_id: str):
    """
    批量更新股票的role
    """
    if not updated_roles:
        return
    
    with engine.connect() as conn:
        for role_info in updated_roles:
            # 更新role
            conn.execute(text("""
                UPDATE stock_anomaly_mainline_rel
                SET role = :role,
                    confidence_contribution = :score
                WHERE anomaly_id = :aid AND mainline_id = :mid
            """), {
                'aid': role_info['anomaly_id'],
                'mid': mainline_id,
                'role': role_info['new_role'],
                'score': role_info['score']
            })
        
        conn.commit()


def _update_mainlines_with_role_recalc(engine, anomaly_id: int, trading_date: str, 
                                       anomaly_data: dict, mainline_results: list):
    """
    改进版：更新主线时，批量重新计算该主线所有股票的role
    """
    import hashlib
    
    mainline_names_list = []
    
    for ml in mainline_results:
        ml_type = ml.get('type', 'independent')
        ml_name = ml.get('mainline_name', '独立个股')
        ml_reason = ml.get('mainline_reason', '')
        ml_catalyst = ml.get('catalyst', '')
        ml_role = ml.get('role', '跟风')
        ml_evidence = ml.get('evidence', '')
        ml_confidence_delta = ml.get('confidence_delta', 15)
        
        if ml_type == 'independent':
            mainline_names_list.append('独立个股')
            continue
        
        # 生成主线ID
        mainline_id = hashlib.md5(f"{ml_name}_{trading_date}".encode()).hexdigest()
        mainline_names_list.append(ml_name)
        
        # 当前股票信息
        stock_info = {
            'code': anomaly_data.get('stock_code', ''),
            'name': anomaly_data.get('stock_name', ''),
            'time': str(anomaly_data.get('anomaly_time', ''))[:5],
            'role': ml_role
        }
        
        with engine.connect() as conn:
            # 检查主线是否已存在
            existing = conn.execute(text(
                "SELECT id, related_stocks, confidence, stock_count FROM stock_anomaly_mainline "
                "WHERE trading_date = :date AND mainline_id = :ml_id"
            ), {'date': trading_date, 'ml_id': mainline_id}).fetchone()
            
            if existing:
                # 更新已有主线
                existing_dict = dict(zip(['id', 'related_stocks', 'confidence', 'stock_count'], existing))
                related = existing_dict.get('related_stocks')
                if isinstance(related, str):
                    try:
                        related = json.loads(related)
                    except (json.JSONDecodeError, ValueError):
                        related = []
                elif related is None:
                    related = []
                
                # 添加当前股票（避免重复）
                existing_codes = [s.get('code', '') for s in related]
                if stock_info['code'] not in existing_codes:
                    related.append(stock_info)
                
                new_count = len(related)
                # 置信度规则
                if new_count >= 5:
                    new_confidence = min(95, 85 + (new_count - 5) * 2)
                elif new_count == 4:
                    new_confidence = 75
                elif new_count == 3:
                    new_confidence = 60
                elif new_count == 2:
                    new_confidence = 40
                else:
                    new_confidence = 20
                
                conn.execute(text("""
                    UPDATE stock_anomaly_mainline 
                    SET related_stocks = :related, confidence = :conf, 
                        stock_count = :count, last_updated_time = CURTIME(),
                        mainline_reason = COALESCE(NULLIF(:reason, ''), mainline_reason),
                        catalyst = COALESCE(NULLIF(:catalyst, ''), catalyst)
                    WHERE trading_date = :date AND mainline_id = :ml_id
                """), {
                    'related': json.dumps(related, ensure_ascii=False),
                    'conf': new_confidence,
                    'count': new_count,
                    'reason': ml_reason,
                    'catalyst': ml_catalyst,
                    'date': trading_date,
                    'ml_id': mainline_id
                })
            else:
                # 创建新主线
                new_confidence = 40 if ml_type == 'new' else 20
                conn.execute(text("""
                    INSERT INTO stock_anomaly_mainline 
                    (trading_date, mainline_id, mainline_name, mainline_reason, catalyst,
                     related_stocks, confidence, stock_count, first_seen_time, last_updated_time, status)
                    VALUES (:date, :ml_id, :name, :reason, :catalyst,
                            :related, :conf, 1, CURTIME(), CURTIME(), 'active')
                """), {
                    'date': trading_date,
                    'ml_id': mainline_id,
                    'name': ml_name,
                    'reason': ml_reason,
                    'catalyst': ml_catalyst,
                    'related': json.dumps([stock_info], ensure_ascii=False),
                    'conf': new_confidence
                })
            
            # 写入关联关系
            conn.execute(text("""
                INSERT INTO stock_anomaly_mainline_rel 
                (anomaly_id, mainline_id, role, evidence, confidence_contribution)
                VALUES (:aid, :mid, :role, :evidence, :delta)
                ON DUPLICATE KEY UPDATE
                role = VALUES(role),
                evidence = VALUES(evidence),
                confidence_contribution = VALUES(confidence_contribution)
            """), {
                'aid': anomaly_id,
                'mid': mainline_id,
                'role': ml_role,
                'evidence': ml_evidence,
                'delta': ml_confidence_delta
            })
            
            conn.commit()
        
        # ===== 关键改进：批量重新计算该主线所有role =====
        # 获取该主线所有股票
        mainline_stocks = _get_mainline_all_stocks(engine, ml_name, trading_date)
        
        if len(mainline_stocks) >= 2:
            logger.info(f"[龙头识别] 主线 '{ml_name}' 有 {len(mainline_stocks)} 只股票，重新计算role...")
            
            # 基于规则重新计算role（传入engine和trading_date用于查询市值）
            updated_roles = _recalculate_roles_by_rule(engine, mainline_stocks, trading_date)
            
            # 批量更新
            _batch_update_roles(engine, updated_roles, mainline_id)
            
            # 记录变化
            changed = [r for r in updated_roles if r['old_role'] != r['new_role']]
            if changed:
                logger.info(f"[龙头识别] 更新 {len(changed)} 只股票的role: "
                           f"{[(c['stock_code'], c['old_role'], c['new_role']) for c in changed]}")
    
    # 更新 stock_anomaly 的 mainline_names 字段
    if mainline_names_list:
        with engine.connect() as conn:
            conn.execute(text("""
                UPDATE stock_anomaly SET mainline_names = :names WHERE id = :id
            """), {'names': json.dumps(mainline_names_list, ensure_ascii=False), 'id': anomaly_id})
            conn.commit()


# ═══════════════════════════════════════════════════════
# 主线综合分析（里程碑触发）
# ═══════════════════════════════════════════════════════

def _calc_market_stage(stock_count: int, confidence: int, last_join_minutes_ago: int = 0) -> str:
    """根据规则计算主线当前阶段（无AI成本）"""
    if stock_count <= 2 and confidence < 50:
        return '发酵期'
    elif stock_count <= 4 and confidence < 80:
        return '扩散期'
    elif last_join_minutes_ago <= 20:
        return '高潮期'
    else:
        return '分歧期'


def _should_synthesize(new_count: int, current_synthesis_level) -> str:
    """判断是否达到合成里程碑
    
    Returns:
        'formation' / 'confirmed' / None
    """
    if new_count >= 2 and current_synthesis_level is None:
        return 'formation'
    elif new_count >= 5 and current_synthesis_level == 'formation':
        return 'confirmed'
    return None


def _build_development_entry(stock_name: str, role: str, evidence: str,
                              stock_count: int, confidence: int,
                              current_time_str: str, synthesis_level_trigger: str = None) -> list:
    """生成动态追踪条目（模板化，无AI）"""
    evidence_brief = (evidence[:30] + '...') if evidence and len(evidence) > 30 else (evidence or '')
    
    entries = [{"time": current_time_str, "text": f"{stock_name}加入（{role}），{evidence_brief}"}]
    
    if synthesis_level_trigger == 'formation':
        entries.append({"time": current_time_str, "text": "【主线形成】2只成员，开始追踪"})
    elif synthesis_level_trigger == 'confirmed':
        entries.append({"time": current_time_str, "text": f"【主线确认】{stock_count}只成员，置信度{confidence}%"})
    
    return entries


def _get_mainline_stocks_info(engine, trading_date: str, mainline_name: str) -> list:
    """获取主线所有成员股票的详细信息（用于合成prompt）"""
    sql = text("""
        SELECT sa.stock_code, sa.stock_name, sa.anomaly_time, sa.ai_analysis
        FROM stock_anomaly sa
        WHERE sa.trading_date = :date
          AND sa.ai_status = 'done'
          AND sa.mainline_names LIKE :pattern
        ORDER BY sa.anomaly_time ASC
    """)
    pattern = f'%{mainline_name}%'
    
    with engine.connect() as conn:
        result = conn.execute(sql, {'date': trading_date, 'pattern': pattern})
        columns = list(result.keys())
        rows = result.fetchall()
    
    stocks_info = []
    for row in rows:
        item = dict(zip(columns, row))
        ai_analysis = item.get('ai_analysis')
        if isinstance(ai_analysis, str):
            try:
                ai_analysis = json.loads(ai_analysis)
            except (json.JSONDecodeError, ValueError):
                ai_analysis = {}
        elif ai_analysis is None:
            ai_analysis = {}
        
        # 从主线归属中提取该主线对应的 role 和 evidence
        role = '跟风'
        evidence = ''
        mainline_attrs = ai_analysis.get('主线归属', [])
        if isinstance(mainline_attrs, list):
            for ml in mainline_attrs:
                if ml.get('mainline_name') == mainline_name:
                    role = ml.get('role', '跟风')
                    evidence = ml.get('evidence', '')
                    break
        
        reason = ai_analysis.get('异动原因', '')
        
        stocks_info.append({
            'code': item['stock_code'],
            'name': item['stock_name'],
            'time': str(item.get('anomaly_time', ''))[:5],
            'role': role,
            'evidence': evidence,
            'reason': reason,
        })
    
    return stocks_info


def synthesize_mainline(engine, mainline_id: str, trading_date: str, level: str):
    """执行主线综合分析（AI合成）
    
    Args:
        engine: 数据库引擎
        mainline_id: 主线ID
        trading_date: 交易日期
        level: 合成级别 'formation' / 'confirmed'
    """
    from gs2026.analysis.worker.message.prompts import build_mainline_synthesis_prompt
    
    # 获取主线基本信息
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT mainline_name, mainline_reason, catalyst, confidence, 
                   stock_count, mainline_summary
            FROM stock_anomaly_mainline
            WHERE trading_date = :date AND mainline_id = :ml_id
        """), {'date': trading_date, 'ml_id': mainline_id}).fetchone()
    
    if not row:
        logger.warning(f"[Synthesis] 主线不存在: {mainline_id}")
        return
    
    mainline_data = dict(zip(['mainline_name', 'mainline_reason', 'catalyst', 
                              'confidence', 'stock_count', 'mainline_summary'], row))
    mainline_name = mainline_data['mainline_name']
    confidence = mainline_data.get('confidence', 0)
    stock_count = mainline_data.get('stock_count', 0)
    
    # 获取已有 summary 中的 developments
    existing_summary = mainline_data.get('mainline_summary')
    if isinstance(existing_summary, str):
        try:
            existing_summary = json.loads(existing_summary)
        except (json.JSONDecodeError, ValueError):
            existing_summary = {}
    elif existing_summary is None:
        existing_summary = {}
    
    developments = existing_summary.get('developments', [])
    market_stage = _calc_market_stage(stock_count, confidence)
    
    # 获取成员股票信息
    stocks_info = _get_mainline_stocks_info(engine, trading_date, mainline_name)
    if len(stocks_info) < 2:
        logger.info(f"[Synthesis] 成员不足2只，跳过合成: {mainline_name}")
        return
    
    # 构造 Prompt
    prompt = build_mainline_synthesis_prompt(
        level=level,
        mainline_name=mainline_name,
        stocks_info=stocks_info,
        confidence=confidence,
        market_stage=market_stage,
        developments=developments,
    )
    
    # 调用 AI
    logger.info(f"[Synthesis] 开始{level}级合成: {mainline_name} ({stock_count}只, {confidence}%)")
    response = _call_ai(prompt, process_name="mainline_synthesis")
    
    if not response or response == '{}':
        logger.warning(f"[Synthesis] AI返回空响应: {mainline_name}")
        return
    
    # 清理响应
    from gs2026.utils.string_util import clean_ai_response
    response = clean_ai_response(response)
    
    # 移除 <think> 标签
    import re
    response = re.sub(r'<think>[\s\S]*?</think>', '', response).strip()
    
    # 修复 JSON
    from gs2026.analysis.worker.message.huoshanfangzhou.volcengine_client import repair_llm_json
    response = repair_llm_json(response)
    
    # 解析
    try:
        synthesis = json.loads(response)
    except json.JSONDecodeError:
        json_match = re.search(r'\{[\s\S]*\}', response)
        if json_match:
            try:
                synthesis = json.loads(json_match.group())
            except json.JSONDecodeError:
                logger.warning(f"[Synthesis] JSON解析失败: {mainline_name}, {response[:100]}")
                return
        else:
            logger.warning(f"[Synthesis] 未找到JSON: {mainline_name}, {response[:100]}")
            return
    
    if not isinstance(synthesis, dict):
        logger.warning(f"[Synthesis] 返回非字典: {mainline_name}")
        return
    
    # 组装 mainline_summary
    new_summary = {
        'core_analysis': synthesis.get('core_analysis', ''),
        'catalyst_event': synthesis.get('catalyst_event', ''),
        'sustainability': synthesis.get('sustainability', ''),
        'market_stage': market_stage,
        'developments': developments,  # 保留已有的动态条目
    }
    
    # 写入数据库
    from datetime import datetime as dt_datetime
    now_time = dt_datetime.now().strftime('%H:%M:%S')
    
    with engine.connect() as conn:
        conn.execute(text("""
            UPDATE stock_anomaly_mainline
            SET mainline_summary = :summary,
                synthesis_level = :level,
                synthesis_time = :syn_time
            WHERE trading_date = :date AND mainline_id = :ml_id
        """), {
            'summary': json.dumps(new_summary, ensure_ascii=False),
            'level': level,
            'syn_time': now_time,
            'date': trading_date,
            'ml_id': mainline_id,
        })
        conn.commit()
    
    logger.info(f"[Synthesis] {level}级合成完成: {mainline_name}")


def update_mainline_dynamics(engine, mainline_id: str, trading_date: str,
                             stock_name: str, role: str, evidence: str,
                             stock_count: int, confidence: int,
                             current_time_str: str):
    """更新主线动态追踪（每次新成员加入时调用）
    
    - 追加 development 条目
    - 更新 market_stage
    - 判断是否触发合成里程碑
    """
    # 获取当前 synthesis_level 和 mainline_summary
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT synthesis_level, mainline_summary
            FROM stock_anomaly_mainline
            WHERE trading_date = :date AND mainline_id = :ml_id
        """), {'date': trading_date, 'ml_id': mainline_id}).fetchone()
    
    if not row:
        return
    
    current_level = row[0]
    existing_summary = row[1]
    if isinstance(existing_summary, str):
        try:
            existing_summary = json.loads(existing_summary)
        except (json.JSONDecodeError, ValueError):
            existing_summary = {}
    elif existing_summary is None:
        existing_summary = {}
    
    # 判断是否达到里程碑
    trigger_level = _should_synthesize(stock_count, current_level)
    
    # 生成动态条目
    new_entries = _build_development_entry(
        stock_name=stock_name,
        role=role,
        evidence=evidence,
        stock_count=stock_count,
        confidence=confidence,
        current_time_str=current_time_str,
        synthesis_level_trigger=trigger_level,
    )
    
    # 追加到 developments
    developments = existing_summary.get('developments', [])
    developments.extend(new_entries)
    
    # 计算新阶段
    market_stage = _calc_market_stage(stock_count, confidence)
    
    # 更新 summary（保留已有 core_analysis 等字段）
    existing_summary['developments'] = developments
    existing_summary['market_stage'] = market_stage
    
    with engine.connect() as conn:
        conn.execute(text("""
            UPDATE stock_anomaly_mainline
            SET mainline_summary = :summary
            WHERE trading_date = :date AND mainline_id = :ml_id
        """), {
            'summary': json.dumps(existing_summary, ensure_ascii=False),
            'date': trading_date,
            'ml_id': mainline_id,
        })
        conn.commit()
    
    # 如果达到里程碑，触发合成
    if trigger_level:
        logger.info(f"[Synthesis] 触发{trigger_level}级合成: mainline_id={mainline_id}")
        try:
            synthesize_mainline(engine, mainline_id, trading_date, trigger_level)
        except Exception as e:
            logger.error(f"[Synthesis] 合成异常: {e}")


def _should_stop(now: datetime, has_pending: bool) -> bool:
    """
    判断是否应该停止
    
    条件：
    1. 没有待分析数据（has_pending=False）
    2. 当前时间 >= 15:00（下午5点）
    
    Args:
        now: 当前时间
        has_pending: 是否有待分析数据
    
    Returns:
        True=应该停止
    """
    if has_pending:
        return False  # 有数据继续运行
    
    # 检查是否 >= 15:00
    current_time = now.time()
    stop_time = dt_time(15, 0)  # 15:00
    
    return current_time >= stop_time


def main_loop(target_date: str = None):
    """主循环：每3秒轮询，无数据且15:00后自动停止
    
    Args:
        target_date: 目标日期(YYYY-MM-DD)，None=当天实时模式，指定日期=历史补分析模式
    """
    global _should_exit
    
    is_realtime = target_date is None
    display_date = target_date or date.today().strftime('%Y-%m-%d')
    mode_str = "实时模式" if is_realtime else f"历史补分析模式({target_date})"
    
    logger.info(f"[异动分析] 启动异动分析进程 - {mode_str}")
    
    # 注册信号处理（支持Ctrl+C优雅退出）
    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)
    
    # 确保 DeepSeek 代理运行
    # ensure_proxy_daemon()
    
    engine = _get_engine()
    redis_client = _get_redis()
    
    # 启动守护线程：检测超时的 processing/correlating 记录
    import threading
    watchdog = threading.Thread(target=_watchdog_thread, args=(engine,), daemon=True)
    watchdog.start()
    logger.info("[异动分析] 守护线程已启动（30分钟超时重置）")
    
    # 加载行业/概念字典（启动时加载一次）
    bk_dic_str, gn_dic_str = _get_bk_gn_dicts(engine)
    logger.info(f"[异动分析] 字典加载完成: 板块{len(bk_dic_str.split(','))}个, 概念{len(gn_dic_str.split(','))}个")

    consecutive_empty = 0  # 连续空轮询计数
    
    while not _should_exit:
        try:
            now = datetime.now()
            # 实时模式用当天日期，历史模式用指定日期
            query_date = target_date if target_date else date.today().strftime('%Y-%m-%d')
            pending = _query_pending(engine, limit=5, target_date=query_date)
            
            if pending:
                consecutive_empty = 0  # 重置空计数
                logger.info(f"[异动分析] 待分析: {len(pending)} 条")
                for anomaly in pending:
                    if _should_exit:  # 检查退出信号
                        break
                    analyze_one(engine, anomaly, bk_dic_str, gn_dic_str, redis_client)
            else:
                consecutive_empty += 1
                # 每10次空轮询打印一次日志（避免日志刷屏）
                if consecutive_empty % 10 == 1:
                    logger.info(f"[异动分析] 暂无数据，连续空轮询 {consecutive_empty} 次")
                
                # 停止条件：
                # - 历史模式：无数据则直接停止（所有记录已分析完）
                # - 实时模式：无数据且 >= 15:00
                if not is_realtime:
                    logger.info(f"[异动分析] 历史模式: {target_date} 所有记录已分析完毕")
                    break
                elif _should_stop(now, False):
                    logger.info(f"[异动分析] 无数据且时间 {now.strftime('%H:%M')} >= 15:00，自动停止")
                    break
            
            # 检查退出信号
            if _should_exit:
                break
                
            time.sleep(3)
            
        except KeyboardInterrupt:
            logger.info("[异动分析] 收到Ctrl+C，停止...")
            break
        except Exception as e:
            logger.error(f"[异动分析] 主循环异常: {e}")
            time.sleep(10)
    
    logger.info("[异动分析] 进程已停止")
    engine.dispose()  # 优雅关闭连接池，避免退出时 ConnectionAbortedError


if __name__ == '__main__':
    # ========== 配置区 ==========
    # 指定日期则补分析历史数据，设为 None 则分析当天实时数据
    TARGET_DATE = None            # 实时模式
    # TARGET_DATE = '2026-06-26'  # 补分析模式（取消注释即可）
    # ============================
    
    # 也支持命令行参数（优先级高于上面的配置）
    import argparse
    parser = argparse.ArgumentParser(description='盘中异动AI分析')
    parser.add_argument('--date', type=str, default=TARGET_DATE,
                        help='指定分析日期(YYYY-MM-DD)，不指定则分析当天实时数据')
    args = parser.parse_args()
    
    main_loop(target_date=args.date)
