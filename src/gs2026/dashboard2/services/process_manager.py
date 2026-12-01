"""
进程生命周期管理器
- PID 文件 + Windows tasklist 进程验证
- 启动前先杀旧实例（查重）
- 日志管道捕获子进程输出
- 崩溃时记录最后N行日志
"""
import os
import signal
import subprocess
import sys
import time
import threading
import json
import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger('scheduler.process')


class ProcessManager:
    """进程生命周期管理器
    
    核心能力：
    1. is_running(task_id)   — PID文件 + Windows进程验证
    2. start(task_id, script, timeout, env) — 先停旧实例再启动新实例
    3. stop(task_id, force)  — SIGTERM → 等待 → SIGKILL
    4. status(task_id)       — 运行状态 + 内存 + PID
    5. kill_duplicates()     — 扫描并杀掉同脚本的重复进程（防双开）
    """
    
    def __init__(self, base_dir: str = None):
        self.base_dir = Path(base_dir or Path(__file__).parent.parent.parent / 'scripts')
        self.pid_dir = self.base_dir / 'pids'
        self.log_dir = self.base_dir / 'logs'
        self.pid_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
    
    # ---- 基础查询 ----
    
    def is_running(self, task_id: str) -> bool:
        """检查任务是否在运行（PID文件 + Windows进程存活验证）"""
        pid_file = self.pid_dir / f"{task_id}.pid"
        if not pid_file.exists():
            return False
        try:
            pid = int(pid_file.read_text().strip())
            result = subprocess.run(
                ['tasklist', '/FI', f'PID eq {pid}', '/FO', 'CSV', '/NH'],
                capture_output=True, text=True, timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            alive = str(pid) in result.stdout
            if not alive:
                pid_file.unlink(missing_ok=True)
                logger.info(f"[{task_id}] 清理孤儿PID文件 (pid={pid})")
            return alive
        except Exception:
            pid_file.unlink(missing_ok=True)
            return False
    
    def get_pid(self, task_id: str) -> int | None:
        """获取任务PID"""
        pid_file = self.pid_dir / f"{task_id}.pid"
        if not pid_file.exists():
            return None
        try:
            return int(pid_file.read_text().strip())
        except Exception:
            return None
    
    def get_all_pids(self) -> dict:
        """获取所有PID文件 {task_id: pid}"""
        result = {}
        for pid_file in self.pid_dir.glob('*.pid'):
            try:
                result[pid_file.stem] = int(pid_file.read_text().strip())
            except Exception:
                continue
        return result
    
    # ---- 防重复进程扫描 ----
    
    def find_duplicate_processes(self, script_path: str) -> list:
        """查找同一脚本的重复进程（不包含PID文件中已注册的那个）
        
        Returns:
            [(pid, command_line), ...] 重复进程列表
        """
        script_name = Path(script_path).name
        
        try:
            # 用 wmic 获取所有 python 进程的命令行
            result = subprocess.run(
                ['wmic', 'process', 'where', "name='python.exe'", 
                 'get', 'ProcessId,CommandLine', '/FORMAT:CSV', '/NH'],
                capture_output=True, text=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            
            duplicates = []
            known_pids = set(self.get_all_pids().values())
            
            for line in result.stdout.strip().split('\n'):
                if not line.strip() or 'ProcessId' in line or 'Node' in line:
                    continue
                # CSV格式: Node,ProcessId,CommandLine
                parts = line.split(',', 2)
                if len(parts) >= 3:
                    try:
                        pid = int(parts[1].strip())
                    except ValueError:
                        continue
                    
                    cmdline = parts[2].strip().strip('"')
                    # 检查命令行中是否包含脚本名
                    if script_name in cmdline and pid not in known_pids:
                        duplicates.append((pid, cmdline))
            
            return duplicates
        except Exception as e:
            logger.error(f"扫描重复进程失败: {e}")
            return []
    
    def kill_duplicates(self, script_path: str) -> int:
        """杀掉同一脚本的所有重复进程（PID文件外的）
        
        Returns:
            杀掉的进程数量
        """
        dups = self.find_duplicate_processes(script_path)
        killed = 0
        for pid, cmdline in dups:
            try:
                subprocess.run(['taskkill', '/F', '/PID', str(pid)],
                             capture_output=True, timeout=5,
                             creationflags=subprocess.CREATE_NO_WINDOW)
                logger.warning(f"[dedup] 杀掉重复进程 pid={pid}, cmd={cmdline[:100]}")
                killed += 1
            except Exception as e:
                logger.error(f"[dedup] 杀掉pid={pid}失败: {e}")
        return killed
    
    # ---- 启停控制 ----
    
    def stop(self, task_id: str, force: bool = False, timeout: float = 5.0) -> bool:
        """停止进程
        
        Args:
            task_id: 任务ID
            force: 是否强制kill（默认先SIGTERM优雅退出）
            timeout: 等待退出的最大秒数
        """
        pid = self.get_pid(task_id)
        if pid is None:
            logger.info(f"[{task_id}] 未运行，无需停止")
            return True
        
        logger.info(f"[{task_id}] 正在停止 (pid={pid}, force={force})")
        
        try:
            if force:
                subprocess.run(['taskkill', '/F', '/PID', str(pid)],
                             capture_output=True, timeout=10,
                             creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                subprocess.run(['taskkill', '/PID', str(pid)],
                             capture_output=True, timeout=10,
                             creationflags=subprocess.CREATE_NO_WINDOW)
                for _ in range(int(timeout * 10)):
                    if not self.is_running(task_id):
                        break
                    time.sleep(0.1)
                else:
                    logger.warning(f"[{task_id}] 优雅退出超时，强制kill")
                    subprocess.run(['taskkill', '/F', '/PID', str(pid)],
                                 capture_output=True, timeout=10,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
            
            (self.pid_dir / f"{task_id}.pid").unlink(missing_ok=True)
            logger.info(f"[{task_id}] 已停止")
            return True
            
        except Exception as e:
            logger.error(f"[{task_id}] 停止失败: {e}")
            return False
    
    def start(self, task_id: str, script_path: str, timeout: int = 3600,
              env: dict = None) -> bool:
        """启动新进程（先查重再停旧再启新）
        
        Returns:
            是否启动成功
        """
        # 0. 防重复：先杀掉同脚本的其他游离进程
        self.kill_duplicates(script_path)
        
        # 1. 确保旧的已停止
        if self.is_running(task_id):
            logger.warning(f"[{task_id}] 已有实例在运行，先停止")
            self.stop(task_id, force=True)
            time.sleep(2)
        
        # 2. 解析脚本路径
        script = Path(script_path)
        if not script.is_absolute():
            project_root = Path(__file__).parent.parent.parent.parent
            script = project_root / script_path
        
        if not script.exists():
            logger.error(f"[{task_id}] 脚本不存在: {script}")
            return False
        
        # 3. 构建环境变量
        run_env = os.environ.copy()
        run_env['TASK_ID'] = task_id
        run_env['SCHEDULER_MODE'] = 'scheduled'
        if env:
            run_env.update(env)
        
        # 4. 启动进程
        logger.info(f"[{task_id}] 启动: {script}")
        try:
            proc = subprocess.Popen(
                [sys.executable, '-u', str(script)],
                cwd=str(script.parent),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=run_env,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
        except Exception as e:
            logger.error(f"[{task_id}] 启动失败: {e}")
            self._log_crash(task_id, exit_code=-1, error_msg=f"启动失败: {e}")
            return False
        
        # 5. 写PID文件
        pid_file = self.pid_dir / f"{task_id}.pid"
        pid_file.write_text(str(proc.pid), encoding='utf-8')
        logger.info(f"[{task_id}] 已启动 pid={proc.pid}")
        
        # 6. 启动日志采集线程
        threading.Thread(
            target=self._log_reader,
            args=(task_id, proc),
            daemon=True,
            name=f"log-{task_id}"
        ).start()
        
        # 7. 记录事件
        self._log_run_event(task_id, 'started', proc.pid)
        
        return True
    
    # ---- 日志采集 ----
    
    def _log_reader(self, task_id: str, proc: subprocess.Popen):
        """后台线程：读取子进程stdout，写入独立日志文件"""
        log_file = self.log_dir / f"{task_id}.log"
        try:
            with open(log_file, 'a', encoding='utf-8', errors='replace') as f:
                header = f"\n{'='*60}\n[{datetime.now()}] 进程启动 (pid={proc.pid})\n{'='*60}\n"
                f.write(header)
                f.flush()
                
                for line in proc.stdout:
                    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    f.write(f"[{ts}] {line}")
                    f.flush()
        except Exception as e:
            logger.error(f"[{task_id}] 日志采集异常: {e}")
        
        exit_code = proc.returncode if proc.returncode is not None else -1
        
        footer = f"\n[{datetime.now()}] 进程退出 (exit_code={exit_code})\n"
        try:
            with open(log_file, 'a', encoding='utf-8') as f:
                f.write(footer)
                f.flush()
        except Exception:
            pass
        
        (self.pid_dir / f"{task_id}.pid").unlink(missing_ok=True)
        self._log_run_event(task_id, 'exited', proc.pid, exit_code=exit_code)
        
        logger.warning(f"[{task_id}] 进程退出 (exit_code={exit_code})")
    
    # ---- 事件日志（写MySQL） ----
    
    def _log_run_event(self, task_id: str, event: str, pid: int = None, exit_code: int = None):
        """记录任务运行事件到 MySQL sys_task_run_event"""
        try:
            from gs2026.dashboard2.services.task_event_log import log_task_event
            log_task_event(task_id=task_id, event=event, pid=pid, exit_code=exit_code)
        except Exception:
            pass
    
    def _log_crash(self, task_id: str, exit_code: int, error_msg: str):
        """记录崩溃信息到 MySQL sys_task_crash_log"""
        try:
            from gs2026.dashboard2.services.task_event_log import log_crash
            log_crash(
                task_id=task_id,
                crash_type='start_failed',
                exit_code=exit_code,
                error_msg=error_msg,
                last_log_lines=self._tail_log(task_id, 20)
            )
        except Exception:
            pass
    
    # ---- 状态查询 ----
    
    def _tail_log(self, task_id: str, n: int = 20) -> list:
        """读取日志最后N行"""
        log_file = self.log_dir / f"{task_id}.log"
        if not log_file.exists():
            return []
        try:
            lines = log_file.read_text(encoding='utf-8', errors='replace').split('\n')
            return lines[-n:]
        except Exception:
            return []
    
    def status(self, task_id: str) -> dict:
        """获取任务详细状态"""
        running = self.is_running(task_id)
        pid = self.get_pid(task_id)
        log_file = self.log_dir / f"{task_id}.log"
        
        result = {
            'task_id': task_id,
            'running': running,
            'pid': pid,
            'log_size_kb': round(log_file.stat().st_size / 1024, 1) if log_file.exists() else 0,
        }
        
        if running and pid:
            try:
                p = subprocess.run(
                    ['tasklist', '/FI', f'PID eq {pid}', '/FO', 'CSV', '/NH'],
                    capture_output=True, text=True, timeout=5,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )
                parts = [x.strip().strip('"') for x in p.stdout.strip().split(',')]
                if len(parts) >= 5:
                    mem_str = parts[4].replace(' K', '').replace(',', '').replace('"', '')
                    try:
                        result['memory_mb'] = int(mem_str) // 1024
                    except ValueError:
                        result['memory_mb'] = 0
            except Exception:
                result['memory_mb'] = 0
        
        return result
