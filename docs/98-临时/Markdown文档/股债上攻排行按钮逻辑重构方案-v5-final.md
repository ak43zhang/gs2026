# 股债上攻排行按钮逻辑重构方案 v5（完整版）

> 版本：v5-final（2026-08-15 14:40）
> 状态：待审核
> 核心原则：后端和前端展示完全不变，优化交互逻辑

---

## 一、核心设计原则

### 1.1 后端和前端展示完全不变

- 所有API调用与当前代码保持一致
- 所有渲染逻辑与当前代码保持一致
- 所有模式都显示股票榜+债券榜

### 1.2 时间轴控制所有数据（方案B）

```
时间轴拖动 → 自动重新查询当前模式 → 所有数据更新
```

### 1.3 过滤条件纯前端（历史数据）

```
实时模式：任何操作都重新查询
历史模式（时间轴拖动后）：过滤条件改变只在前端过滤，不重新查询
```

### 1.4 交集设计（保持不变）

| 模式 | 交集支持 | 过滤条件支持 |
|------|---------|-------------|
| 默认 | ✅ 支持 | ✅ 支持（前端过滤） |
| 全 | ❌ 不支持（强制关闭）| ❌ 不支持（忽略过滤） |
| 债 | ❌ 不支持（强制关闭）| ❌ 不支持（忽略过滤） |
| 全债 | ✅ 支持 | ✅ 支持（前端过滤） |

---

## 二、状态设计

### 2.1 维护的状态

```javascript
const _appState = {
    activeButton: 'default',     // 当前激活按钮：default/all/bond/allbond
    intersection: false,         // 交集开关
    filters: {                   // 过滤条件（保存用户设置）
        // 股票过滤条件
        stock_industry: null,           // 行业
        stock_change_pct_min: null,     // 涨跌幅最小
        stock_change_pct_max: null,     // 涨跌幅最大
        stock_main_net_min: null,       // 主力净额最小
        stock_stop_duration_lt: null,   // 停攻时长小于
        // 债券过滤条件
        bond_change_pct_min: null,
        bond_change_pct_max: null,
        bond_main_net_min: null,
        // ... 其他过滤条件
    },
    isHistoryMode: false         // 是否历史模式（时间轴拖动后）
};
```

### 2.2 不维护的状态

- **时间**：不保存，每次从时间轴获取当前显示时间
- **过滤条件UI状态**：从_appState.filters恢复

---

## 三、按钮行为设计

### 3.1 点击任意按钮的统一流程

```javascript
function onClickButton(mode) {
    // 1. 设置当前激活按钮
    _appState.activeButton = mode;
    
    // 2. 获取当前时间轴时间
    const timeStr = getCurrentTimelineTime();
    
    // 3. 确定是否历史模式
    _appState.isHistoryMode = !isLiveMode();
    
    // 4. 根据模式查询数据（与当前代码一致）
    await loadDataByMode(mode, timeStr);
    
    // 5. 应用过滤（纯前端）
    applyFilters();
    
    // 6. 应用交集（如果支持且开启）
    if (supportsIntersection(mode) && _appState.intersection) {
        applyIntersection();
    }
    
    // 7. 渲染
    renderBothRankings();
    
    // 8. 保存状态
    saveAppState();
}
```

### 3.2 各模式数据加载（与当前代码一致）

| 模式 | 股票API | 债券API | 股票过滤 | 债券过滤 |
|------|---------|---------|---------|---------|
| 默认 | /attack-ranking/stock?limit=60 | /attack-ranking/bond/at-time | 前端过滤 | 前端过滤 |
| 全 | /attack-ranking/stock?limit=0 | /attack-ranking/bond/at-time | 无 | 前端过滤 |
| 债 | /attack-ranking/stock?limit=0 | /attack-ranking/bond/at-time | 有bond_code的 | 前端过滤 |
| 全债 | /all-bond-ranking | /all-bond-ranking | 前端过滤 | 前端过滤 |

### 3.3 完整模式切换矩阵

