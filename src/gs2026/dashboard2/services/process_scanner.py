"""
Windows 进程扫描器 — 纯外部监听，不修改子进程代码

通过 tasklist / wmic 扫描 Windows 进程快照，结合 PID 文件
判断进程存活。不需要子进程发任何心跳信号。

防PID复用：通过进程名交叉验证。
防重复进程：扫描同脚本的多余进程并杀掉。
"""
import os
import subprocess
import time
import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger('scheduler.scanner')


# 每个任务对应的预期进程名（用于防PID复用）
PROCESS_NAME_MAP = {
    'monitor_stock':                  'python.exe',
    'monitor_bond':                   'python.exe',
    'monitor_industry':               'python.exe',
    'monitor_dp_signal':              'python.exe',
    'monitor_gp_zq_rising_signal':    'python.exe',
    'anomaly_analyzer':               'python.exe',
    'anomaly_correlator':             'python.exe',
}


class ProcessScanner:
    """Windows 进程扫描器
    
    三种扫描模式：
    1. tasklist   — 快速获取 PID+名称+内存（每15秒主扫描用）
    2. wmic       — 获取命令行（启动时防重复/防PID复用用）
    3. PID文件    — 知道期望哪些进程在跑
    """
    
    def __init__(self, pid_dir: str = None, log_dir: str = None):
        self.pid_dir = Path(pid_dir or Path(__file__).parent.parent.parent.parent / 'scripts' / 'pids')
        self.log_dir = Path(log_dir or Path(__file__).parent.parent.parent.parent / 'scripts' / 'logs')
        self.pid_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
    
    # ---- PID文件管理 ----
    
    def get_all_pid_files(self) -> dict:
        """扫描 PID 目录，返回 {task_id: pid}"""
        result = {}
        for pid_file in self.pid_dir.glob('*.pid'):
            try:
                task_id = pid_file.stem
                pid = int(pid_file.read_text().strip())
                result[task_id] = pid
            except Exception:
                continue
        return result
    
    def cleanup_orphan_pids(self) -> int:
        """清理孤儿PID文件（PID对应的进程已不存在）
        
        Returns:
            清理的数量
        """
        live_pids = self.query_windows_pid_set()
        cleaned = 0
        for pid_file in self.pid_dir.glob('*.pid'):
            try:
                pid = int(pid_file.read_text().strip())
                if pid not in live_pids:
                    logger.info(f"[{pid_file.stem}] 清理孤儿PID (pid={pid})")
                    pid_file.unlink()
                    cleaned += 1
            except Exception:
                pid_file.unlink(missing_ok=True)
                cleaned += 1
        return cleaned
    
    # ---- Windows 进程查询 ----
    
    def query_windows_processes(self) -> dict:
        """调用 tasklist 获取当前所有进程快照
        
        Returns:
            {pid(int): {'name': str, 'mem_kb': int}}
        """
        try:
            result = subprocess.run(
                ['tasklist', '/FO', 'CSV', '/NH'],
                capture_output=True, text=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            
            processes = {}
            for line in result.stdout.strip().split('\n'):
                if not line.strip():
                    continue
                parts = []
                in_quote = False
                current = ''
                for ch in line:
                    if ch == '"':
                        in_quote = not in_quote
                    elif ch == ',' and not in_quote:
                        parts.append(current)
                        current = ''
                    else:
                        current += ch
                parts.append(current)
                
                if len(parts) >= 4:
                    name = parts[0].strip('"').strip()
                    pid_str = parts[1].strip('"').strip()
                    mem_str = parts[4].strip('"').strip() if len(parts) > 4 else '0'
                    
                    try:
                        pid = int(pid_str)
                        mem_kb = int(mem_str.replace(',', '').replace(' K', '').replace('"', ''))
                    except ValueError:
                        continue
                    
                    if pid > 4:  # 跳过系统空闲进程等
                        processes[pid] = {'name': name, 'mem_kb': mem_kb}
            
            return processes
            
        except Exception as e:
            logger.error(f"tasklist 调用失败: {e}")
            return {}
    
    def query_windows_pid_set(self) -> set:
        """快速获取当前所有PID集合（用于孤儿检测）"""
        try:
            result = subprocess.run(
                ['tasklist', '/FO', 'CSV', '/NH'],
                capture_output=True, text=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            pids = set()
            for line in result.stdout.strip().split('\n'):
                if not line.strip():
                    continue
                parts = []
                in_quote = False
                current = ''
                for ch in line:
                    if ch == '"':
                        in_quote = not in_quote
                    elif ch == ',' and not in_quote:
                        parts.append(current)
                        current = ''
                    else:
                        current += ch
                parts.append(current)
                if len(parts) >= 2:
                    try:
                        pid = int(parts[1].strip('"').strip())
                        if pid > 4:
                            pids.add(pid)
                    except ValueError:
                        continue
            return pids
        except Exception:
            return set()
    
    def find_duplicate_processes(self, script_name: str, known_pids: set = None) -> list:
        """查找同一脚本的重复进程（PID文件之外的）
        
        Args:
            script_name: 脚本文件名，如 'monitor_stock.py'
            known_pids: 已注册的PID集合（这些不算重复）
        Returns:
            [(pid, command_line), ...]
        """
        known_pids = known_pids or set()
        try:
            result = subprocess.run(
                ['wmic', 'process', 'where', "name='python.exe'",
                 'get', 'ProcessId,CommandLine', '/FORMAT:CSV', '/NH'],
                capture_output=True, text=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            
            duplicates = []
            for line in result.stdout.strip().split('\n'):
                if not line.strip() or 'ProcessId' in line or 'Node' in line:
                    continue
                parts = line.split(',', 2)
                if len(parts) >= 3:
                    try:
                        pid = int(parts[1].strip())
                    except ValueError:
                        continue
                    
                    if pid in known_pids:
                        continue
                    
                    cmdline = parts[2].strip().strip('"')
                    if script_name in cmdline:
                        duplicates.append((pid, cmdline))
            
            return duplicates
        except Exception as e:
            logger.error(f"扫描重复进程失败: {e}")
            return []
    
    # ---- 批量扫描 ----
    
    def scan_all(self, task_pid_map: dict, name_hints: dict = None) -> dict:
        """扫描所有任务的进程状态
        
        Args:
            task_pid_map: {task_id: pid} 来自PID文件
            name_hints: {task_id: 'python.exe'} 进程名提示
        Returns:
            {task_id: {
                'alive': bool,
                'pid': int,
                'name': str | None,
                'name_matched': bool,
                'mem_mb': int,
                'pid_file_age': float  # PID文件年龄（秒）
            }}
        """
        name_hints = name_hints or {}
        all_procs = self.query_windows_processes()
        results = {}
        
        for task_id, pid in task_pid_map.items():
            hint = name_hints.get(task_id, 'python.exe')
            proc_info = all_procs.get(pid, {})
            
            pid_file = self.pid_dir / f"{task_id}.pid"
            pid_file_age = time.time() - pid_file.stat().st_mtime if pid_file.exists() else 0
            
            if not proc_info:
                results[task_id] = {
                    'alive': False,
                    'pid': pid,
                    'name': None,
                    'name_matched': False,
                    'mem_mb': 0,
                    'pid_file_age': round(pid_file_age, 0)
                }
                continue
            
            actual_name = proc_info['name']
            name_matched = hint.lower() in actual_name.lower()
            
            results[task_id] = {
                'alive': True,
                'pid': pid,
                'name': actual_name,
                'name_matched': name_matched,
                'mem_mb': proc_info['mem_kb'] // 1024,
                'pid_file_age': round(pid_file_age, 0)
            }
        
        return results
    
    def full_dedup_check(self, tasks_config: dict) -> list:
        """全量查重：对所有启用的任务检查是否有重复进程
        
        Args:
            tasks_config: {task_id: {'script': 'path/to/script.py'}}
        Returns:
            [(task_id, dup_pid, cmdline), ...] 发现的重复项
        """
        known_pids = set(self.get_all_pid_files().values())
        all_dups = []
        
        for task_id, cfg in tasks_config.items():
            script = cfg.get('script', '')
            script_name = Path(script).name
            dups = self.find_duplicate_processes(script_name, known_pids)
            for pid, cmdline in dups:
                all_dups.append((task_id, pid, cmdline))
                known_pids.add(pid)  # 避免同一进程被多个任务报告
        
        return all_dups
