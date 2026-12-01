"""查看monitor.html中'定时'关键词上下文"""
with open(r'F:\pyworkspace2026\gs2026\src\gs2026\dashboard2\templates\monitor.html', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i, line in enumerate(lines):
    if '定时' in line:
        print(f"Line {i+1}: {line.rstrip()}")
