"""
Dashboard2 调度中心 API 路由

新增（进程管理）：
  GET  /api/scheduler/tasks          — 任务列表+运行状态
  POST /api/scheduler/toggle         — 开关任务
  POST /api/scheduler/restart        — 重启任务
  GET  /api/scheduler/logs/<id>      — 查看任务日志
  GET  /api/scheduler/health         — 健康检查
  GET  /api/scheduler/crashes        — 崩溃记录
  GET  /api/scheduler/alerts         — 最近告警

保留（APScheduler 兼容）：
  GET  /api/scheduler/jobs           — 任务列表
  GET  /api/scheduler/status         — 调度器状态
  ...
"""

from flask import Blueprint, request, jsonify, Response
from datetime import datetime
import json
import logging

logger = logging.getLogger('dashboard2.scheduler')

scheduler_bp = Blueprint('scheduler', __name__, url_prefix='/api/scheduler')


def _get_scheduler():
    """从 app.config 获取调度中心实例"""
    from flask import current_app
    return current_app.config.get('SCHEDULER', {})


def _json_response(data, status_code=200):
    """统一JSON响应（处理datetime序列化）"""
    def _convert(obj):
        if isinstance(obj, datetime):
            return obj.strftime('%Y-%m-%dT%H:%M:%S+08:00')
        elif isinstance(obj, dict):
            return {k: _convert(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [_convert(i) for i in obj]
        return obj
    return Response(
        json.dumps(_convert(data), ensure_ascii=False),
        status=status_code,
        mimetype='application/json'
    )


# ================================================================
# 新增：进程管理 API
# ================================================================

@scheduler_bp.route('/tasks', methods=['GET'])
def list_tasks():
    """查询所有任务列表+运行状态"""
    sched = _get_scheduler()
    service = sched.get('service')
    
    if not service:
        return jsonify({'success': False, 'error': '调度中心未初始化'}), 503
    
    tasks = service.get_all_tasks_status()
    return jsonify({'success': True, 'tasks': tasks, 'count': len(tasks)})


@scheduler_bp.route('/toggle', methods=['POST'])
def toggle_task():
    """开关任务（前端开关触发）"""
    data = request.get_json() or {}
    task_id = data.get('task_id')
    enabled = data.get('enabled')
    
    if not task_id or enabled is None:
        return jsonify({'success': False, 'error': '缺少 task_id 或 enabled'}), 400
    
    sched = _get_scheduler()
    service = sched.get('service')
    if not service:
        return jsonify({'success': False, 'error': '调度中心未初始化'}), 503
    
    result = service.toggle_task(task_id, enabled)
    status_code = 200 if result['success'] else 404
    return jsonify(result), status_code


@scheduler_bp.route('/restart', methods=['POST'])
def restart_task():
    """手动重启任务"""
    data = request.get_json() or {}
    task_id = data.get('task_id')
    
    if not task_id:
        return jsonify({'success': False, 'error': '缺少 task_id'}), 400
    
    sched = _get_scheduler()
    service = sched.get('service')
    if not service:
        return jsonify({'success': False, 'error': '调度中心未初始化'}), 503
    
    result = service.restart_task(task_id)
    status_code = 200 if result['success'] else 404
    return jsonify(result), status_code


@scheduler_bp.route('/logs/<task_id>', methods=['GET'])
def get_task_logs(task_id):
    """查看任务最近日志"""
    sched = _get_scheduler()
    process_mgr = sched.get('process_mgr')
    
    lines = []
    if process_mgr:
        lines = process_mgr._tail_log(task_id, 200)
    
    return jsonify({'success': True, 'logs': lines, 'task_id': task_id})


@scheduler_bp.route('/health', methods=['GET'])
def scheduler_health():
    """调度器健康检查"""
    sched = _get_scheduler()
    service = sched.get('service')
    
    if not service:
        return jsonify({'success': False, 'error': '调度中心未初始化'}), 503
    
    health = service.get_health()
    return jsonify({'success': True, 'health': health})


@scheduler_bp.route('/crashes', methods=['GET'])
def list_crashes():
    """查询崩溃记录"""
    try:
        from gs2026.dashboard2.services.task_event_log import get_recent_crashes
        crashes = get_recent_crashes(limit=50)
        return jsonify({'success': True, 'crashes': crashes})
    except Exception as e:
        return jsonify({'success': True, 'crashes': [], 'error': str(e)})


@scheduler_bp.route('/alerts', methods=['GET'])
def list_alerts():
    """最近告警"""
    sched = _get_scheduler()
    alert_mgr = sched.get('alert_mgr')
    
    alerts = []
    if alert_mgr:
        alerts = alert_mgr.get_recent_alerts(limit=50)
    
    return jsonify({'success': True, 'alerts': alerts})


# ================================================================
# 保留：APScheduler 兼容接口（旧前端可能用到）
# ================================================================

@scheduler_bp.route('/status', methods=['GET'])
def get_scheduler_status():
    """调度器状态（兼容旧接口）"""
    sched = _get_scheduler()
    service = sched.get('service')
    
    if not service:
        return jsonify({'code': 503, 'message': '调度中心未初始化', 'data': {}}), 503
    
    health = service.get_health()
    return jsonify({
        'code': 200,
        'message': 'success',
        'data': {
            'running': health['running'] > 0,
            'enabled': health['enabled'] > 0,
            'health': health
        }
    })


@scheduler_bp.route('/jobs', methods=['GET'])
def list_jobs_compat():
    """任务列表（兼容旧接口，返回APScheduler格式）"""
    sched = _get_scheduler()
    service = sched.get('service')
    
    if not service:
        return jsonify({'code': 503, 'message': '调度中心未初始化', 'data': {'jobs': [], 'total': 0}}), 503
    
    tasks = service.get_all_tasks_status()
    jobs = []
    for t in tasks:
        jobs.append({
            'job_id': t['id'],
            'job_name': t['name'],
            'status': 'enabled' if t['enabled'] else 'disabled',
            'running': t['running'],
            'pid': t.get('pid'),
            'next_run_time': None,
            'trigger': t['schedule'],
            'memory_mb': t.get('memory_mb'),
        })
    
    return jsonify({'code': 200, 'message': 'success', 'data': {'jobs': jobs, 'total': len(jobs)}})
