# 定时任务调度中心 — `/scheduler` 前端完整可行性方案

> **版本: v2.0**  
> **日期: 2026-12-02**  
> **状态: 方案审核中**  
> **相关文档:** v1.0 `docs/10-需求与方案/功能需求/定时任务调度系统设计方案.md` (2026-04-01)

---

## 修订说明

v2.0 是在 v1.0 基础上，根据用户 2026-12-01 提出的两个核心要求全面修订：
1. **任务注册表从 JSON 文件改为 MySQL 表**（系统表加 `sys_` 前缀）
2. **心跳模式不修改子进程代码**，改为 Windows 进程/服务监听

同时，v2.0 重点分析了用户关心的 `/scheduler` 前端页面（`scheduler.html` + `scheduler.js`）与新后端的兼容性，给出了完整的对接方案。

---

## 一、现状分析

### 1.1 `/scheduler` 路由与页面

| 项目 | 值 |
|------|-----|
| 路由 | `GET /scheduler` |
| 注册位置 | `app_factory.py` line 221 (`@app.route('/scheduler')`) |
| 模板文件 | `templates/scheduler.html` (30,839 字节 / ~860 行) |
| 前端脚本 | `static/js/scheduler.js` (31.4 KB / ~910 行) |
| 蓝图 API | `routes/scheduler.py` → `scheduler_bp` (prefix: `/api/scheduler`) |
| 蓝图注册 | `blueprint_registry.py` line 36（可选模块） |

### 1.2 前端页面结构（scheduler.html）

页面采用**独立全页**布局（非内嵌面板），包含以下区域：

```
┌─────────────────────────────────────────────────────────┐
│  ⏰ 调度中心                          [运行中] [启动][停止][刷新][新建]  │
├─────────────────────────────────────────────────────────┤
│  [总任务:0] [已启用:0] [运行中:0] [今日执行:0]           │
├─────────────────────────────────────────────────────────┤
│  📋 任务列表  │  🔗 调度链  │  📊 执行记录               │
├─────────────────────────────────────────────────────────┤
│  过滤器: [任务类型▼] [状态▼]                             │
│  ┌─────┬─────┬────┬────┬──────┬──────┬───┬────┐         │
│  │ID   │名称 │类型│触发器│状态│上次执行│次数│操作│         │
│  └─────┴─────┴────┴────┴──────┴──────┴───┴────┘         │
├─────────────────────────────────────────────────────────┤
│  🔗 调度链列表                          [+ 新建调度链]   │
│  [步骤1] → [步骤2] → [步骤3]                            │
└─────────────────────────────────────────────────────────┘
```

**三个标签页：**
- **任务列表** — 表格展示，支持按类型/状态过滤，操作：▶运行 / 编辑 / 启用-禁用 / 删除
- **调度链** — 可视化链式展示，支持创建/执行/删除
- **执行记录** — 表格展示，支持按任务过滤，操作：查看详情（含日志）

**统计卡片（4个）：** 总任务数、已启用、运行中、今日执行

### 1.3 前端 API 调用清单（scheduler.js）

| 方法 | 端点 | 用途 | 期望响应格式 |
|------|------|------|-------------|
| GET | `/api/scheduler/status` | 调度器运行状态 | `{code, message, data: {running, running_executions}}` |
| POST | `/api/scheduler/start` | 启动调度器 | `{code, message, data}` |
| POST | `/api/scheduler/stop` | 停止调度器 | `{code, message, data}` |
| GET | `/api/scheduler/jobs` | 任务列表（支持过滤） | `{code, message, data: {jobs: [...], total}}` |
| POST | `/api/scheduler/jobs` | 创建任务 | `{code, message, data: {job_id}}` |
| GET | `/api/scheduler/jobs/<id>` | 任务详情 | `{code, message, data: job}` |
| PUT | `/api/scheduler/jobs/<id>` | 更新任务 | `{code, message, data: {job_id}}` |
| DELETE | `/api/scheduler/jobs/<id>` | 删除任务 | `{code, message, data: {job_id}}` |
| POST | `/api/scheduler/jobs/<id>/toggle` | 启用/禁用 | `{code, message, data: {job_id, enabled}}` |
| POST | `/api/scheduler/jobs/<id>/run` | 立即执行 | `{code, message, data: {job_id, execution_id, status}}` |
| GET | `/api/scheduler/executions` | 执行记录列表 | `{code, message, data: {executions: [...], total}}` |
| GET | `/api/scheduler/executions/<id>` | 执行详情 | `{code, message, data: execution}` |
| GET | `/api/scheduler/chains` | 调度链列表 | `{code, message, data: {chains: [...]}}` |
| POST | `/api/scheduler/chains` | 创建调度链 | `{code, message, data: {job_id}}` |
| POST | `/api/scheduler/chains/<id>/run` | 执行调度链 | `{code, message, data: {chain_id, result}}` |