| 当前模式 | 点击按钮 | 目标模式 | 交集 | 过滤条件 | 说明 |
|---------|---------|---------|------|---------|------|
| 任意 | 全 | 全模式 | **强制关闭** | **强制关闭** | 全模式不支持交集和过滤 |
| 全模式 | 全 | **默认模式** | 恢复之前状态 | 恢复之前状态 | 取消全模式 |
| 任意 | 债 | 债模式 | **强制关闭** | **强制关闭** | 债模式不支持交集和过滤 |
| 债模式 | 债 | **默认模式** | 恢复之前状态 | 恢复之前状态 | 取消债模式 |
| 任意 | 全债 | 全债模式 | 保持 | 保持 | 全债模式支持交集和过滤 |
| 全债模式 | 全债 | **默认模式** | 保持 | 保持 | 取消全债模式 |
| 任意 | 默认 | 默认模式 | 保持 | 保持 | 直接切换到默认模式 |

### 3.4 模式切换逻辑

```javascript
// 点击"全"按钮
function toggleShowAll() {
    if (_appState.activeButton === 'all') {
        // 已处于全模式，切回默认
        onClickButton('default');
    } else {
        // 切换到全模式
        onClickButton('all');
    }
}

// 点击"债"按钮
function toggleShowBondOnly() {
    if (_appState.activeButton === 'bond') {
        onClickButton('default');
    } else {
        onClickButton('bond');
    }
}

// 点击"全债"按钮
function toggleAllBondMode() {
    if (_appState.activeButton === 'allbond') {
        onClickButton('default');
    } else {
        onClickButton('allbond');
    }
}

// 点击"默认"按钮（直接切换到默认）
function toggleDefault() {
    onClickButton('default');
}
```

### 3.5 统一入口函数

```javascript
async function onClickButton(mode) {
    // 1. 记录上一个模式（用于恢复）
    const prevMode = _appState.activeButton;
    
    // 2. 设置新激活按钮
    _appState.activeButton = mode;
    
    // 3. 处理交集（全/债模式强制关闭）
    if (mode === 'all' || mode === 'bond') {
        _appState.intersection = false;
    }
    // 其他模式保持交集状态
    
    // 4. 处理过滤条件（全/债模式不使用过滤）
    // 过滤条件保存在状态中，但全/债模式查询时忽略
    
    // 5. 获取当前时间轴时间
    const timeStr = getCurrentTimelineTime();
    
    // 6. 确定是否历史模式
    _appState.isHistoryMode = !isLiveMode();
    
    // 7. 根据模式查询数据
    await loadDataByMode(mode, timeStr);
    
    // 8. 应用过滤（默认/全债模式）
    if (mode === 'default' || mode === 'allbond') {
        applyFilters();
    }
    // 全/债模式：不过滤
    
    // 9. 应用交集（如果支持且开启）
    if (supportsIntersection(mode) && _appState.intersection) {
        applyIntersection();
    }
    
    // 10. 渲染
    renderBothRankings();
    
    // 11. 更新UI
    updateButtonUI(mode);
    updateIntersectionUI(_appState.intersection);
    
    // 12. 保存状态
    saveAppState();
}
```

---

## 四、时间轴行为设计（方案B）

### 4.1 时间轴拖动

```javascript
function onTimelineDrag(newTime) {
    // 1. 更新时间轴显示
    updateTimelineDisplay(newTime);
    
    // 2. 标记为历史模式
    _appState.isHistoryMode = true;
    
    // 3. 根据当前激活按钮重新查询
    onClickButton(_appState.activeButton);
}
```

### 4.2 点击"实时"按钮

```javascript
function onClickLive() {
    // 1. 切换到实时模式
    _appState.isHistoryMode = false;
    
    // 2. 根据当前激活按钮重新查询（不传时间=实时）
    onClickButton(_appState.activeButton);
}
```

---

## 五、过滤条件行为设计

### 5.1 实时模式

```javascript
function onFilterChangeRealtime() {
    // 实时模式：重新查询当前模式
    onClickButton(_appState.activeButton);
}
```

### 5.2 历史模式

```javascript
function onFilterChangeHistory() {
    // 历史模式：纯前端过滤，不重新查询
    // 【注意】保存过滤条件到状态
    saveAppState();
    applyFilters();
    renderBothRankings();
}
```

### 5.3 过滤条件应用

