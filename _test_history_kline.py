# -*- coding: utf-8 -*-
import sys
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, 'src')

# 直接测试日K接口在历史日期下的行为
from gs2026.dashboard2.routes.monitor import _get_bond_daily_kline, _bond_kline_cache

CODE = '123261'

print("=== 1. 测试历史日期 end=20260810 ===")
# 清缓存确保走数据库
_bond_kline_cache.clear()
data = _get_bond_daily_kline(CODE, '20260810', 120)
print(f"  返回根数: {len(data)}")
if data:
    print(f"  首根: {data[0]['date']}")
    print(f"  末根: {data[-1]['date']} (应<=2026-08-10)")
    print(f"  MA5示例: {data[-1].get('ma5')}")

print("\n=== 2. 测试无end(最新) ===")
_bond_kline_cache.clear()
data2 = _get_bond_daily_kline(CODE, None, 120)
print(f"  返回根数: {len(data2)}")
if data2:
    print(f"  末根: {data2[-1]['date']}")

print("\n=== 3. 检查缓存键 ===")
for k in list(_bond_kline_cache.keys())[:3]:
    print(f"  缓存键: {k}")
