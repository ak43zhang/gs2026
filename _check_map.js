const fs = require('fs');
const js = fs.readFileSync('src/gs2026/dashboard2/static/js/backtrace.js', 'utf8');
const fields = [
  'stock_stop_duration_lt', 'stock_net_ratio_gt', 'stock_min1_amount_topn',
  'bond_stop_duration_lt', 'bond_min1_amount_topn',
  'bond_market_tick_diff_threshold', 'bond_market_tick_diff_filter'
];
console.log('=== 同步映射表(backtrace.js)字段覆盖检查 ===');
for (const f of fields) {
  // 检查是否作为映射key出现：  field: 'xxx'
  const re = new RegExp('\\b' + f + '\\s*:\\s*[\'"]');
  console.log((re.test(js) ? '[OK]      ' : '[MISSING] ') + f);
}
