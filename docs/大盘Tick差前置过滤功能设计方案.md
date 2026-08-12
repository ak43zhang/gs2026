# 大盘Tick差前置过滤功能设计方案

## 1. 需求概述

### 1.1 背景
在股票上攻排行、债券上攻排行、股债交集回溯功能中，增加大盘Tick差前置过滤条件。只有当大盘Tick差满足阈值时，才展示数据；否则全部屏蔽。

### 1.2 核心逻辑
大盘Tick差是**前置门槛条件**，不是普通过滤条件：
- **不满足**（tick_diff < 0）：所有数据屏蔽，返回空结果
- **满足**（tick_diff >= 0）：正常走原有过滤流程

### 1.3 涉及数据表

| 表名 | 用途 | 关键字段 |
|------|------|----------|
| `monitor_gp_apqd_{date}` | 股票大盘数据 | `tick_diff` |
| `monitor_zq_apqd_{date}` | 债券大盘数据 | `tick_diff` |

## 2. 功能设计

### 2.1 影响范围

| 功能模块 | 股票大盘表 | 债券大盘表 | 行为 |
|----------|------------|------------|------|
| 股票上攻排行 | `monitor_gp_apqd_{date}` | - | 股票tick_diff<0则股票数据全屏蔽 |
| 债券上攻排行 | - | `monitor_zq_apqd_{date}` | 债券tick_diff<0则债券数据全屏蔽 |
| 股债交集回溯 | `monitor_gp_apqd_{date}` | `monitor_zq_apqd_{date}` | 任一大盘条件不满足则交集为空 |

### 2.2 配置字段设计

```python
# FilterConfig 新增字段
stock_market_tick_diff_filter: bool = False   # 股票是否启用大盘tick差过滤
bond_market_tick_diff_filter: bool = False    # 债券是否启用大盘tick差过滤

# 阈值配置（预留扩展，当前硬编码为0）
stock_market_tick_diff_threshold: float = 0.0  # 股票阈值，默认0
bond_market_tick_diff_threshold: float = 0.0   # 债券阈值，默认0
```

### 2.3 过滤器设计

新增 `MarketTickDiffGuard` 类（`filters.py`）：

```python
class MarketTickDiffGuard:
    """
    大盘Tick差前置守卫
    
    不是普通Filter，而是在Pipeline执行前检查大盘条件。
    如果tick_diff < threshold，直接返回空结果，跳过所有后续过滤。
    """
    
    def __init__(self, asset_type: str, date: str, threshold: float = 0.0):
        self.asset_type = asset_type  # 'stock' | 'bond'
        self.date = date
        self.threshold = threshold
    
    def check(self) -> Tuple[bool, Optional[str]]:
        """
        检查大盘条件
        
        Returns:
            (passed, reason) 
            passed: True=条件满足，False=条件不满足
            reason: 不满足时的原因说明
        """
        # 查询大盘表获取tick_diff
        # 返回 tick_diff >= threshold 的结果
        pass
```

### 2.4 Pipeline集成方案

**方案A：Pipeline前置检查（推荐）**

在 `UnifiedPipeline.filter_stocks()` / `filter_bonds()` 入口处：

```python
def filter_stocks(self, data: List[Dict]) -> List[Dict]:
    # 前置检查：大盘Tick差
    if self.config.stock_market_tick_diff_filter:
        guard = MarketTickDiffGuard('stock', self.date)
        passed, reason = guard.check()
        if not passed:
            logger.info(f"[大盘守卫] 股票数据被屏蔽: {reason}")
            return []  # 直接返回空列表
    
    # 正常过滤流程
    return self._execute_pipeline(data, self._build_stock_pipeline())
```

**方案B：独立API层检查**

在 `monitor.py` 的 `/attack-ranking/stock` 路由中：

```python
@monitor_bp.route('/attack-ranking/stock')
def get_stock_attack_ranking():
    # 前置检查
    if config.stock_market_tick_diff_filter:
        tick_diff = query_market_tick_diff('stock', date)
        if tick_diff < 0:
            return jsonify({'data': [], 'blocked_reason': '大盘Tick差<0'})
    
    # 正常流程
    ...
```

**推荐方案A**：在Pipeline层统一处理，避免每个路由都写重复代码。

### 2.5 前端设计

