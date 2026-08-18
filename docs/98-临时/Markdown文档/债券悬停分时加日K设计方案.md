# 债券上攻 悬停"分时+日K"并排展示 设计方案

> 日期：2026-08-19　状态：**待审核**

---

## 一、需求

鼠标悬停债券上攻排行某行 → 现有弹窗（分时图）基础上，**右侧再加日K图**（120根/半年，A股红涨绿跌）。

---

## 二、现状分析（已摸清）

### 现有悬停弹窗结构
```
#bond-tick-popup (320×200px, fixed定位, 智能避让)
  ├── header: 名称 + 数据源(⚡缓存/📊数据库 + 耗时)
  ├── #bond-tick-chart (分时图, ECharts, 100%×120px)
  └── info: 代码 + 涨跌幅
```

### 关键机制
- 触发：`onmouseenter="showBondTickPopup(code, name, event)"`（200ms延迟进入）
- 数据：`GET /api/bond/tick/{code}?date=` (Redis优先/MySQL回退)
- 渲染：`renderBondTickChart` → ECharts 面积图（红涨绿跌边框）
- 复用图表实例 `_bondTickChart`（resize优化）
- 智能定位：根据行位置自动上/下/居中避让

---

## 三、方案评估：你的"分时+日K并排" vs 备选

### 方案A：你的想法——横向并排（左分时 + 右日K）⭐

```
┌─────────────────────────────────────────┐
│ 普联转债 123261      ⚡缓存 12ms          │
├──────────────────┬──────────────────────┤
│   分时图          │    日K图(120根)       │
│  (240×120)       │   (300×120)          │
│                  │  含MA5/MA20           │
├──────────────────┴──────────────────────┤
│ 123261            +5.23%                 │
└─────────────────────────────────────────┘
   弹窗宽度: 320 → 580px
```

**优点**：
- ✅ 一屏同时看分时（当日细节）+ 日K（趋势位置），信息互补
- ✅ 符合你"只看这两种图"的定位
- ✅ 悬停即得，无需点击切换

**风险点**：
- ⚠️ 宽度580px，右侧行悬停时可能超出屏幕 → 需加强智能定位
- ⚠️ 两个图表同时初始化，性能略增（但日K仅120点，很轻）
- ⚠️ 弹窗变大，遮挡更多列表内容

### 方案B：Tab切换（分时/日K切换，不并排）
弹窗内加 [分时][日K] Tab，点击切换。
- 优点：弹窗保持320px小巧
- 缺点：**需要交互切换**，不能同屏对比 ❌（不符合你"同时看"的需求）

### 方案C：悬停分时 + 点击展开日K
悬停显示分时（现状），点击行弹出大弹窗含分时+日K。
- 优点：分层，轻悬停重点击
- 缺点：日K需额外点击，不够直接

### 推荐：**方案A（并排）**，但做2个增强

**你的方案A最符合需求**，我建议加两个增强让它更稳：

1. **智能定位增强**：宽度580px时，检测右边界，右侧行自动向左展开
2. **日K懒加载**：分时图先出（快），日K数据并行加载（不阻塞分时显示）

---

## 四、详细设计（方案A + 增强）

### 4.1 布局改造

**弹窗尺寸**：320×200 → **580×200**（横向扩展）

```html
<div id="bond-tick-popup" class="bond-tick-popup">
    <div class="bond-tick-header">
        <span id="bond-tick-name">--</span>
        <span id="bond-tick-source">加载中...</span>
    </div>
    <div class="bond-tick-body" style="display:flex;gap:8px;">
        <!-- 左：分时图（现有） -->
        <div style="flex:0 0 240px;">
            <div class="mini-label">分时</div>
            <div id="bond-tick-chart" style="width:240px;height:120px;"></div>
        </div>
        <!-- 右：日K图（新增） -->
        <div style="flex:1;">
            <div class="mini-label">日K(120)</div>
            <div id="bond-kline-chart" style="width:300px;height:120px;"></div>
        </div>
    </div>
    <div class="bond-tick-info">
        <span id="bond-tick-code">--</span>
        <span id="bond-tick-change">--</span>
    </div>
</div>
```

### 4.2 后端：日K接口（复用绿名单缓存模式）

**新增接口**：`GET /api/monitor/kline/bond/<bond_code>?end=YYYYMMDD&n=120`

