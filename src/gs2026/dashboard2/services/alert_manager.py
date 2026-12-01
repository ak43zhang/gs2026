"""
统一告警管理器

告警通道：
1. 日志文件（始终记录）
2. MySQL sys_task_crash_log（崩溃时）
3. 前端通知（通过 Redis pub/sub 或文件标记）
4. 可选：企业微信 Webhook / 邮件
"""
import json
import time
import logging
import threading
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path

logger = logging.getLogger('scheduler.alert')


class AlertManager:
    """多通道告警管理器"""
    
    def __init__(self, redis_client=None, webhook_url=None, log_dir=None):
        self.redis = redis_client
        self.webhook_url = webhook_url  # 企业微信/钉钉 Webhook
        self.log_dir = Path(log_dir or Path(__file__).parent.parent.parent.parent / 'scripts' / 'logs')
        self.log_dir.mkdir(parents=True, exist_ok=True)
        
        # 告警去重：相同任务+相同级别 5分钟内不重复
        self._recent = {}  # (task_id, level) → timestamp
        self._dedup_sec = 300
    
    def send(self, task_id: str, message: str, level: str = "warning",
             details: dict = None):
        """发送告警
        
        Args:
            task_id: 任务ID
            message: 告警消息
            level: error / warning / info
            details: 附加信息
        """
        # 去重检查
        key = (task_id, level)
        now = time.time()
        if key in self._recent and now - self._recent[key] < self._dedup_sec:
            return  # 跳过重复告警
        self._recent[key] = now
        
        alert = {
            'task_id': task_id,
            'level': level,
            'message': message,
            'details': details or {},
            'timestamp': datetime.now().isoformat()
        }
        
        # 通道1：日志
        log_fn = logger.error if level == 'error' else (logger.warning if level == 'warning' else logger.info)
        log_fn(f"[ALERT][{task_id}] {message}")
        
        # 通道2：告警日志文件
        self._write_alert_log(alert)
        
        # 通道3：Redis pub/sub（前端可订阅）
        if self.redis:
            try:
                self.redis.publish('scheduler:alerts', json.dumps(alert, ensure_ascii=False))
            except Exception:
                pass
        
        # 通道4：Webhook（企业微信/钉钉）
        if self.webhook_url:
            threading.Thread(
                target=self._send_webhook,
                args=(alert,),
                daemon=True
            ).start()
    
    def _write_alert_log(self, alert):
        """写入告警日志文件"""
        try:
            log_file = self.log_dir / 'alerts.log'
            with open(log_file, 'a', encoding='utf-8') as f:
                f.write(json.dumps(alert, ensure_ascii=False) + '\n')
                f.flush()
        except Exception:
            pass
    
    def _send_webhook(self, alert):
        """发送 Webhook 告警"""
        if not self.webhook_url:
            return
        try:
            # 企业微信/钉钉格式
            content = f"【{alert['level'].upper()}】{alert['task_id']}: {alert['message']}"
            payload = json.dumps({
                'msgtype': 'text',
                'text': {'content': content}
            }).encode('utf-8')
            
            req = urllib.request.Request(
                self.webhook_url,
                data=payload,
                headers={'Content-Type': 'application/json'}
            )
            urllib.request.urlopen(req, timeout=10)
        except Exception as e:
            logger.error(f"Webhook 告警发送失败: {e}")
    
    def get_recent_alerts(self, limit=50) -> list:
        """读取最近告警"""
        log_file = self.log_dir / 'alerts.log'
        if not log_file.exists():
            return []
        try:
            lines = log_file.read_text(encoding='utf-8', errors='replace').strip().split('\n')
            alerts = []
            for line in lines[-limit:]:
                try:
                    alerts.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
            return list(reversed(alerts))
        except Exception:
            return []