```javascript
function applyFilters() {
    // 从_appState.filters读取过滤条件
    const stockFilters = _appState.filters;
    
    // 应用到股票数据
    let stockData = _currentStockData;
    if (stockFilters.stock_industry) {
        stockData = stockData.filter(s => s.industry === stockFilters.stock_industry);
    }
    if (stockFilters.stock_change_pct_min !== null) {
        stockData = stockData.filter(s => s.change_pct >= stockFilters.stock_change_pct_min);
    }
    // ... 其他过滤条件
    
    // 应用到债券数据
    let bondData = _currentBondData;
    // ... 类似逻辑
    
    return { stockData, bondData };
}
```

---

## 六、交集行为设计

### 6.1 点击交集按钮

```javascript
function toggleIntersection() {
    // 检查当前模式是否支持
    if (!supportsIntersection(_appState.activeButton)) {
        showToast('当前模式不支持交集');
        _appState.intersection = false;
        updateIntersectionUI(false);
        return;
    }
    
    // 切换状态
    _appState.intersection = !_appState.intersection;
    updateIntersectionUI(_appState.intersection);
    
    // 重新查询应用交集
    onClickButton(_appState.activeButton);
}
```

### 6.2 支持交集的模式

```javascript
function supportsIntersection(mode) {
    return mode === 'default' || mode === 'allbond';
}
```

---

## 七、日期切换设计

```javascript
function onDateChange(newDate) {
    // 1. 重置为默认模式
    _appState.activeButton = 'default';
    _appState.intersection = false;
    _appState.isHistoryMode = false;
    
    // 2. 清理UI
    updateButtonUI('default');
    updateIntersectionUI(false);
    
    // 3. 加载新日期实时数据
    onClickButton('default');
    
    showToast('已切换日期，重置为默认模式');
}
```

---

## 八、状态持久化

```javascript
const APP_STATE_KEY = 'gs2026_monitor_v5';

function saveAppState() {
    const toSave = {
        activeButton: _appState.activeButton,
        intersection: _appState.intersection,
        filters: _appState.filters  // 【新增】保存过滤条件
        // 注意：不保存时间和isHistoryMode
    };
    localStorage.setItem(APP_STATE_KEY, JSON.stringify(toSave));
}

function restoreAppState() {
    const saved = localStorage.getItem(APP_STATE_KEY);
    if (saved) {
        const parsed = JSON.parse(saved);
        _appState.activeButton = parsed.activeButton || 'default';
        _appState.intersection = parsed.intersection || false;
        _appState.filters = parsed.filters || {};  // 【新增】恢复过滤条件
        return true;
    }
    return false;
}

// 【新增】更新单个过滤条件
function updateFilter(key, value) {
    _appState.filters[key] = value;
    saveAppState();
}

// 【新增】获取过滤条件
function getFilter(key) {
    return _appState.filters[key];
}

// 【新增】清空所有过滤条件
function clearAllFilters() {
    _appState.filters = {};
    saveAppState();
}
```

---

## 九、页面初始化

```javascript
async function initApp() {
    const restored = restoreAppState();
    if (restored) {
        // 恢复按钮UI
        updateButtonUI(_appState.activeButton);
        updateIntersectionUI(_appState.intersection);
        
        // 加载数据（实时时间）
        onClickButton(_appState.activeButton);
    } else {
        // 首次访问，默认模式
        onClickButton('default');
    }
}
```

---

## 十、与当前代码的对比

| 方面 | 当前代码 | v5方案 |
|------|---------|--------|
| **后端API** | 不变 | 完全不变 |
| **前端展示** | 不变 | 完全不变 |
| **按钮逻辑** | 分散，有bug | 统一，独立流程 |
| **时间轴** | 部分支持 | 拖动自动更新所有数据 |
| **过滤条件** | 实时重新查询 | 历史模式纯前端过滤，**保存过滤条件** |
| **状态管理** | 混乱 | 清晰，保存activeButton/intersection/filters |

---

## 十一、实施步骤

1. **删除v4代码**（如果存在）
2. **新增v5代码**：
   - `_appState` 定义
   - `onClickButton` 统一入口
   - 四个按钮函数
   - 时间轴处理
   - 过滤条件处理
   - 交集处理
   - 状态持久化
   - 页面初始化
3. **修改事件绑定**
4. **测试验证**

---

## 十二、待确认

1. **代码状态**：确认当前代码已回退到v4之前的状态 ✅
2. **方案确认**：确认以上设计是否符合预期
3. **实施时机**：确认后开始实施

**请审核确认。**
