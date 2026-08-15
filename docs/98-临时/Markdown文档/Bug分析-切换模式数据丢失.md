# Bug分析报告：切换模式后数据丢失

## 问题现象

1. 点击"债"按钮 → 有数据
2. 点击"全债" → 有数据
3. 取消全债（切回默认）或点击交集 → **没数据**
4. 移动时间轴 → 数据又回来了

## 根本原因

### 问题1：默认模式未加载债券数据

**代码位置**：`loadDefaultAtTime` 函数（约第1762行）

```javascript
async function loadDefaultAtTime(timeStr) {
    // ...
    const r = await (await fetch(url)).json();
    if (r.success) {
        _rankRawData['stock-ranking'] = r.data || [];
        _rankRawData['bond-ranking'] = []; // 【BUG】默认模式无债券榜
    }
}
```

**问题**：
- 默认模式只加载了股票数据，债券数据为空
- 但默认模式**支持交集功能**，需要债券数据才能计算交集
- 切换到默认模式后，如果交集是开启状态，`postProcess` 中 `bondData.length=0`，交集过滤后股票数据也变成空

### 问题2：postProcess 中的交集逻辑缺陷

**代码位置**：`postProcess` 函数（约第1855行）

```javascript
if (_viewState.intersection && supportsIntersect && bondData.length) {
    const result = applyIntersection(stockData, bondData);
    stockData = result.stockResult;  // 【BUG】如果bondData为空，stockData也变成空
    bondData = result.bondResult;
}
```

**问题**：
- `bondData.length` 为 0 时，交集逻辑被跳过
- 但如果之前 `_rankRawData['bond-ranking']` 有旧数据，可能被错误使用

### 问题3：模式切换时数据清理不彻底

**代码位置**：各 `loadXXXAtTime` 函数

```javascript
// 全模式
_rankRawData['stock-ranking'] = r.data || [];
_rankRawData['bond-ranking'] = [];  // 清空债券

// 债模式
_rankRawData['stock-ranking'] = filteredData;
_rankRawData['bond-ranking'] = [];  // 清空债券

// 全债模式
_rankRawData['stock-ranking'] = r.data?.stocks || [];
_rankRawData['bond-ranking'] = r.data?.bonds || [];  // 有债券数据

// 默认模式
_rankRawData['stock-ranking'] = r.data || [];
_rankRawData['bond-ranking'] = [];  // 【BUG】清空债券，但交集需要它
```

## 解决方案

### 方案A：默认模式也加载债券数据（推荐）

修改 `loadDefaultAtTime`，同时加载债券数据：

```javascript
async function loadDefaultAtTime(timeStr) {
    showRefreshIndicator('stock');
    showRefreshIndicator('bond');  // 【新增】显示债券刷新
    
    try {
        // 【修改】同时加载股票和债券
        const [stockRes, bondRes] = await Promise.all([
            fetch(`/api/monitor/attack-ranking/stock?limit=60${timeStr ? '&time=' + timeStr : ''}${d ? '&date=' + d : ''}`),
            fetch(`/api/monitor/attack-ranking/bond/at-time?time=${timeStr || ''}${d ? '&date=' + d : ''}`)
        ]);
        
        const stockR = await stockRes.json();
        const bondR = await bondRes.json();
        
        if (stockR.success) {
            _rankRawData['stock-ranking'] = stockR.data || [];
        }
        if (bondR.success) {
            _rankRawData['bond-ranking'] = bondR.data || [];
        }
    } catch(e) {
        console.error('[loadDefaultAtTime] 失败:', e);
    }
}
```

**优点**：
- 默认模式支持完整的交集功能
- 与全债模式逻辑一致

**缺点**：
- 需要多一个API调用
- 如果用户不需要交集，会浪费请求

### 方案B：延迟加载债券数据（按需）

只在开启交集时才加载债券数据：

```javascript
async function loadDefaultAtTime(timeStr, needBond = false) {
    // ... 加载股票 ...
    
    // 【修改】按需加载债券
    if (needBond || _viewState.intersection) {
        const bondRes = await fetch(`/api/monitor/attack-ranking/bond/at-time?time=${timeStr || ''}`);
        const bondR = await bondRes.json();
        if (bondR.success) {
            _rankRawData['bond-ranking'] = bondR.data || [];
        }
    } else {
        _rankRawData['bond-ranking'] = [];
    }
}
```

**优点**：
- 按需加载，节省请求

**缺点**：
- 开启交集时需要重新加载
- 逻辑更复杂

### 方案C：切换模式时强制重置交集（简单修复）

切换到默认/全/债模式时，自动关闭交集：

```javascript
function toggleShowAll(e) {
    // ...
    if (newMode === ViewMode.ALL) {
        // 【新增】切换到全模式，关闭交集
        _viewState.intersection = false;
        updateIntersectionUI(false);
    }
    // ...
}

function toggleShowBondOnly(e) {
    // ...
    if (newMode === ViewMode.BOND) {
        // 【新增】切换到债模式，关闭交集
        _viewState.intersection = false;
        updateIntersectionUI(false);
    }
    // ...
}
```

**优点**：
- 简单，改动小
- 避免数据不一致

**缺点**：
- 用户需要重新开启交集
- 不符合"保持交集状态"的需求

## 推荐方案：A + C 组合

1. **默认模式加载债券数据**（方案A）- 支持完整功能
2. **切换到全/债模式时关闭交集**（方案C）- 避免数据不一致

## 实施计划

1. 修改 `loadDefaultAtTime` 同时加载债券数据
2. 修改 `toggleShowAll` 和 `toggleShowBondOnly`，切换到这些模式时关闭交集
3. 测试验证：
   - 默认模式+交集正常工作
   - 全/债模式自动关闭交集
   - 模式切换数据不丢失

请审核确认方案后实施。
