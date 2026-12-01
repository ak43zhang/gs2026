"""
Dashboard2 配置
"""

import os
from pathlib import Path
from gs2026.utils import config_util

class Config:
    """基础配置"""
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-secret-key-dashboard2'
    
    # 模板自动重载（无需重启即可刷新模板）
    TEMPLATES_AUTO_RELOAD = True
    
    # 静态文件
    STATIC_FOLDER = 'static'
    TEMPLATE_FOLDER = 'templates'
    
    # API 配置
    API_BASE_URL = '/api'
    
    # 日志
    LOG_LEVEL = 'INFO'
    
    # Redis 配置（用于进程监控）
    REDIS_URL = 'redis://localhost:6379/0'
    
    # 进程监控配置
    PROCESS_MONITOR = {
        'enabled': True,
        'heartbeat_interval': 10,  # 心跳间隔（秒）
        'heartbeat_timeout': 30,   # 心跳超时（秒）
        'cleanup_days': 7         # 历史记录保留天数
    }
    
    # 加载统一配置
    _config = config_util.load_config()
    _dashboard_config = _config.get('dashboard', {})
    _mysql_config = _config.get('mysql', {})
    _redis_config = _config.get('common', {}).get('redis', {})
    
    # Flask服务器配置（从 dashboard/config.py 迁移，兼容旧代码）
    HOST = _dashboard_config.get('host', '0.0.0.0')
    PORT = _dashboard_config.get('port', 8080)
    DEBUG = _dashboard_config.get('debug', True)
    
    # MySQL配置
    MYSQL_HOST = _mysql_config.get('host', '192.168.0.103')
    MYSQL_PORT = _mysql_config.get('port', 3306)
    MYSQL_USER = _mysql_config.get('user', 'root')
    MYSQL_PASSWORD = _mysql_config.get('password', '123456')
    MYSQL_DATABASE = _mysql_config.get('database', 'gs')
    
    # SQLAlchemy 数据库 URI（兼容旧命名）
    MYSQL_URI = f"mysql+pymysql://{MYSQL_USER}:{MYSQL_PASSWORD}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DATABASE}?charset=utf8"
    SQLALCHEMY_DATABASE_URI = MYSQL_URI  # 兼容旧代码
    
    # Redis配置（兼容旧代码）
    REDIS_HOST = _redis_config.get('host', 'localhost')
    REDIS_PORT = _redis_config.get('port', 6379)
    REDIS_DB = 0
    REDIS_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
    
    # 进程管理配置（从 dashboard/config.py 迁移）
    PROCESS_CHECK_INTERVAL = 5  # 秒
    DATA_REFRESH_INTERVAL = _dashboard_config.get('refresh_interval', 30000)  # 毫秒
    USE_MYSQL = _dashboard_config.get('use_mysql', False)
