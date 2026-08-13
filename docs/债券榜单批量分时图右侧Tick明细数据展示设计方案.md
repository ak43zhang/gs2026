# 债券榜单批量分时图右侧Tick明细数据展示 - 设计方案

## 文档信息

| 项目 | 内容 |
|------|------|
| 文档名称 | 债券榜单批量分时图右侧Tick明细数据展示设计方案 |
| 创建日期 | 2026-08-13 |
| 涉及模块 | 数据监控（monitor）- 债券上攻排行 |
| 涉及文件 | `src/gs2026/dashboard2/templates/monitor.html` |
| 状态 | 待审核 |

---

## 一、需求描述

当前点击债券上攻排行标题栏的"所有分时图"按钮（📊图标），会弹出批量分时图弹窗，以网格布局展示最多 15 只债券 + 1 个大盘的分时图。

**需求目标**：在每个分时图的**右侧**增加该债券的 tick 明细数据，即债券上攻榜单展示的那些字段（涨跌幅、现价、区间次数、金额、主力净额等）。

---

## 二、当前实现分析

### 2.1 关键入口与函数

| 项目 | 现状 |
|------|------|
| 入口按钮 | 债券榜单标题栏 📊 按钮 → `showBondChartsModal(event)` |
| 弹窗容器 | `bond-charts-modal`（overlay + box） |
| 网格容器 | `bond-charts-grid`（CSS Grid 布局） |
| 单元格 | `bond-chart-cell` → 内含 `bcc-body`（纯 ECharts 图表） |
| 榜单数据源 | `_rankRawData['bond-ranking']`（含全部榜单字段） |
| 图表数据接口 | `POST /chart-data/bond-batch`（返回 time/price/change_pct/volume/amount） |
| 大盘数据接口 | `GET /api/monitor/bond-market-avg` |
| 渲染函数 | `_renderBondChartCell(code)` |
| 刷新机制 | 3 秒定时增量刷新（仅当日，历史日期不刷新） |

### 2.2 数据结构

```javascript
_bondChartsCodes = ['113050', '127084', ...]   // 债券代码列表（最多15）
_bondChartsName = {code: name}                  // 代码→名称映射
_bondChartsData = {code: [ticks...]}            // 代码→分时数据
_bondChartsInsts = {code: echartsInstance}      // 代码→图表实例
```

---

## 三、可展示的字段（来自债券榜单 BOND_COLUMNS）

从 `_rankRawData['bond-ranking']` 中每个 item 可直接获取：

| 字段 key | 中文标签 | 说明 |
|----------|----------|------|
| `change_pct` | 涨跌幅 | 债券当前涨跌幅（%） |
| `price` | 现价 | 债券当前价格 |
| `count` | 累计次数 | 累计上攻次数 |
| `window_count` | 区间次数 | 区间上攻次数 |
| `amount` | 金额 | 成交金额 |
| `industry` | 行业 | 所属行业 |
| `main_net_amount` | 主力净额 | 主力资金净额 |
| `min1_change_pct` | 1分钟涨跌幅 | 近1分钟涨跌幅 |
| `min1_amount` | 1分钟金额 | 近1分钟成交金额 |

---

## 四、设计方案

### 4.1 推荐方案：单元格内左图右表（方案A）

**布局改造**：将 `bond-chart-cell` 从纯图表改为**左右分栏**结构。

```
┌───────────────────────────────────────────┐
│  bond-chart-cell (flex-direction: row)     │
│  ┌──────────────────┐ ┌─────────────────┐  │
│  │                  │ │ 涨跌幅   +2.35%  │  │
│  │                  │ │ 现价     128.50  │  │
│  │    分时图         │ │ 区间次数    12   │  │
│  │  (bcc-body)      │ │ 累计次数    45   │  │
│  │   flex: 1        │ │ 金额     3.2亿   │  │
│  │                  │ │ 主力净额 +1200万 │  │
│  │                  │ │ 1分涨幅  +0.50%  │  │
│  │                  │ │ 1分金额  850万   │  │
│  │                  │ │ 行业     电子    │  │
│  └──────────────────┘ └─────────────────┘  │
│      约 62%              约 38% (固定160px)  │
└───────────────────────────────────────────┘
```

