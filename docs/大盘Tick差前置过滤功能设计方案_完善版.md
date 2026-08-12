# 大盘Tick差前置过滤功能设计方案（完善版）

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
| 股债交集回溯 | `monitor_gp_apqd_{date}` | `monitor_zq_apqd_{date}` | 股票/债券大盘条件**独立控制**，任一不满足则对应部分为空 |

### 2.2 关键决策确认

| 决策项 | 选择 | 说明 |
|--------|------|------|
| 集成方案 | **方案A：Pipeline前置检查** | 统一在Pipeline层处理，避免路由重复代码 |
| 阈值配置 | **硬编码为0** | 当前tick_diff<0为屏蔽条件，后续可扩展为可配置 |
| 开关粒度 | **股票/债券分别控制** | 股债交集回溯可只开债券大盘条件，不开股票 |
| 失败策略 | **默认通过** | 大盘表查询失败时不屏蔽，记录warning日志 |

### 2.3 配置字段设计

```python
# FilterConfig 新增字段
stock_market_tick_diff_filter: bool = False   # 股票是否启用大盘tick差过滤
bond_market_tick_diff_filter: bool = False    # 债券是否启用大盘tick差过滤

# 阈值配置（预留扩展，当前硬编码为0）
stock_market_tick_diff_threshold: float = 0.0  # 股票阈值，默认0
bond_market_tick_diff_threshold: float = 0.0   # 债券阈值，默认0
```

### 2.4 过滤器设计

新增 `MarketTickDiffGuard` 类（`filters.py`）:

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

### 2.5 Pipeline集成方案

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

## 3. UI布局设计

### 3.1 过滤条件分组原则

**三层结构，用横线区分：**

```
┌─────────────────────────────────────┐
│  📊 大盘条件                         │  ← 第1层：大盘级别
│  ☐ 启用股票大盘Tick差过滤           │
│  ☐ 启用债券大盘Tick差过滤           │
├─────────────────────────────────────┤  ← 横线分隔
│  🏭 板块条件                         │  ← 第2层：板块/行业级别
│  仅行业次数前N [全部 ▼]             │
│  仅行业涨幅前N [全部 ▼]             │
│  ...                                │
├─────────────────────────────────────┤  ← 横线分隔
│  📈 个股条件                         │  ← 第3层：个股级别
│  涨跌幅区间 [    ] ~ [    ]         │
│  1分钟涨幅区间 [    ] ~ [    ]      │
│  ...                                │
└─────────────────────────────────────┘
```

### 3.2 股票 vs 债券条件顺序对齐

**股票过滤条件顺序（monitor.html）：**

```
========== 大盘条件 ==========
1. 启用股票大盘Tick差过滤 (checkbox)

========== 板块条件 ==========
2. 仅行业次数前N (select)
3. 仅行业涨幅前N (select)
4. 仅前N区间次数 (select)
5. 仅前N次数 (select)

========== 个股条件 ==========
6. 涨跌幅区间 min/max (range)
7. 1分钟涨幅区间 min/max (range)
8. 仅1分钟金额前N (number)
9. 转债模式 (checkbox)
```

**债券过滤条件顺序（monitor.html）：**

```
========== 大盘条件 ==========
1. 启用债券大盘Tick差过滤 (checkbox)

========== 板块条件 ==========
2. 仅行业次数前N (select)
3. 仅行业涨幅前N (select)
4. 仅前N区间次数 (select)
5. 仅前N次数 (select)

========== 个股条件 ==========
6. 涨跌幅区间 min/max (range)
7. 1分钟涨幅区间 min/max (range)
8. 仅1分钟金额前N (number)
9. 仅前N金额 (select)
10. 隐藏绿名单 (checkbox)
```

**条件对齐表：**

| 层级 | 股票条件 | 债券条件 | 同层同行 |
|------|----------|----------|----------|
| 大盘 | 启用股票大盘Tick差过滤 | 启用债券大盘Tick差过滤 | ✅ 同行 |
| 板块 | 仅行业次数前N | 仅行业次数前N | ✅ 同行 |
| 板块 | 仅行业涨幅前N | 仅行业涨幅前N | ✅ 同行 |
| 板块 | 仅前N区间次数 | 仅前N区间次数 | ✅ 同行 |
| 板块 | 仅前N次数 | 仅前N次数 | ✅ 同行 |
| 个股 | 涨跌幅区间 | 涨跌幅区间 | ✅ 同行 |
| 个股 | 1分钟涨幅区间 | 1分钟涨幅区间 | ✅ 同行 |
| 个股 | 仅1分钟金额前N | 仅1分钟金额前N | ✅ 同行 |
| 个股 | 转债模式 | 仅前N金额 | ❌ 不同行 |
| 个股 | - | 隐藏绿名单 | ❌ 债券独有 |

### 3.3 股债交集回溯布局

**backtrace.html 股票过滤配置区：**

```
┌──────────────────────────────────────────────┐
│  📊 股票大盘条件                              │
│  ☐ 启用股票大盘Tick差过滤                    │
├──────────────────────────────────────────────┤
│  🏭 股票板块条件                              │
│  仅行业次数前N [全部 ▼]  模式 [ranking ▼]     │
│  仅行业涨幅前N [全部 ▼]  模式 [ranking ▼]     │
│  仅前N区间次数 [5 ▼]     模式 [ranking ▼]     │
│  仅前N次数 [10 ▼]        模式 [ranking ▼]     │
├──────────────────────────────────────────────┤
│  📈 股票个股条件                              │
│  涨跌幅区间(%) [    ] ~ [    ] 模式 [ranking ▼]│
│  1分钟涨幅区间(%) [    ] ~ [    ] 模式 [ranking ▼]│
│  仅1分钟金额前N [0 ] 模式 [ranking ▼]          │
│  ☐ 仅显示有转债的股票                         │
└──────────────────────────────────────────────┘
```