### 1.4 前端期望的 Job 对象字段

```javascript
{
    job_id: "monitor_stock",           // 字符串，任务唯一ID
    job_name: "股票实时采集",           // 字符串，显示名称
    job_type: "python_script",         // 字符串: redis_cache/dashboard_task/python_script/chain
    trigger_type: "cron",              // 字符串: cron/interval/date
    trigger_config: {                  // 对象（前端会遍历其属性）
        second: "0", minute: "30", hour: "9", day: "*", month: "*", day_of_week: "1-5"
    },
    job_config: {                      // 对象
        script_path: "src/gs2026/monitor/monitor_stock.py",
        function: "main",
        timeout: 3600,
        working_dir: "F:/pyworkspace2026/gs2026"
    },
    status: "enabled",                 // 字符串: enabled/disabled
    last_run_time: "2026-12-02T09:00:00+08:00",  // ISO字符串或null
    next_run_time: null,               // 字符串或null
    run_count: 0,                      // 数字
    description: "交易日9:00启动"
}
```

### 1.5 前端期望的 Execution 对象字段

```javascript
{
    execution_id: "abc123",
    job_id: "monitor_stock",
    trigger_type: "cron",
    start_time: "2026-12-02T09:00:00+08:00",
    end_time: null,
    duration_seconds: null,
    status: "running",                 // running/success/failed/error
    output_log: "日志内容..."
}
```

---

## 二、后端现状与差距分析

### 2.1 后端已实现的能力

**`routes/scheduler.py`（已重写）** — 提供两类端点：

**新端点（进程管理）：**
| 端点 | 实现 | 数据来源 |
|------|------|---------|
| `GET /api/scheduler/tasks` | ✅ | `SchedulerCenter.get_all_tasks_status()` → MySQL + 进程扫描 |
| `POST /api/scheduler/toggle` | ✅ | `SchedulerCenter.toggle_task()` → MySQL + 进程启停 |
| `POST /api/scheduler/restart` | ✅ | `SchedulerCenter.restart_task()` → 停+启 |
| `GET /api/scheduler/logs/<id>` | ✅ | `ProcessManager._tail_log()` → 日志文件 |
| `GET /api/scheduler/health` | ✅ | `SchedulerCenter.get_health()` |
| `GET /api/scheduler/crashes` | ✅ | `task_event_log.get_recent_crashes()` → MySQL |
| `GET /api/scheduler/alerts` | ✅ | `AlertManager.get_recent_alerts()` |

**兼容端点（旧 APScheduler 格式）：**
| 端点 | 实现 | 状态 |
|------|------|------|
| `GET /api/scheduler/status` | ✅ | 返回 `{code, message, data}` 格式 |
| `GET /api/scheduler/jobs` | ✅ | 从 `get_all_tasks_status()` 转换格式 |
| `GET /api/scheduler/jobs/<id>` | ❌ | **未实现** |
| `PUT /api/scheduler/jobs/<id>` | ❌ | **未实现** |
| `DELETE /api/scheduler/jobs/<id>` | ❌ | **未实现** |
| `POST /api/scheduler/jobs/<id>/toggle` | ❌ | **未实现**（有 `/toggle` 但参数不同） |
| `POST /api/scheduler/jobs/<id>/run` | ❌ | **未实现** |
| `GET /api/scheduler/executions` | ❌ | **未实现** |
| `GET /api/scheduler/executions/<id>` | ❌ | **未实现** |
| `GET /api/scheduler/chains` | ❌ | **未实现** |
| `POST /api/scheduler/chains` | ❌ | **未实现** |
| `POST /api/scheduler/chains/<id>/run` | ❌ | **未实现** |