### 4.2 实现要点

1. **CSS 改造**
   - `bond-chart-cell`：保持 `display:flex; flex-direction:row`
   - 图表区 `bcc-body`：`flex:1; min-width:0`
   - 新增明细区 `bcc-detail`：固定宽度 `160px`，纵向键值对列表

2. **数据保存**
   - 在 `showBondChartsModal` 中，保存每只债券完整榜单数据到新变量 `_bondChartsMeta[code]`
   - 数据来源：`getVisibleBondList()` 返回的 item（含全部字段）

3. **渲染改造**
   - 修改 `_renderBondChartCell(code)`：图表渲染后，同步渲染右侧明细区
   - 新增 `_renderBondDetailPanel(code)`：生成键值对 HTML

4. **网格列数调整**
   - 由于单元格变宽，每行图表数量需减少
   - 建议：`_bondChartsGridCols` 由 `2/3/4` 调整为 `1/2/3`

5. **明细刷新策略**（见第五节待确认项）

### 4.3 明细区 HTML 结构示例

```html
<div class="bcc-detail">
  <div class="bcc-detail-row">
    <span class="bcc-detail-label">涨跌幅</span>
    <span class="bcc-detail-value up">+2.35%</span>
  </div>
  <div class="bcc-detail-row">
    <span class="bcc-detail-label">现价</span>
    <span class="bcc-detail-value">128.50</span>
  </div>
  <!-- ... 其余字段 ... -->
</div>
```

### 4.4 明细区样式要点

- 字体：11-12px，紧凑排列
- 涨跌幅/主力净额：正红负绿（A股标准）
- 标签灰色（#888），值深色加粗
- 每行 `display:flex; justify-content:space-between`

---

## 五、备选方案对比

| 方案 | 布局 | 优点 | 缺点 |
|------|------|------|------|
| **A. 左图右表**（推荐） | 单元格左右分栏 | 图表明细并排，复用榜单数据，清晰 | 每行图表数量减少 |
| B. 底部明细条 | 图表下方横向条 | 不减少图表数量 | 字段多时拥挤 |
| C. Tick逐笔表 | 右侧滚动表格 | 展示原始tick | 数据量大，与需求不符 |

---

## 六、待确认细节

### 6.1 展示字段范围

- **选项1（推荐）**：固定展示 9 个核心字段（涨跌幅、现价、区间次数、累计次数、金额、主力净额、1分钟涨跌幅、1分钟金额、行业）
- **选项2**：跟随用户在榜单的列设置（`getVisibleBondCols()`）

### 6.2 明细数据刷新

- **选项1（静态）**：打开弹窗时的快照，不随图表刷新
- **选项2（动态）**：跟随图表 3 秒刷新，需同步重新读取榜单数据

### 6.3 大盘单元格

- 大盘单元格（第一个）是否也需要右侧明细？
- 大盘无榜单字段，建议：仅展示均涨、涨跌差等大盘指标，或不展示明细

---

## 七、实施步骤（方案A）

1. 新增 CSS 样式：`bcc-detail`、`bcc-detail-row`、`bcc-detail-label`、`bcc-detail-value`
2. 修改 `bond-chart-cell` 为左右分栏布局
3. 在 `showBondChartsModal` 中保存 `_bondChartsMeta[code]`
4. 修改单元格创建逻辑：每个 cell 内创建 `bcc-body` + `bcc-detail`
5. 新增 `_renderBondDetailPanel(code)` 函数
6. 修改 `_renderBondChartCell` 调用明细渲染
7. 调整 `_bondChartsGridCols` 列数
8. 测试验证

---

## 八、风险与注意事项

- **性能**：明细为静态 DOM 渲染，无性能压力
- **兼容**：不影响单券悬浮分时图（`bond-tick-popup`）
- **数据一致性**：明细数据来自榜单快照，需确保与图表 code 对应
- **响应式**：单元格变宽后需验证不同屏幕尺寸下的网格布局
