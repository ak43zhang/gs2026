# Dashboard 迁移重构方案

## 目标
彻底摆脱 `dashboard` 目录依赖，将所有功能迁移到 `dashboard2`，最终删除 `dashboard` 目录。

## 当前依赖分析

### dashboard2 对 dashboard 的依赖

| 依赖文件 | 被使用位置 | 用途 |
|---------|-----------|------|
| `dashboard/services/data_service.py` | `backtest.py`, `backtest_worker.py`, `monitor.py` | DataService 数据查询 |
| `dashboard/services/process_manager.py` | `analysis.py`, `collection.py` | ProcessManager 进程管理 |
| `dashboard/services/process_monitor_adapter.py` | `process_manager.py` | ProcessManagerWithMonitor 基类 |
| `dashboard/config.py` | `slow_log_storage.py` | Config 配置类 |

## 重构方案

### 阶段1：迁移 DataService（数据服务）

**文件**: `dashboard/services/data_service.py` → `dashboard2/services/data_service.py`

**修改点**:
1. 复制文件到新位置
2. 修改导入: `from ..config import Config` → `from gs2026.dashboard2.config import Config`
3. 修改 dashboard2 中的导入路径

**需要修改的文件**:
- `dashboard2/routes/backtest.py`
- `dashboard2/routes/backtest_worker.py`
- `dashboard2/routes/monitor.py`

### 阶段2：迁移 ProcessManager（进程管理）

**文件**: 
- `dashboard/services/process_manager.py` → `dashboard2/services/process_manager.py`
- `dashboard/services/process_monitor_adapter.py` → `dashboard2/services/process_monitor_adapter.py`

**修改点**:
1. 复制两个文件到新位置
2. 修改 process_manager.py 中的导入:
   - `from gs2026.dashboard.services.process_monitor_adapter import ProcessManagerWithMonitor`
   - → `from gs2026.dashboard2.services.process_monitor_adapter import ProcessManagerWithMonitor`
3. 修改 dashboard2 中的导入路径

**需要修改的文件**:
- `dashboard2/routes/analysis.py`
- `dashboard2/routes/collection.py`

### 阶段3：迁移 Config（配置类）

**方案选择**:

**方案A（推荐）**: 复用 dashboard2/config.py，添加缺失的配置项

`dashboard/config.py` 中的配置项与 `dashboard2/config.py` 对比：

| 配置项 | dashboard/config.py | dashboard2/config.py | 操作 |
|--------|---------------------|----------------------|------|
| SECRET_KEY | ✅ | ✅ | 已存在 |
| HOST/PORT | ✅ | ❌ | 添加 |
| DEBUG | ✅ | ❌ | 添加 |
| SQLALCHEMY_DATABASE_URI | ✅ | MYSQL_URI | 统一命名 |
| REDIS_HOST/PORT/DB | ✅ | REDIS_URL | 兼容处理 |
| PROCESS_CHECK_INTERVAL | ✅ | ❌ | 添加 |
| DATA_REFRESH_INTERVAL | ✅ | ❌ | 添加 |
| USE_MYSQL | ✅ | ❌ | 添加 |

**方案B**: 创建独立的 legacy_config.py（不推荐，增加维护成本）

### 阶段4：统一配置类

修改 `dashboard2/config.py`，添加缺失的配置项：

```python
class Config:
    # ... 现有配置 ...
    
    # 从 dashboard/config.py 迁移的配置
    HOST = _dashboard_config.get('host', '0.0.0.0')
    PORT = _dashboard_config.get('port', 5000)
    DEBUG = _dashboard_config.get('debug', True)
    
    # 统一命名（兼容旧代码）
    SQLALCHEMY_DATABASE_URI = MYSQL_URI
    
    # Redis 配置（兼容旧代码）
    REDIS_HOST = _redis_config.get('host', 'localhost')
    REDIS_PORT = _redis_config.get('port', 6379)
    REDIS_DB = 0
    
    # 进程管理配置
    PROCESS_CHECK_INTERVAL = 5
    DATA_REFRESH_INTERVAL = _dashboard_config.get('refresh_interval', 30000)
    USE_MYSQL = _dashboard_config.get('use_mysql', False)
```

## 详细实施步骤

### 步骤1：创建备份分支
```bash
git checkout -b backup/dashboard-before-migration
git checkout main
```

### 步骤2：迁移 DataService

1. 复制文件:
```bash
cp src/gs2026/dashboard/services/data_service.py src/gs2026/dashboard2/services/data_service.py
```

2. 修改新文件中的导入:
```python
# 修改前
from ..config import Config

# 修改后
from gs2026.dashboard2.config import Config
```

3. 修改 dashboard2 中的导入:
```python
# dashboard2/routes/backtest.py
# 修改前
from gs2026.dashboard.services.data_service import DataService

# 修改后
from gs2026.dashboard2.services.data_service import DataService

# dashboard2/routes/backtest_worker.py (2处)
# dashboard2/routes/monitor.py
# 同上
```

