"""
定时任务调度中心主服务 — 内嵌于 app.py

职责：
1. 从 MySQL sys_scheduler_task 加载任务配置
2. 启动自检：扫描PID文件 → 清理孤儿 → 查重 → 启动未运行的任务
3. APScheduler 按 cron 触发新进程
4. 进程管理：start/stop/restart/toggle
5. 心跳看门狗：纯外部 Windows 进程扫描（零侵入）
6. 崩溃日志 + 多通道告警

不修改任何采集/分析子进程代码。
"""
import os
import sys
import time
import json
import signal
import logging
import threading
from datetime import datetime
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger('scheduler.service')


class SchedulerCenter:
    """定时任务调度中心
    
    内嵌于 app.py，通过 app.config['SCHEDULER'] 暴露给 API 路由。
    """
    
    def __init__(self, app, db_session_maker, redis_client=None):
        self.app = app
        self.db = db_session_maker
        self.redis = redis_client
        
        self.process_mgr = None
        self.scanner = None
        self.heartbeat = None
        self.alert_mgr = None
        
        self._scheduler = BackgroundScheduler()
        self._scheduler.start()
        
        self._project_root = Path(__file__).parent.parent.parent.parent.parent
        self._tasks_cache = {}  # {task_id: config_dict}
    
    def init_all(self):
        """完整初始化（app.py 启动时调用）"""
        from gs2026.dashboard2.services.process_manager import ProcessManager
        from gs2026.dashboard2.services.process_scanner import ProcessScanner
        from gs2026.dashboard2.services.heartbeat_scanner import HeartbeatScanner
        from gs2026.dashboard2.services.alert_manager import AlertManager
        
        # 初始化各组件
        self.process_mgr = ProcessManager(str(self._project_root / 'scripts'))
        self.scanner = ProcessScanner(
            str(self._project_root / 'scripts' / 'pids'),
            str(self._project_root / 'scripts' / 'logs')
        )
        self.alert_mgr = AlertManager(
            redis_client=self.redis,
            log_dir=str(self._project_root / 'scripts' / 'logs')
        )
        
        # 加载任务配置
        tasks = self._load_tasks_from_mysql()
        self._tasks_cache = {t['id']: t for t in tasks}
        
        # 启动自检
        self._startup_self_check()
        
        # 注册 APScheduler cron 任务
        self._register_cron_jobs(tasks)
        
        # 启动心跳扫描器
        self.heartbeat = HeartbeatScanner(
            db_session_maker=self.db,
            process_scanner=self.scanner,
            tasks_config={'tasks': self._tasks_cache},
            alert_mgr=self.alert_mgr
        )
        self.heartbeat.set_restart_callback(self._restart_task)
        self.heartbeat.start()
        
        # 挂载到 app.config，供 API 路由使用
        self.app.config['SCHEDULER'] = {
            'service': self,
            'process_mgr': self.process_mgr,
            'scanner': self.scanner,
            'heartbeat': self.heartbeat,
            'alert_mgr': self.alert_mgr,
            'tasks': self._tasks_cache
        }
        
        enabled_count = sum(1 for t in tasks if t['enabled'])
        logger.info(f"调度中心初始化完成 — 共 {len(tasks)} 个任务，{enabled_count} 个已启用")
        return True
    
    def _load_tasks_from_mysql(self):
        """从 MySQL sys_scheduler_task 加载所有任务"""
        try:
            with self.db() as session:
                rows = session.execute(text(
                    "SELECT id, name, category, script_path, module_name, cron_expr, "
                    "description, enabled, auto_restart, timeout_sec, heartbeat_timeout_sec, "
                    "max_retry, retry_delay_sec, depends_on, sort_order "
                    "FROM sys_scheduler_task ORDER BY sort_order"
                )).fetchall()
            
            tasks = []
            for r in rows:
                tasks.append({
                    'id': r[0], 'name': r[1], 'category': r[2],
                    'script': r[3], 'module': r[4], 'cron': r[5],
                    'description': r[6], 'enabled': bool(r[7]),
                    'auto_restart': bool(r[8]), 'timeout': r[9],
                    'heartbeat_timeout': r[10], 'max_retry': r[11],
                    'retry_delay': r[12], 'depends_on': r[13] or '',
                    'sort_order': r[14]
                })
            return tasks
        except Exception as e:
            logger.error(f"从MySQL加载任务失败: {e}")
            return []
    
    def _startup_self_check(self):
        """app.py 启动自检
        
        1. 清理孤儿PID文件
        2. 全量查重（杀掉同脚本的游离进程）
        3. 对 enabled 任务：进程在且名匹配 → 跳过；否则 → 启动
        """
        logger.info("=" * 60)
        logger.info("调度器启动自检...")
        logger.info("=" * 60)
        
        # 1. 清理孤儿PID
        orphan_count = self.scanner.cleanup_orphan_pids()
        logger.info(f"启动自检: 清理孤儿PID {orphan_count} 个")
        
        # 2. 全量查重
        dups = self.scanner.full_dedup_check(self._tasks_cache)
        for task_id, dup_pid, cmdline in dups:
            logger.warning(f"[{task_id}] 启动自检发现重复进程 pid={dup_pid}，清理")
            try:
                import subprocess
                subprocess.run(['taskkill', '/F', '/PID', str(dup_pid)],
                             capture_output=True, timeout=5,
                             creationflags=subprocess.CREATE_NO_WINDOW)
            except Exception:
                pass
        
        # 3. 扫描当前Windows进程
        live_procs = self.scanner.query_windows_processes()
        
        # 4. 对每个 enabled 任务判断
        from gs2026.dashboard2.services.process_scanner import PROCESS_NAME_MAP
        
        for task in self._load_tasks_from_mysql():
            if not task['enabled']:
                continue
            
            task_id = task['id']
            pid = self.process_mgr.get_pid(task_id)
            
            if pid and pid in live_procs:
                actual_name = live_procs[pid]['name']
                expected_hint = PROCESS_NAME_MAP.get(task_id, 'python.exe')
                name_ok = expected_hint.lower() in actual_name.lower()
                
                if name_ok:
                    logger.info(f"[{task_id}] 已在运行 (pid={pid})，跳过启动")
                    self._update_heartbeat(task_id, True, pid)
                else:
                    logger.warning(f"[{task_id}] PID存在但进程异常(name={actual_name})，重启")
                    self.process_mgr.stop(task_id, force=True)
                    time.sleep(2)
                    self._start_task(task)
            else:
                logger.info(f"[{task_id}] 未运行，启动中...")
                self._start_task(task)
        
        logger.info("启动自检完成")
    
    def _register_cron_jobs(self, tasks):
        """注册 APScheduler cron 任务"""
        for task in tasks:
            if not task['enabled']:
                continue
            
            trigger = CronTrigger.from_crontab(task['cron'])
            self._scheduler.add_job(
                func=self._on_cron_trigger,
                trigger=trigger,
                id=f"cron_{task['id']}",
                args=[task['id']],
                max_instances=1,
                misfire_grace_time=60,
                replace_existing=True
            )
            logger.info(f"[{task['id']}] cron 已注册: {task['cron']}")
    
    def _on_cron_trigger(self, task_id: str):
        """cron 触发回调"""
        tasks = self._load_tasks_from_mysql()
        task = {t['id']: t for t in tasks}.get(task_id)
        if not task or not task['enabled']:
            return
        self._start_task(task)
    
    def _start_task(self, task: dict):
        """启动单个任务"""
        success = self.process_mgr.start(task['id'], task['script'], task['timeout'])
        pid = self.process_mgr.get_pid(task['id'])
        
        if success and pid:
            self._log_event(task['id'], 'started', pid)
            self._update_heartbeat(task['id'], True, pid)
            # 更新 last_started_at
            try:
                with self.db() as session:
                    session.execute(text(
                        "UPDATE sys_scheduler_task SET last_started_at=NOW() WHERE id=:id"
                    ), {'id': task['id']})
                    session.commit()
            except Exception:
                pass
        else:
            self._log_event(task['id'], 'crashed', pid, exit_code=-1)
    
    def _restart_task(self, task_id: str, script: str = None, timeout: int = None):
        """供 HeartbeatScanner 回调：重启任务"""
        logger.info(f"[{task_id}] 看门狗请求重启")
        tasks = self._load_tasks_from_mysql()
        task = {t['id']: t for t in tasks}.get(task_id)
        if not task:
            # 如果MySQL中找不到，用传入的参数
            task = {'id': task_id, 'script': script or '', 'timeout': timeout or 3600}
        self._start_task(task)
    
    # ---- 状态更新 ----
    
    def _update_heartbeat(self, task_id: str, alive: bool, pid: int = None):
        """更新MySQL心跳时间"""
        try:
            with self.db() as session:
                if alive:
                    session.execute(text(
                        "UPDATE sys_scheduler_task SET last_heartbeat_at=NOW() WHERE id=:id"
                    ), {'id': task_id})
                else:
                    session.execute(text(
                        "UPDATE sys_scheduler_task SET last_heartbeat_at=NULL WHERE id=:id"
                    ), {'id': task_id})
                session.commit()
        except Exception:
            pass
    
    def _log_event(self, task_id: str, event: str, pid: int = None, exit_code: int = None):
        """写运行事件"""
        try:
            with self.db() as session:
                session.execute(text(
                    "INSERT INTO sys_task_run_event (task_id, event, pid, exit_code) "
                    "VALUES (:tid, :evt, :pid, :ec)"
                ), {'tid': task_id, 'evt': event, 'pid': pid, 'ec': exit_code})
                session.commit()
        except Exception:
            pass
    
    # ---- 对外接口（供API路由调用） ----
    
    def toggle_task(self, task_id: str, enabled: bool) -> dict:
        """开关任务"""
        tasks = self._load_tasks_from_mysql()
        task = {t['id']: t for t in tasks}.get(task_id)
        if not task:
            return {'success': False, 'error': f'任务不存在: {task_id}'}
        
        # 更新MySQL
        try:
            with self.db() as session:
                session.execute(text(
                    "UPDATE sys_scheduler_task SET enabled=:en WHERE id=:id"
                ), {'en': 1 if enabled else 0, 'id': task_id})
                session.commit()
        except Exception as e:
            return {'success': False, 'error': str(e)}
        
        # 更新缓存
        self._tasks_cache[task_id]['enabled'] = enabled
        
        # 切换进程
        if self.process_mgr.is_running(task_id):
            self.process_mgr.stop(task_id, force=True)
        
        if enabled:
            self._start_task(task)
        
        self._log_event(task_id, 'restarted' if enabled else 'stopped')
        
        return {'success': True, 'task_id': task_id, 'enabled': enabled}
    
    def restart_task(self, task_id: str) -> dict:
        """手动重启任务"""
        tasks = self._load_tasks_from_mysql()
        task = {t['id']: t for t in tasks}.get(task_id)
        if not task:
            return {'success': False, 'error': f'任务不存在: {task_id}'}
        
        if self.process_mgr.is_running(task_id):
            self.process_mgr.stop(task_id, force=True)
            time.sleep(2)
        
        self._start_task(task)
        return {'success': True, 'message': f'{task_id} 已重启'}
    
    def get_all_tasks_status(self) -> list:
        """获取所有任务状态（供API）"""
        tasks = self._load_tasks_from_mysql()
        results = []
        for task in tasks:
            status = self.process_mgr.status(task['id'])
            results.append({
                'id': task['id'],
                'name': task['name'],
                'category': task['category'],
                'enabled': task['enabled'],
                'schedule': task['cron'],
                'description': task['description'],
                'running': status.get('running', False),
                'pid': status.get('pid'),
                'memory_mb': status.get('memory_mb'),
                'log_size_kb': status.get('log_size_kb', 0),
                'auto_restart': task['auto_restart'],
                'timeout': task['timeout'],
                'last_started_at': None,  # 可从MySQL读
                'last_heartbeat_at': None,
            })
        return results
    
    def get_health(self) -> dict:
        """健康检查"""
        tasks = self._load_tasks_from_mysql()
        total = len(tasks)
        enabled = sum(1 for t in tasks if t['enabled'])
        running = 0
        dead = 0
        
        for task in tasks:
            if not task['enabled']:
                continue
            if self.process_mgr.is_running(task['id']):
                running += 1
            else:
                dead += 1
        
        return {
            'total_tasks': total,
            'enabled': enabled,
            'running': running,
            'dead_or_stopped': dead,
            'all_healthy': dead == 0 and running == enabled,
            'timestamp': datetime.now().isoformat()
        }
    
    def shutdown(self):
        """优雅关闭"""
        self._scheduler.shutdown(wait=False)
        if self.heartbeat:
            self.heartbeat.stop()
        logger.info("调度中心已关闭")


# ================================================================
# 模块级单例（供 routes/scheduler.py 等外部引用）
# ================================================================

_scheduler_center = None

def init_scheduler_center(app, db_session_maker, redis_client=None):
    """初始化模块级单例（initializer 调用此函数）"""
    global _scheduler_center
    _scheduler_center = SchedulerCenter(app, db_session_maker, redis_client)
    _scheduler_center.init_all()
    return _scheduler_center

def get_scheduler_center():
    """获取调度中心实例"""
    return _scheduler_center