### 2.2 差距总结

| 差距类别 | 数量 | 说明 |
|---------|------|------|
| **缺失 API 端点** | 11 个 | jobs CRUD、executions、chains 相关 |
| **响应字段不匹配** | 多处 | 新后端返回 `id/name/category/schedule`，前端期望 `job_id/job_name/job_type/trigger_config` |
| **调度链功能** | 完全缺失 | 无链创建/执行/删除 API |
| **执行记录** | 完全缺失 | MySQL 有 `sys_task_run_event` 表但无 API 查询 |
| **任务详情** | 缺失 | `GET /jobs/<id>` 未实现 |
| **统计卡片数据** | 部分缺失 | `/status` 只返回 running 计数，缺少今日执行等 |

---

## 三、可行性评估

### 3.1 结论：**完全可行，工作量可控**

评估依据：
1. **前端无需修改** — `scheduler.html` + `scheduler.js` 已有完整 UI 和交互逻辑，只需后端 API 对齐
2. **后端数据模型已就绪** — `sys_scheduler_task`、`sys_task_run_event`、`sys_task_crash_log` 三张表已设计完成
3. **进程管理核心能力已实现** — `ProcessManager`、`ProcessScanner`、`HeartbeatScanner`、`AlertManager` 均已编码完成
4. **唯一需要新增的是 API 适配层** — 将新后端的能力通过旧前端期望的格式暴露出去

### 3.2 风险点

| 风险 | 等级 | 缓解措施 |
|------|------|---------|
| `scheduler.js` 的任务类型（redis_cache/dashboard_task/python_script/chain）与新后端的 category（collection/analysis/other）映射关系需明确定义 | 低 | 做字段映射转换层 |
| 调度链功能前端有完整 UI 但后端完全缺失 | 中 | 基于 `sys_scheduler_task` 的 depends_on 和链式执行逻辑实现 |
| 执行记录的 `output_log` 需要实时采集 | 中 | 通过 `ProcessManager` 的 `_tail_log` 在任务结束时写入 MySQL |
| MySQL 网络不可达（已知问题） | 高 | 不影响前端开发，仅影响端到端联调 |

---

## 四、实施方案

### 4.1 架构总览

```
┌─────────────────────────────────────────────────────────────┐
│                    http://localhost:8080/scheduler           │
│                   scheduler.html + scheduler.js              │
│                                                             │
│  ┌────────────┐  ┌────────────┐  ┌──────────────────────┐   │
│  │ 任务列表    │  │ 调度链      │  │ 执行记录              │   │
│  │ 开关/重启   │  │ 可视化链    │  │ 详情+日志             │   │
│  └────────────┘  └────────────┘  └──────────────────────┘   │
└───────────────────────────┬─────────────────────────────────┘
                            │ fetch() JSON API
                            ▼
┌─────────────────────────────────────────────────────────────┐
│              routes/scheduler.py (Blueprint)                 │
│              url_prefix: /api/scheduler                      │
│                                                             │
│  ┌──────────────────────────────────────────────────────┐   │
│  │ 兼容层 (Compatibility Layer) — 适配前端期望格式       │   │
│  │  - 字段名映射: id→job_id, name→job_name              │   │
│  │  - 类型映射: category→job_type                         │   │
│  │  - 触发器格式: cron_expr→trigger_config 对象          │   │
│  │  - datetime→ISO字符串 +08:00                          │   │
│  └──────────────────────────────────────────────────────┘   │
└───────────────────────────┬─────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│              SchedulerCenter (scheduler_service.py)          │
│                                                             │
│  ┌────────────┐  ┌────────────┐  ┌──────────────────────┐   │
│  │ProcessMgr  │  │Heartbeat   │  │ AlertManager          │   │
│  │启停/查重   │  │Scanner     │  │ 告警                  │   │
│  └────────────┘  └────────────┘  └──────────────────────┘   │
│  ┌────────────┐  ┌────────────┐  ┌──────────────────────┐   │
│  │sys_        │  │APScheduler │  │ task_event_log        │   │
│  │scheduler   │  │cron触发    │  │ MySQL事件/崩溃日志     │   │
│  │task表      │  │            │  │                      │   │
│  └────────────┘  └────────────┘  └──────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
                            │
              ┌─────────────┼─────────────┐
              ▼             ▼             ▼
         ┌────────┐    ┌────────┐    ┌────────┐
         │ MySQL  │    │ Redis  │    │ 文件系统│
         │gs数据库 │    │6379    │    │pids/logs│
         └────────┘    └────────┘    └────────┘
```

