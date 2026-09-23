// 端到端验证：模拟真实的 保存(monitor) → localStorage → 同步(backtrace) 完整数据流
// 使用与真实代码一致的逻辑

// ========== 阶段1: monitor.html 保存逻辑（修复后）==========
function getFloatOrNull(v){ if(v===undefined||v===null||v==='')return null; const f=parseFloat(v); return isNaN(f)?null:f; }
function getBool(v){ return Boolean(v); }
function getIntOrZero(v){ return parseInt(v)||0; }

// 真实PIPELINE中所有inputId类型 + 代表性其他类型
const STOCK_PIPELINE = {
  'change_range':     { minId:'stock-change-min', maxId:'stock-change-max', kind:'predicate' },
  'topn_count':       { selectId:'stock-topn-count-rank', kind:'ranking' },
  'market_tick_diff_filter': { checkId:'stock-market-tick-diff-filter', kind:'predicate' },
  'min1_amount_topn': { inputId:'stock-min1-amount-topn', kind:'ranking' },
  'stop_duration_lt': { inputId:'stock-stop-duration-lt', kind:'ranking' },
  'net_ratio_gt':     { inputId:'stock-net-ratio-gt', kind:'predicate' },
};

// 用户在监控页设置的值
const state = {
  'stock-change-min':'2', 'stock-change-max':'8',
  'stock-topn-count-rank':'50',
  'stock-market-tick-diff-filter':true,
  'stock-min1-amount-topn':'15',
  'stock-stop-duration-lt':'45',
  'stock-net-ratio-gt':'1.2',
};

const stockFilters = {};
for(const [id,config] of Object.entries(STOCK_PIPELINE)){
  const fieldName='stock_'+id;
  const kind=config.kind;
  if(config.checkId){ stockFilters[fieldName]=getBool(state[config.checkId]); }
  else if(config.selectId){ stockFilters[fieldName]=getIntOrZero(state[config.selectId]); stockFilters[fieldName+'_mode']=kind; }
  else if(config.minId&&config.maxId){ stockFilters[fieldName+'_min']=getFloatOrNull(state[config.minId]); stockFilters[fieldName+'_max']=getFloatOrNull(state[config.maxId]); stockFilters[fieldName+'_mode']=kind; }
  else if(config.inputId){ stockFilters[fieldName]=getFloatOrNull(state[config.inputId])||0; stockFilters[fieldName+'_mode']=kind; }
  else { stockFilters[fieldName+'_mode']=kind; }
}

// 存入localStorage(模拟)
const localStorage_data = JSON.stringify({stock: stockFilters, bond:{}, version:'2.1'});
console.log('=== 阶段1: 保存到 localStorage 的内容 ===');
console.log(JSON.stringify(JSON.parse(localStorage_data).stock, null, 2));

// ========== 阶段2: backtrace.js 同步逻辑 ==========
// 真实映射表（股票部分节选）
const fieldMappings_stock = {
  stock_change_range_min:'stockChangeMin', stock_change_range_max:'stockChangeMax',
  stock_topn_count:'stockTopNCount',
  stock_market_tick_diff_filter:'stockMarketTickDiffFilter',
  stock_min1_amount_topn:'stockMin1AmountTopN',
  stock_stop_duration_lt:'stockStopDurationLt',
  stock_net_ratio_gt:'stockNetRatioGt',
};

// 模拟回溯页DOM元素（用对象模拟）
const domElements = {
  stockChangeMin:{value:'',type:'number'}, stockChangeMax:{value:'',type:'number'},
  stockTopNCount:{value:'',type:'number'},
  stockMarketTickDiffFilter:{checked:false,type:'checkbox'},
  stockMin1AmountTopN:{value:'',type:'number'},
  stockStopDurationLt:{value:'',type:'number'},
  stockNetRatioGt:{value:'',type:'number'},
};

const filters = JSON.parse(localStorage_data);
console.log('\n=== 阶段2: 同步到回溯页表单 ===');
let syncCount=0;
for(const [field,elementId] of Object.entries(fieldMappings_stock)){
  const value=filters.stock[field];
  if(value===undefined||value===null) { continue; }
  const el=domElements[elementId];
  if(!el){ console.log(`  [警告] 元素不存在: ${elementId}`); continue; }
  if(el.type==='checkbox') el.checked=Boolean(value);
  else el.value=String(value);
  syncCount++;
  console.log(`  ${field} -> ${elementId}: ${el.type==='checkbox'?el.checked:el.value}`);
}

// ========== 验证 ==========
console.log('\n=== 端到端验证结果 ===');
const expects = [
  ['stockStopDurationLt','value','45','停攻时长'],
  ['stockNetRatioGt','value','1.2','净额比'],
  ['stockMin1AmountTopN','value','15','1分钟金额前N'],
  ['stockChangeMin','value','2','涨幅下限(区间_range命名)'],
  ['stockTopNCount','value','50','前N次数'],
  ['stockMarketTickDiffFilter','checked',true,'tick过滤开关'],
];
let allPass=true;
for(const [elId,prop,exp,label] of expects){
  const actual=domElements[elId][prop];
  const pass=actual===exp;
  if(!pass)allPass=false;
  console.log(`${pass?'✓':'❌'} ${label}: 回溯页${elId}.${prop}=${JSON.stringify(actual)} (期望${JSON.stringify(exp)})`);
}
console.log('\n'+(allPass?'✅ 端到端全部通过：监控页设值→保存→同步到回溯页，数据完整闭环':'❌ 存在失败'));
