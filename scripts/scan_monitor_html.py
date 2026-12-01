"""扫描monitor.html中的section ID和scheduler相关"""
import re

with open(r'F:\pyworkspace2026\gs2026\src\gs2026\dashboard2\templates\monitor.html', 'r', encoding='utf-8') as f:
    content = f.read()

lines = content.split('\n')
print(f"Total lines: {len(lines)}")
print(f"File size: {len(content)/1024:.1f} KB")

# 找所有 id="xxx" 
ids = re.findall(r'id="([^"]+)"', content)
unique_ids = sorted(set(ids))
print(f"\nUnique IDs ({len(unique_ids)}):")
for i in unique_ids[:50]:
    print(f"  {i}")

# 找 scheduler / 定时 / 调度 相关
keywords = ['scheduler', '定时', '调度', 'cron', 'heartbeat']
print(f"\n=== 关键词匹配 ===")
for kw in keywords:
    positions = [i+1 for i, line in enumerate(lines) if kw.lower() in line.lower()]
    if positions:
        print(f"  '{kw}' 出现在行: {positions[:10]}")

# 找 monitor.html 中的主要 section 结构
print(f"\n=== 主要 section/panel ===")
for i, line in enumerate(lines):
    if re.search(r'<div[^>]+class="panel"', line) or re.search(r'<section', line):
        print(f"  Line {i+1}: {line.strip()[:120]}")