### 4.2 API 端点实现优先级

#### Phase 1：核心读写（必须，优先级 P0）

这些端点是 `scheduler.js` 页面加载和基本操作所必需的：

| 端点 | 实现策略 | 说明 |
|------|---------|------|
| `GET /api/scheduler/status` | **已有** | 补充 `running_executions` 和 `total/enabled` 统计 |
| `GET /api/scheduler/jobs` | **增强** | 字段名映射 + trigger_config 对象化 + 补充 `pid/memory_mb/running` |
| `GET /api/scheduler/jobs/<id>` | **新增** | 单任务详情 |
| `POST /api/scheduler/jobs/<id>/toggle` | **新增** | 映射到 `SchedulerCenter.toggle_task()` |
| `POST /api/scheduler/jobs/<id>/run` | **新增** | 映射到 `ProcessManager.start_task()` |

#### Phase 2：任务生命周期（重要，优先级 P1）

| 端点 | 实现策略 | 说明 |
|------|---------|------|
| `PUT /api/scheduler/jobs/<id>` | **新增** | 更新任务 cron/超时/描述等 |
| `DELETE /api/scheduler/jobs/<id>` | **新增** | 停止进程 + 软删除（标记 disabled） |
| `POST /api/scheduler/jobs` | **增强** | 支持前端提交的 `job_type` 格式 |

#### Phase 3：执行记录（重要，优先级 P1）

| 端点 | 实现策略 | 说明 |
|------|---------|------|
| `GET /api/scheduler/executions` | **新增** | 查询 `sys_task_run_event` + `sys_task_crash_log` |
| `GET /api/scheduler/executions/<id>` | **新增** | 单条记录详情 + 日志 tail |

#### Phase 4：调度链（增强，优先级 P2）

| 端点 | 实现策略 | 说明 |
|------|---------|------|
| `GET /api/scheduler/chains` | **增强** | 查询 `depends_on` 非空的 task 作为链 |
| `POST /api/scheduler/chains` | **新增** | 创建链（写入 depends_on + next_job_ids） |
| `POST /api/scheduler/chains/<id>/run` | **新增** | 按依赖顺序依次启动 |

#### Phase 5：调度器启停（可选，优先级 P2）

| 端点 | 实现策略 | 说明 |
|------|---------|------|
| `POST /api/scheduler/start` | **增强** | 启动 APScheduler + HeartbeatScanner |
| `POST /api/scheduler/stop` | **增强** | 关闭 APScheduler + HeartbeatScanner |

### 4.3 关键字段映射表

后端（MySQL `sys_scheduler_task`）→ 前端（`scheduler.js` 期望）：

| 后端字段 | 前端字段 | 转换逻辑 |
|---------|---------|---------|
| `id` | `job_id` | 直接映射 |
| `name` | `job_name` | 直接映射 |
| `category` | `job_type` | `collection`→`python_script`, `analysis`→`python_script`, `other`→`dashboard_task` |
| `cron_expr` | `trigger_config` | `"0 9 * * 1-5"` → `{second:"0", minute:"9", hour:"*", ...}` |
| `enabled` | `status` | `1`→`"enabled"`, `0`→`"disabled"` |
| `script_path` | `job_config.script_path` | 直接映射 |
| `module_name` | `job_config.function` | 取 basename 作为函数名 |
| `timeout_sec` | `job_config.timeout` | 直接映射 |
| `depends_on` | `job_config.next_job_ids` | 字符串 → `[depends_on]` 数组 |