**backtrace.html 债券过滤配置区：**

```
┌──────────────────────────────────────────────┐
│  📊 债券大盘条件                              │
│  ☐ 启用债券大盘Tick差过滤                    │
├──────────────────────────────────────────────┤
│  🏭 债券板块条件                              │
│  仅行业次数前N [全部 ▼]  模式 [ranking ▼]     │
│  仅行业涨幅前N [全部 ▼]  模式 [ranking ▼]     │
│  仅前N区间次数 [5 ▼]     模式 [ranking ▼]     │
│  仅前N次数 [10 ▼]        模式 [ranking ▼]     │
├──────────────────────────────────────────────┤
│  📈 债券个股条件                              │
│  涨跌幅区间(%) [    ] ~ [    ] 模式 [ranking ▼]│
│  1分钟涨幅区间(%) [    ] ~ [    ] 模式 [ranking ▼]│
│  仅1分钟金额前N [0 ] 模式 [ranking ▼]          │
│  仅前N金额 [20 ▼]        模式 [ranking ▼]     │
│  ☐ 隐藏绿名单                                 │
└──────────────────────────────────────────────┘
```

## 4. 实施步骤

### 4.1 后端实施

| 序号 | 文件 | 修改内容 |
|------|------|----------|
| 1 | `filters.py` | 新增 `MarketTickDiffGuard` 类 |
| 2 | `config.py` | 新增配置字段 `stock_market_tick_diff_filter`, `bond_market_tick_diff_filter` |
| 3 | `config.py` | `from_dict`/`to_dict`/`is_active` 方法更新 |
| 4 | `pipeline.py` | `filter_stocks`/`filter_bonds` 添加入口检查 |
| 5 | `data_service.py` | 新增 `get_market_tick_diff(asset_type, date)` 方法 |

### 4.2 前端实施

**monitor.html：**

| 序号 | 修改内容 |
|------|----------|
| 1 | 重构股票过滤面板布局：大盘 → 板块 → 个股（横线分隔） |
| 2 | 重构债券过滤面板布局：大盘 → 板块 → 个股（横线分隔） |
| 3 | 股票过滤面板添加「启用股票大盘Tick差过滤」checkbox |
| 4 | 债券过滤面板添加「启用债券大盘Tick差过滤」checkbox |
| 5 | `STOCK_FILTERS`/`BOND_FILTERS` 重新排序，确保顺序一致 |
| 6 | `saveMonitorFiltersForBacktrace` 添加新字段保存 |

**backtrace.html：**

| 序号 | 修改内容 |
|------|----------|
| 1 | 重构股票过滤配置区：大盘 → 板块 → 个股（横线分隔） |
| 2 | 重构债券过滤配置区：大盘 → 板块 → 个股（横线分隔） |
| 3 | 股票区添加「启用股票大盘Tick差过滤」checkbox |
| 4 | 债券区添加「启用债券大盘Tick差过滤」checkbox |

**backtrace.js：**

| 序号 | 修改内容 |
|------|----------|
| 1 | `getStockConfig` 添加 `stock_market_tick_diff_filter` 读取 |
| 2 | `getBondConfig` 添加 `bond_market_tick_diff_filter` 读取 |
| 3 | `syncMonitorConditions` 添加新字段同步 |

### 4.3 验证测试

| 场景 | 预期结果 |
|------|----------|
| 股票tick_diff=-5，过滤启用 | 股票上攻排行返回空数据 |
| 股票tick_diff=5，过滤启用 | 正常走股票过滤条件 |
| 股票tick_diff=-5，过滤禁用 | 正常走股票过滤条件（不检查大盘） |
| 债券tick_diff=-3，过滤启用 | 债券上攻排行返回空数据 |
| 股债回溯，股票tick_diff<0，债券tick_diff>0，股票过滤启用，债券过滤禁用 | 股票部分为空，债券部分正常，交集为空 |
| 股债回溯，股票tick_diff<0，债券tick_diff>0，股票过滤禁用，债券过滤启用 | 股票部分正常，债券部分为空，交集为空 |
| 股债回溯，股票tick_diff>0，债券tick_diff>0，两者过滤都启用 | 正常走全部过滤流程 |

## 5. 扩展性设计

### 5.1 预留扩展点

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

### 5.2 配置扩展

```python
# 未来可支持多条件组合
stock_market_conditions: Dict[str, Any] = {
    'tick_diff': {'enabled': True, 'threshold': 0, 'operator': '>='},
    'volume_ratio': {'enabled': False, 'threshold': 1.0, 'operator': '>='},
}
```

## 6. 风险与注意事项

| 风险 | 应对措施 |
|------|----------|
| 大盘表数据缺失 | 守卫检查失败时默认通过（不屏蔽），记录warning日志 |
| 高频查询大盘表 | 添加Redis缓存，5秒内重复请求复用结果 |
| 与现有条件混淆 | 前端明确标注"前置条件"，与普通过滤条件区分 |
| UI重构影响现有功能 | 保持现有字段ID不变，仅调整布局和顺序 |

## 7. 决策确认

请确认以下设计决策：

- [x] **集成方案**：方案A（Pipeline前置检查）
- [x] **阈值配置**：硬编码为0（tick_diff < 0 时屏蔽）
- [x] **开关粒度**：股票/债券分别控制（股债交集回溯可独立开关）
- [x] **失败策略**：默认通过（大盘表查询失败时不屏蔽）
- [x] **UI布局**：大盘 → 横线 → 板块 → 横线 → 个股
- [x] **条件顺序**：股票和债券条件顺序一致，相同条件同行

**确认后进入实施阶段。**
