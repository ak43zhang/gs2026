# -*- coding: utf-8 -*-
import sys
sys.stdout.reconfigure(encoding='utf-8')
import requests

# 测试前端实际调用的URL
BASE = 'http://127.0.0.1:8080'  # 生产服务
CODE = '123261'

print("=== 测试1: 无end (最新) ===")
try:
    r = requests.get(f'{BASE}/api/monitor/kline/bond/{CODE}?n=120', timeout=10)
    print(f"  HTTP {r.status_code}")
    if r.status_code == 200:
        j = r.json()
        print(f"  success={j.get('success')}, count={j.get('count')}")
        if j.get('data'):
            print(f"  末根: {j['data'][-1]['date']}")
except Exception as e:
    print(f"  错误: {e}")

print("\n=== 测试2: end=20260810 (历史) ===")
try:
    r = requests.get(f'{BASE}/api/monitor/kline/bond/{CODE}?n=120&end=20260810', timeout=10)
    print(f"  HTTP {r.status_code}")
    if r.status_code == 200:
        j = r.json()
        print(f"  success={j.get('success')}, count={j.get('count')}")
        if j.get('data'):
            print(f"  末根: {j['data'][-1]['date']} (应<=2026-08-10)")
    else:
        print(f"  响应: {r.text[:200]}")
except Exception as e:
    print(f"  错误: {e}")

print("\n=== 测试3: 模拟前端URL构造 ===")
end = '20260810'  # getSelectedDate() 返回
url = f'/api/monitor/kline/bond/{CODE}?n=120{end and "&end="+end or ""}'
print(f"  构造URL: {url}")