### 4.4 新增/增强的 API 端点详细设计

#### 4.4.1 `GET /api/scheduler/jobs`（增强）

```python
# 在 routes/scheduler.py 中增强 list_jobs_compat()
# 核心转换逻辑：

def _to_frontend_job(task_dict, running_info):
    """将 MySQL 任务记录转换为前端期望的 job 对象"""
    cron_parts = task_dict['cron_expr'].split()
    return {
        'job_id': task_dict['id'],
        'job_name': task_dict['name'],
        'job_type': _category_to_job_type(task_dict['category']),
        'trigger_type': 'cron',
        'trigger_config': {
            'second': cron_parts[0] if len(cron_parts) > 0 else '0',
            'minute': cron_parts[1] if len(cron_parts) > 1 else '*',
            'hour': cron_parts[2] if len(cron_parts) > 2 else '*',
            'day': cron_parts[3] if len(cron_parts) > 3 else '*',
            'month': cron_parts[4] if len(cron_parts) > 4 else '*',
            'day_of_week': cron_parts[5] if len(cron_parts) > 5 else '*'
        },
        'job_config': {
            'script_path': task_dict['script_path'],
            'function': Path(task_dict['module_name']).stem,  # 模块basename作为函数名
            'timeout': task_dict['timeout_sec'],
            'working_dir': str(PROJECT_ROOT)
        },
        'status': 'enabled' if task_dict['enabled'] else 'disabled',
        'running': running_info.get('running', False),
        'pid': running_info.get('pid'),
        'memory_mb': running_info.get('memory_mb'),
        'last_run_time': _format_datetime(task_dict.get('last_started_at')),
        'next_run_time': None,  # APScheduler 可后续补充
        'run_count': 0,  # 可从 sys_task_run_event 聚合
        'description': task_dict.get('description', '')
    }
```

#### 4.4.2 `GET /api/scheduler/executions`（新增）

```python
@scheduler_bp.route('/executions', methods=['GET'])
def list_executions():
    """查询执行记录（合并运行事件 + 崩溃日志）"""
    job_id = request.args.get('job_id')
    limit = int(request.args.get('limit', 50))
    
    # 从 MySQL 查询
    # 1. sys_task_run_event → 正常执行记录
    # 2. sys_task_crash_log  → 崩溃记录（转为 failed 状态）
    # 合并排序后返回
    
    executions = []
    # ... 查询 + 合并逻辑
    return jsonify({'code': 200, 'message': 'success', 'data': {'executions': executions}})
```

#### 4.4.3 `POST /api/scheduler/jobs/<id>/toggle`（新增）

```python
@scheduler_bp.route('/jobs/<job_id>/toggle', methods=['POST'])
def toggle_job_compat(job_id):
    """兼容旧接口：开关任务"""
    data = request.get_json() or {}
    enabled = data.get('enabled', True)
    # 映射到 SchedulerCenter.toggle_task()
    result = scheduler_center.toggle_task(job_id, enabled)
    return jsonify({'code': 200 if result['success'] else 404, 
                    'message': result.get('error', 'ok'),
                    'data': {'job_id': job_id, 'enabled': enabled}})
```

#### 4.4.4 调度链实现策略

调度链有两种实现方式：

**方式 A（轻量）：** 利用现有 `depends_on` 字段
- `depends_on` 存储前置任务 ID
- 创建链时：将 `depends_on` 写入 MySQL
- 执行链时：按拓扑顺序依次调用 `restart_task()`
- 优点：改动最小，复用现有表结构

**方式 B（完整）：** 新增 `sys_chain_step` 表
- 支持多步骤链、分支、条件
- 优点：功能完整；缺点：新增表结构

