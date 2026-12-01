"""查看monitor.html尾部结构"""
with open(r'F:\pyworkspace2026\gs2026\src\gs2026\dashboard2\templates\monitor.html', 'r', encoding='utf-8') as f:
    lines = f.readlines()

print(f"Total lines: {len(lines)}")
print("\n=== Last 30 lines ===")
for i, line in enumerate(lines[-30:], len(lines)-29):
    print(f"{i}: {line.rstrip()}")

print("\n=== 查找 </body> 位置 ===")
for i, line in enumerate(lines):
    if '</body>' in line:
        print(f"</body> at line {i+1}")
    if '</html>' in line:
        print(f"</html> at line {i+1}")