**股票过滤面板**（`monitor.html`）：
```html
<div class="filter-group">
    <label class="filter-label">大盘条件</label>
    <label class="checkbox-label">
        <input type="checkbox" id="stockMarketTickDiffFilter">
        启用大盘Tick差过滤（tick_diff<0时屏蔽全部）
    </label>
</div>
```

**债券过滤面板**（`monitor.html`）：
```html
<div class="filter-group">
    <label class="filter-label">大盘条件</label>
    <label class="checkbox-label">
        <input type="checkbox" id="bondMarketTickDiffFilter">
        启用大盘Tick差过滤（tick_diff<0时屏蔽全部）
    </label>
</div>
```

**股债交集回溯**（`backtrace.html`）：
- 股票部分：复用 `stockMarketTickDiffFilter`
- 债券部分：复用 `bondMarketTickDiffFilter`

## 3. 实施步骤

### 3.1 后端实施

| 序号 | 文件 | 修改内容 |
|------|------|----------|
| 1 | `filters.py` | 新增 `MarketTickDiffGuard` 类 |
| 2 | `config.py` | 新增配置字段 `stock_market_tick_diff_filter`, `bond_market_tick_diff_filter` |
| 3 | `config.py` | `from_dict`/`to_dict`/`is_active` 方法更新 |
| 4 | `pipeline.py` | `filter_stocks`/`filter_bonds` 添加入口检查 |
| 5 | `data_service.py` | 新增 `get_market_tick_diff(asset_type, date)` 方法 |

### 3.2 前端实施

| 序号 | 文件 | 修改内容 |
|------|------|----------|
| 1 | `monitor.html` | 股票过滤面板添加 `stockMarketTickDiffFilter` checkbox |
| 2 | `monitor.html` | 债券过滤面板添加 `bondMarketTickDiffFilter` checkbox |
| 3 | `monitor.html` | `STOCK_FILTERS`/`BOND_FILTERS` 添加新条件定义 |
| 4 | `monitor.html` | `saveMonitorFiltersForBacktrace` 添加新字段保存 |
| 5 | `backtrace.html` | 股票/债券过滤配置区域添加对应checkbox |
| 6 | `backtrace.js` | `getStockConfig`/`getBondConfig` 添加新字段读取 |

### 3.3 验证测试

| 场景 | 预期结果 |
|------|----------|
| 股票tick_diff=-5，过滤启用 | 股票上攻排行返回空数据 |
| 股票tick_diff=5，过滤启用 | 正常走股票过滤条件 |
| 股票tick_diff=-5，过滤禁用 | 正常走股票过滤条件（不检查大盘） |
| 债券tick_diff=-3，过滤启用 | 债券上攻排行返回空数据 |
| 股债回溯，股票tick_diff<0 | 股票部分为空，交集为空 |
| 股债回溯，债券tick_diff<0 | 债券部分为空，交集为空 |

## 4. 扩展性设计

### 4.1 预留扩展点

```python
# 未来可扩展为大盘条件组合
class MarketConditionsGuard:
    """大盘条件组合守卫"""
    
    CONDITIONS = {
        'tick_diff': {'table': 'apqd', 'field': 'tick_diff', 'default_threshold': 0},
        'volume_ratio': {'table': 'apqd', 'field': 'volume_ratio', 'default_threshold': 1.0},
        'index_change': {'table': 'apqd', 'field': 'index_change', 'default_threshold': 0},
        # 后续可添加更多...
    }
```

### 4.2 配置扩展

```python
# 未来可支持多条件组合
stock_market_conditions: Dict[str, Any] = {
    'tick_diff': {'enabled': True, 'threshold': 0, 'operator': '>='},
    'volume_ratio': {'enabled': False, 'threshold': 1.0, 'operator': '>='},
}
```

## 5. 风险与注意事项

| 风险 | 应对措施 |
|------|----------|
| 大盘表数据缺失 | 守卫检查失败时默认通过（不屏蔽），记录warning日志 |
| 高频查询大盘表 | 添加Redis缓存，5秒内重复请求复用结果 |
| 与现有条件混淆 | 前端明确标注"前置条件"，与普通过滤条件区分 |

## 6. 决策确认

请确认以下设计决策：

1. **方案选择**：采用方案A（Pipeline前置检查）还是方案B（API层检查）？
2. **阈值配置**：当前硬编码为0，是否需要前端可配置阈值？
3. **开关粒度**：股票和债券分别控制，还是统一控制？
4. **失败策略**：大盘表查询失败时，默认通过还是默认屏蔽？

确认后进入实施阶段。
