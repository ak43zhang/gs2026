"""
任务事件/崩溃日志服务 — 写 MySQL sys_ 表
供 ProcessManager 和 HeartbeatScanner 调用
"""
import logging
from datetime import datetime
from sqlalchemy import text, insert
from typing import Optional

logger = logging.getLogger('scheduler.events')


def log_task_event(task_id: str, event: str, pid: int = None, exit_code: int = None):
    """记录任务运行事件到 sys_task_run_event
    
    Args:
        task_id: 任务ID
        event: started / exited / restarted / stopped / crashed
        pid: 进程ID
        exit_code: 退出码
    """
    try:
        from gs2026.utils.mysql_util import create_engine
        engine = create_engine('mysql+pymysql://root:123456@192.168.0.101:3306/gs', pool_recycle=3600)
        with engine.connect() as conn:
            conn.execute(text(
                "INSERT INTO sys_task_run_event (task_id, event, pid, exit_code) "
                "VALUES (:tid, :evt, :pid, :ec)"
            ), {'tid': task_id, 'evt': event, 'pid': pid, 'ec': exit_code})
            conn.commit()
    except Exception as e:
        logger.warning(f"写任务事件日志失败: {e}")


def log_crash(task_id: str, crash_type: str, exit_code: int = None,
              error_msg: str = None, last_log_lines: list = None,
              auto_restarted: bool = False, elapsed_seconds: float = None):
    """记录崩溃到 sys_task_crash_log
    
    Args:
        task_id: 任务ID
        crash_type: 崩溃类型（process_exited / heartbeat_timeout / pid_reused / start_failed）
        exit_code: 退出码
        error_msg: 错误信息
        last_log_lines: 最后N行日志
        auto_restarted: 是否已自动重启
        elapsed_seconds: 运行时长（秒）
    """
    try:
        from gs2026.utils.mysql_util import create_engine
        engine = create_engine('mysql+pymysql://root:123456@192.168.0.101:3306/gs', pool_recycle=3600)
        with engine.connect() as conn:
            conn.execute(insert("sys_task_crash_log").values(
                task_id=task_id,
                crash_type=crash_type,
                exit_code=exit_code,
                elapsed_seconds=elapsed_seconds,
                last_log_lines=last_log_lines or [],
                auto_restarted=1 if auto_restarted else 0
            ))
            # 同步写事件
            conn.execute(text(
                "INSERT INTO sys_task_run_event (task_id, event, exit_code) "
                "VALUES (:tid, 'crashed', :ec)"
            ), {'tid': task_id, 'ec': exit_code})
            conn.commit()
    except Exception as e:
        logger.warning(f"写崩溃日志失败: {e}")


def get_recent_crashes(limit: int = 50) -> list:
    """查询最近的崩溃记录
    
    Returns:
        [{task_id, crash_type, exit_code, elapsed_seconds, created_at, last_log_lines}, ...]
    """
    try:
        from gs2026.utils.mysql_util import create_engine
        engine = create_engine('mysql+pymysql://root:123456@192.168.0.101:3306/gs', pool_recycle=3600)
        with engine.connect() as conn:
            rows = conn.execute(text(
                f"SELECT task_id, crash_type, exit_code, elapsed_seconds, created_at, last_log_lines "
                f"FROM sys_task_crash_log ORDER BY created_at DESC LIMIT {limit}"
            )).fetchall()
            
            result = []
            for r in rows:
                result.append({
                    'task_id': r[0],
                    'crash_type': r[1],
                    'exit_code': r[2],
                    'elapsed_seconds': r[3],
                    'created_at': r[4].isoformat() if r[4] else None,
                    'last_log_lines': r[5] if r[5] else []
                })
            return result
    except Exception as e:
        logger.warning(f"查询崩溃记录失败: {e}")
        return []