**推荐方式 A** — 在 Phase 4 实现。

### 4.5 monitor.html 内嵌面板 vs scheduler.html 独立页面

| 对比项 | monitor.html 内嵌面板 | scheduler.html 独立页面 |
|--------|----------------------|------------------------|
| **定位** | 快速概览 + 操作入口 | 完整调度管理控制台 |
| **任务展示** | 采集/分析两栏 Tab | 单一任务表格 + 过滤器 |
| **操作** | 开关 / 重启 / 看日志 | 全 CRUD + 调度链 + 执行记录 |
| **URL** | `http://localhost:8080/monitor#scheduler` | `http://localhost:8080/scheduler` |
| **数据来源** | `/api/scheduler/tasks` (新) | `/api/scheduler/jobs` (旧兼容) |
| **设计状态** | ✅ 已实现 | ⚠️ 后端 API 待补齐 |

**建议：两个页面并行维护**
- monitor.html 内嵌面板 → 面向日常运维（看状态、开关、重启）
- scheduler.html 独立页面 → 面向配置管理（增删改任务、看执行记录、建调度链）
- 两者共享同一套后端 `SchedulerCenter`，数据一致

---

## 五、实施步骤

### Step 1：增强 `routes/scheduler.py`（1-2 小时）

在现有 `scheduler.py` 中补充缺失的 API 端点，重点是：
1. `_to_frontend_job()` 字段映射函数
2. `GET /jobs/<id>` — 单任务详情
3. `POST /jobs/<id>/toggle` — 兼容旧参数格式
4. `POST /jobs/<id>/run` — 立即执行
5. `PUT /jobs/<id>` — 更新任务
6. `DELETE /jobs/<id>` — 删除/禁用任务
7. `GET /executions` + `GET /executions/<id>` — 执行记录
8. `GET/POST /chains` + `POST /chains/<id>/run` — 调度链

### Step 2：补充执行记录写入（1 小时）

在 `ProcessManager` 和 `task_event_log.py` 中：
1. 任务启动时写入 `sys_task_run_event`（event='started', pid=xxx）
2. 任务退出时写入（event='exited'/'crashed', exit_code=xxx, elapsed_seconds=xxx）
3. 崩溃时写入 `sys_task_crash_log`
4. 任务启动/退出时更新 `sys_scheduler_task.last_started_at/last_stopped_at`

### Step 3：MySQL 建表（网络恢复后，5 分钟）

```bash
cd F:\pyworkspace2026\gs2026
.venv\Scripts\python.exe scripts\init_scheduler_tables.py
```

### Step 4：端到端联调（30 分钟）

1. 启动 app.py → 检查 `SCHEDULER` 是否挂载到 `app.config`
2. 访问 `http://localhost:8080/scheduler`
3. 验证：任务列表加载 → 开关任务 → 重启任务 → 查看执行记录
4. 验证：monitor.html 内嵌面板同步更新

### Step 5：文档同步更新

本方案文档每次变更需：
1. 更新版本号和变更说明
2. 同步更新代码注释中的文档引用
3. Git commit 时标注文档版本

---

## 六、文件清单（开发+文档同步）

### 6.1 代码文件

| 文件 | 操作 | 说明 |
|------|------|------|
| `src/gs2026/dashboard2/routes/scheduler.py` | **修改** | 补充缺失的 11 个 API 端点 + 字段映射 |
| `src/gs2026/dashboard2/services/scheduler_service.py` | **修改** | 补充 `get_all_tasks_status()` 字段丰富、`execute_job_now()` |
| `src/gs2026/dashboard2/services/task_event_log.py` | **修改** | 补充 `get_recent_executions()`、`get_execution_detail()` |
| `src/gs2026/dashboard2/services/process_manager.py` | **修改** | 启动/退出时写入 MySQL 事件日志 |
| `src/gs2026/dashboard2/core/initializer.py` | **已完成** | `init_scheduler_service()` 已写入 |
| `src/gs2026/dashboard2/templates/scheduler.html` | **不变** | 前端页面无需修改 |
| `src/gs2026/dashboard2/static/js/scheduler.js` | **不变** | 前端脚本无需修改 |
| `src/gs2026/dashboard2/templates/monitor.html` | **已完成** | 内嵌面板已写入 |
| `scripts/init_scheduler_tables.py` | **已完成** | 建表脚本 |

