"""
进程存活看门狗 — 纯外部扫描模式

不修改任何子进程代码。每 15 秒：
  1. 扫描 PID 文件 + Windows 进程快照
  2. 进程名交叉验证（防PID复用）
  3. 进程死亡/名称不匹配 → 记录崩溃 → 告警 → 重启
  4. 启动时全量查重：杀掉同脚本的游离重复进程
"""
import os
import time
import threading
import logging
from datetime import datetime

logger = logging.getLogger('scheduler.heartbeat')


class HeartbeatScanner:
    """进程存活看门狗 — 纯外部扫描，零侵入
    
    使用场景：
    - 不想修改子进程代码（不嵌入心跳发送逻辑）
    - 通过 Windows 进程快照 + PID 文件判断存活
    - 进程名匹配防止 PID 复用误判
    """
    
    def __init__(self, db_session_maker, process_scanner, tasks_config, alert_mgr):
        """
        Args:
            db_session_maker: 数据库会话工厂 (callable 返回 session)
            process_scanner: ProcessScanner 实例
            tasks_config: {'tasks': {task_id: {...config...}}}
            alert_mgr: AlertManager 实例
        """
        self.db = db_session_maker
        self.scanner = process_scanner
        self.tasks_config = tasks_config
        self.alert_mgr = alert_mgr
        self._restart_callback = None  # 由 SchedulerService 注入
        
        self._running = False
        self._thread = None
        self._check_interval = 15  # 15秒扫描一次
        self._dedup_interval = 60  # 60秒查重一次
        self._last_dedup_time = 0
    
    def set_restart_callback(self, cb):
        """设置重启回调（SchedulerService._restart_task）"""
        self._restart_callback = cb
    
    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.name = "HeartbeatScanner"
        self._thread.start()
        logger.info("进程存活扫描器已启动（纯外部模式）")
    
    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
    
    def _loop(self):
        while self._running:
            try:
                now = time.time()
                
                # 定期查重
                if now - self._last_dedup_time >= self._dedup_interval:
                    self._run_dedup()
                    self._last_dedup_time = now
                
                # 正常存活检查
                self._check_all()
                
            except Exception as e:
                logger.error(f"进程扫描异常: {e}")
            time.sleep(self._check_interval)
    
    def _run_dedup(self):
        """全量查重：杀掉同脚本的游离重复进程"""
        from gs2026.dashboard2.services.process_scanner import PROCESS_NAME_MAP
        
        tasks = self.tasks_config.get('tasks', {})
        enabled_tasks = {tid: {'script': cfg['script']} for tid, cfg in tasks.items() if cfg.get('enabled')}
        
        if not enabled_tasks:
            return
        
        dups = self.scanner.full_dedup_check(enabled_tasks)
        for task_id, dup_pid, cmdline in dups:
            logger.warning(f"[dedup] 发现重复进程: {task_id} pid={dup_pid}")
            try:
                subprocess.run(['taskkill', '/F', '/PID', str(dup_pid)],
                             capture_output=True, timeout=5,
                             creationflags=subprocess.CREATE_NO_WINDOW)
                logger.info(f"[dedup] 已杀掉重复进程 pid={dup_pid}")
                
                self.alert_mgr.send(
                    task_id=task_id,
                    message=f"检测到重复进程并已清理 (pid={dup_pid})",
                    level="warning"
                )
            except Exception as e:
                logger.error(f"[dedup] 杀掉pid={dup_pid}失败: {e}")
    
    def _check_all(self):
        """检查所有启用任务的进程存活状态"""
        from gs2026.dashboard2.services.process_scanner import PROCESS_NAME_MAP
        
        # 1. 从MySQL读取启用的任务
        tasks = {}
        try:
            with self.db() as session:
                from sqlalchemy import text
                rows = session.execute(text(
                    "SELECT id, auto_restart, max_retry, retry_delay_sec, heartbeat_timeout_sec "
                    "FROM sys_scheduler_task WHERE enabled=1"
                )).fetchall()
                for r in rows:
                    tasks[r[0]] = {
                        'auto_restart': r[1],
                        'max_retry': r[2],
                        'retry_delay': r[3],
                        'hb_timeout': r[4],
                    }
        except Exception as e:
            logger.error(f"读取任务配置失败: {e}")
            return
        
        if not tasks:
            return
        
        # 2. 读取PID文件
        task_pid_map = self.scanner.get_all_pid_files()
        
        # 3. 一次性扫描所有进程
        scan_results = self.scanner.scan_all(task_pid_map, PROCESS_NAME_MAP)
        
        # 4. 逐任务判断
        for task_id, cfg in tasks.items():
            result = scan_results.get(task_id)
            
            if result is None:
                # 没有PID文件 → 进程不存在
                self._handle_dead(task_id, cfg, 'no_pid_file')
                continue
            
            if not result['alive']:
                # 进程已退出
                self._handle_dead(task_id, cfg, 'process_exited')
                self._update_heartbeat(task_id, alive=False)
                continue
            
            if not result['name_matched']:
                # PID被其他进程复用了！
                logger.error(f"[{task_id}] PID复用! pid={result['pid']} actual={result['name']}")
                self._handle_dead(task_id, cfg, 'pid_reused')
                self._update_heartbeat(task_id, alive=False)
                continue
            
            # 正常运行 — 更新心跳时间
            self._update_heartbeat(task_id, alive=True)
    
    def _handle_dead(self, task_id, cfg, reason):
        """处理进程死亡"""
        logger.error(f"[{task_id}] 进程死亡 (原因: {reason})")
        
        # 1. 读取最后日志
        last_logs = self._read_last_logs(task_id, 30)
        
        # 2. 记录崩溃
        self._record_crash(task_id, reason, last_logs)
        
        # 3. 告警
        self.alert_mgr.send(
            task_id=task_id,
            message=f"进程已死亡 (原因: {reason})",
            level="error"
        )
        
        # 4. 清理PID文件
        pid_file = self.scanner.pid_dir / f"{task_id}.pid"
        pid_file.unlink(missing_ok=True)
        
        # 5. 自动重启
        if cfg.get('auto_restart'):
            delay = cfg.get('retry_delay', 10)
            logger.info(f"[{task_id}] {delay}秒后自动重启...")
            time.sleep(delay)
            if self._restart_callback:
                script = self.tasks_config['tasks'][task_id]['script']
                timeout = self.tasks_config['tasks'][task_id].get('timeout', 3600)
                self._restart_callback(task_id, script, timeout)
        else:
            logger.info(f"[{task_id}] auto_restart=false，不自动重启")
    
    def _update_heartbeat(self, task_id, alive):
        """更新MySQL中的心跳时间"""
        try:
            with self.db() as session:
                from sqlalchemy import text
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
    
    def _record_crash(self, task_id, reason, last_log_lines):
        """记录崩溃到MySQL"""
        try:
            with self.db() as session:
                from sqlalchemy import text, insert
                # 崩溃日志
                session.execute(insert("sys_task_crash_log").values(
                    task_id=task_id,
                    crash_type=reason,
                    last_log_lines=last_log_lines,
                    auto_restarted=True
                ))
                # 事件日志
                session.execute(text(
                    "INSERT INTO sys_task_run_event (task_id, event, exit_code) VALUES (:tid, 'crashed', -1)"
                ), {'tid': task_id})
                session.commit()
        except Exception:
            pass
    
    def _read_last_logs(self, task_id, n=30):
        """读取日志最后N行"""
        log_file = self.scanner.log_dir / f"{task_id}.log"
        if not log_file.exists():
            return []
        try:
            lines = log_file.read_text(encoding='utf-8', errors='replace').split('\n')
            return lines[-n:]
        except Exception:
            return []