### 步骤3：迁移 ProcessManager

1. 复制文件:
```bash
cp src/gs2026/dashboard/services/process_monitor_adapter.py src/gs2026/dashboard2/services/
cp src/gs2026/dashboard/services/process_manager.py src/gs2026/dashboard2/services/
```

2. 修改 process_manager.py 中的导入:
```python
# 修改前
from gs2026.dashboard.services.process_monitor_adapter import ProcessManagerWithMonitor

# 修改后
from gs2026.dashboard2.services.process_monitor_adapter import ProcessManagerWithMonitor
```

3. 修改 dashboard2 中的导入:
```python
# dashboard2/routes/analysis.py
# dashboard2/routes/collection.py
# 修改前
from gs2026.dashboard.services.process_manager import process_manager

# 修改后
from gs2026.dashboard2.services.process_manager import process_manager
```

### 步骤4：统一配置类

修改 `src/gs2026/dashboard2/config.py`:

```python
"""
Dashboard2 配置
"""

import os
from pathlib import Path
from gs2026.utils import config_util

class Config:
    """基础配置"""
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-secret-key-dashboard2'
    
    # 模板自动重载
    TEMPLATES_AUTO_RELOAD = True
    
    # 静态文件
    STATIC_FOLDER = 'static'
    TEMPLATE_FOLDER = 'templates'
    
    # API 配置
    API_BASE_URL = '/api'
    
    # 日志
    LOG_LEVEL = 'INFO'
    
    # 加载统一配置
    _config = config_util.load_config()
    _dashboard_config = _config.get('dashboard', {})
    _mysql_config = _config.get('mysql', {})
    _redis_config = _config.get('common', {}).get('redis', {})
    
    # Flask服务器配置（从 dashboard/config.py 迁移）
    HOST = _dashboard_config.get('host', '0.0.0.0')
    PORT = _dashboard_config.get('port', 5000)
    DEBUG = _dashboard_config.get('debug', True)
    
    # MySQL配置
    MYSQL_HOST = _mysql_config.get('host', '192.168.0.102')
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
    
    # 进程监控配置
    PROCESS_MONITOR = {
        'enabled': True,
        'heartbeat_interval': 10,
        'heartbeat_timeout': 30,
        'cleanup_days': 7
    }
    
    # 进程管理配置（从 dashboard/config.py 迁移）
    PROCESS_CHECK_INTERVAL = 5
    DATA_REFRESH_INTERVAL = _dashboard_config.get('refresh_interval', 30000)
    USE_MYSQL = _dashboard_config.get('use_mysql', False)
```

### 步骤5：修改 slow_log_storage.py

```python
# dashboard2/services/slow_log_storage.py
# 修改前
from gs2026.dashboard.config import Config

# 修改后
from gs2026.dashboard2.config import Config
```

### 步骤6：测试验证

1. 启动 dashboard2 服务
2. 测试以下功能：
   - 监控数据查询（monitor）
   - 回溯分析（backtest）
   - 进程管理（collection/analysis 启动停止）
   - 慢日志存储

### 步骤7：删除 dashboard 目录

```bash
rm -rf src/gs2026/dashboard/
```

## 修改清单

### 新增文件（3个）
- `src/gs2026/dashboard2/services/data_service.py`
- `src/gs2026/dashboard2/services/process_manager.py`
- `src/gs2026/dashboard2/services/process_monitor_adapter.py`

### 修改文件（7个）
- `src/gs2026/dashboard2/config.py` - 添加兼容配置
- `src/gs2026/dashboard2/routes/monitor.py` - 修改导入
- `src/gs2026/dashboard2/routes/backtest.py` - 修改导入
- `src/gs2026/dashboard2/routes/backtest_worker.py` - 修改导入（2处）
- `src/gs2026/dashboard2/routes/analysis.py` - 修改导入
- `src/gs2026/dashboard2/routes/collection.py` - 修改导入
- `src/gs2026/dashboard2/services/slow_log_storage.py` - 修改导入

### 删除文件（整个目录）
- `src/gs2026/dashboard/` - 整个目录

## 风险评估

| 风险点 | 概率 | 影响 | 缓解措施 |
|--------|------|------|---------|
| 配置项遗漏 | 中 | 高 | 对比两个config.py的所有属性 |
| 循环导入 | 低 | 中 | 检查导入链，必要时延迟导入 |
| 功能异常 | 低 | 高 | 完整测试所有功能 |
| 进程管理失效 | 低 | 高 | 测试进程启动/停止/状态查询 |

## 回滚方案

如果出现问题，从备份分支恢复：
```bash
git checkout backup/dashboard-before-migration
```

## 实施建议

1. **分阶段实施**：每个阶段独立测试通过后再进行下一阶段
2. **保留备份**：创建备份分支后再开始
3. **完整测试**：每个阶段修改后测试相关功能
4. **代码审查**：修改完成后进行代码审查

## 预期收益

- 消除代码重复
- 统一项目结构
- 降低维护成本
- 减少困惑（两个dashboard目录）