### 6.2 文档文件

| 文件 | 操作 |
|------|------|
| `docs/10-需求与方案/功能需求/定时任务调度中心-scheduler前端可行性方案.md` | **新建**（本文件） |

---

## 七、版本迭代日志

| 版本 | 日期 | 变更内容 | 作者 |
|------|------|---------|------|
| v1.0 | 2026-04-01 | 初始版本：APScheduler + JSON 任务配置 + 子进程心跳 | — |
| v2.0 | 2026-12-02 | 全面修订：MySQL `sys_` 表 + 纯外部进程监听 + `/scheduler` 前端兼容性分析 + 完整实施方案 | AI Assistant |

---

## 八、附录

### 附录 A：`scheduler.js` 完整 API 调用序列

```
页面加载
  ├── GET /api/scheduler/status          → 更新顶部状态指示器 + 统计卡片
  ├── GET /api/scheduler/jobs            → 渲染任务列表表格
  ├── GET /api/scheduler/executions      → 渲染执行记录表格
  └── GET /api/scheduler/chains          → 渲染调度链列表

用户操作
  ├── 点击"启动" → POST /api/scheduler/start
  ├── 点击"停止" → POST /api/scheduler/stop
  ├── 点击"刷新" → 重新加载全部数据
  ├── 点击"新建任务" → 打开模态框 → POST /api/scheduler/jobs
  ├── 点击"编辑" → 打开模态框（填充数据）→ PUT /api/scheduler/jobs/<id>
  ├── 点击"▶" → POST /api/scheduler/jobs/<id>/run
  ├── 点击"启用/禁用" → POST /api/scheduler/jobs/<id>/toggle
  ├── 点击"删除" → DELETE /api/scheduler/jobs/<id>
  ├── 点击"详情" → GET /api/scheduler/executions/<id>
  ├── 点击"新建调度链" → 打开模态框 → POST /api/scheduler/chains
  ├── 点击"执行链" → POST /api/scheduler/chains/<id>/run
  └── 点击"删除链" → DELETE /api/scheduler/jobs/<chain_id>

定时轮询（每 10 秒）
  └── 根据当前标签页刷新对应数据
```

### 附录 B：后端数据流图

```
[scheduler.js] 
    │ fetch()
    ▼
[routes/scheduler.py] 
    │ _to_frontend_job() 格式转换
    ▼
[SchedulerCenter]
    │
    ├──→ MySQL (sys_scheduler_task)        — 任务配置
    ├──→ MySQL (sys_task_run_event)        — 执行记录
    ├──→ MySQL (sys_task_crash_log)        — 崩溃记录
    ├──→ ProcessManager                    — 进程启停
    ├──→ ProcessScanner                    — Windows 进程扫描
    ├──→ HeartbeatScanner                  — 15秒存活检查
    ├──→ AlertManager                      — 多通道告警
    └──→ APScheduler                       — cron 触发
              │
              ▼
         [采集/分析子进程] (scripts/pids/*.pid + scripts/logs/*.log)
```

### 附录 C：MySQL 表结构（已设计，待建表）

```sql
-- 任务注册表
sys_scheduler_task: id, name, category, script_path, module_name, cron_expr,
                    description, enabled, auto_restart, timeout_sec,
                    heartbeat_timeout_sec, max_retry, retry_delay_sec,
                    depends_on, sort_order, created_at, updated_at,
                    last_started_at, last_stopped_at, last_heartbeat_at

-- 运行事件日志
sys_task_run_event: id, task_id, event, pid, exit_code, created_at

-- 崩溃详情记录
sys_task_crash_log: id, task_id, crash_type, exit_code, elapsed_seconds,
                    last_log_lines, auto_restarted, created_at
```