```python
@monitor_bp.route('/kline/bond/<bond_code>', methods=['GET'])
def get_bond_kline(bond_code):
    """债券日K数据（直查 data_bond_daily_ods，含均线）。
    支持历史回看：end=分析日，返回该日及之前n根。
    """
    try:
        end_date = request.args.get('end')  # YYYYMMDD, 空=最新
        n = int(request.args.get('n', 120))
        data = _get_bond_daily_kline(bond_code, end_date, n)
        return jsonify({'success': True, 'data': data, 'count': len(data)})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# 日K进程内缓存（历史K线不变；含当日时TTL短）
_kline_cache = {}          # {(code, end, n): (data, ts)}
_KLINE_CACHE_TTL = 300     # 5分钟（当日K线盘中会变，不宜太长）
_KLINE_CACHE_MAX = 200

def _get_bond_daily_kline(bond_code, end_date, n):
    key = (bond_code, end_date or 'latest', n)
    now = time.time()
    hit = _kline_cache.get(key)
    if hit and now - hit[1] < _KLINE_CACHE_TTL:
        return hit[0]

    from sqlalchemy import text
    engine = _get_shared_engine()
    date_cond = "AND date <= :end" if end_date else ""
    params = {'code': bond_code, 'n': n}
    if end_date:
        params['end'] = f"{end_date[:4]}-{end_date[4:6]}-{end_date[6:8]}"
    sql = text(f"""
        SELECT date, open, high, low, close, volume,
               ma5, ma10, ma20, ma60, pre_close, zf AS change_pct
        FROM data_bond_daily_ods
        WHERE bond_code = :code {date_cond}
        ORDER BY date DESC
        LIMIT :n
    """)
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params=params)
    df = df.iloc[::-1]  # 倒序→正序（时间升序）
    data = df.to_dict('records')

    if len(_kline_cache) >= _KLINE_CACHE_MAX:
        oldest = min(_kline_cache.items(), key=lambda kv: kv[1][1])[0]
        del _kline_cache[oldest]
    _kline_cache[key] = (data, now)
    return data
```

**缓存TTL说明**：
- 历史日期K线不变，但当日K线盘中会变 → TTL设5分钟（折中）
- 或按 end_date 区分：历史日期缓存1小时，当日不缓存/短缓存

### 4.3 前端：日K渲染（ECharts candlestick）

```javascript
let _bondKlineChart = null;

async function loadBondKlineData(bondCode) {
    try {
        const end = getSelectedDate() || '';  // 历史日期回看
        const resp = await fetch(`/api/monitor/kline/bond/${bondCode}?n=120${end ? '&end='+end : ''}`);
        const result = await resp.json();
        if (result.success && result.data.length) {
            renderBondKlineChart(result.data);
        }
    } catch (e) { console.warn('日K加载失败', e); }
}

function renderBondKlineChart(data) {
    const dom = document.getElementById('bond-kline-chart');
    if (!_bondKlineChart) _bondKlineChart = echarts.init(dom);

    const dates = data.map(k => k.date);
    // ECharts candlestick 顺序: [open, close, low, high]
    const candles = data.map(k => [k.open, k.close, k.low, k.high]);

    _bondKlineChart.setOption({
        backgroundColor: 'transparent',
        grid: { top: 5, right: 5, bottom: 18, left: 42 },
        xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, color: '#8b92b0' },
                 axisLine: { lineStyle: { color: '#2a2f4a' } } },
        yAxis: { scale: true, axisLabel: { fontSize: 9, color: '#8b92b0' },
                 splitLine: { lineStyle: { color: 'rgba(42,47,74,0.5)' } } },
        tooltip: { trigger: 'axis', backgroundColor: 'rgba(30,35,60,0.95)',
                   textStyle: { color: '#fff', fontSize: 11 } },
        series: [
            { type: 'candlestick', data: candles,
              itemStyle: { color: '#ff4757', color0: '#00d084',        // 红涨绿跌
                           borderColor: '#ff4757', borderColor0: '#00d084' } },
            { type: 'line', name: 'MA5', data: data.map(k=>k.ma5), smooth: true,
              lineStyle: { width: 1, color: '#ffa502' }, symbol: 'none' },
            { type: 'line', name: 'MA20', data: data.map(k=>k.ma20), smooth: true,
              lineStyle: { width: 1, color: '#5352ed' }, symbol: 'none' }
        ]
    });
}
```

### 4.4 触发改造（分时+日K并行加载）

在 `showBondTickPopupDelayed` 里，分时和日K并行加载：
```javascript
// 立即加载分时（现有）
loadBondTickData(bondCode);
// 【新增】并行加载日K（不阻塞分时）
loadBondKlineData(bondCode);
```

### 4.5 智能定位增强（宽度580px）

```javascript
const popupWidth = 580;  // 320 → 580
// 右侧行悬停时，检测右边界，不够则向左展开（现有逻辑已处理left越界，
// 只需把 popupWidth 改 580，现有 if(left+popupWidth > innerWidth) 自动生效）
```

现有代码已有 `if (left + popupWidth > window.innerWidth - margin) left = ...` 越界处理，改宽度即可自动适配。

---

## 五、实施要点 & 风险控制

| 项 | 措施 |
|----|------|
| 分时图不受影响 | 左侧分时图代码完全不动，仅容器变窄240px |
| 日K加载失败 | 静默降级（console.warn），不影响分时显示 |
| 性能 | 日K仅120点，ECharts渲染<10ms；缓存命中<1ms |
| 历史回看 | end=getSelectedDate()，支持看历史某天的日K |
| 屏幕适配 | popupWidth=580 + 现有越界避让 |
| resize | 弹窗显示后 _bondKlineChart.resize() |

---

## 六、待你确认

1. **方案A（分时+日K横向并排）** + 我加的2个增强（智能定位、日K懒加载），确认？
2. 弹窗宽度 320 → **580px**，可接受？（或你想要更窄/更宽）
3. 日K图显示 **MA5+MA20** 两条均线，够吗？（还是要MA5/10/20/60全上）
4. 日K接口缓存TTL：历史1小时/当日5分钟，确认？
5. 悬停时**分时+日K并行加载**（都自动出），确认？

确认后我实施 + 验证（含真实数据渲染检查）。
