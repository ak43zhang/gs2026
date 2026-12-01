"""找到monitor.html中脚本区域的开始位置"""
with open(r'F:\pyworkspace2026\gs2026\src\gs2026\dashboard2\templates\monitor.html', 'r', encoding='utf-8') as f:
    lines = f.readlines()

# 找所有 <script 标签
for i, line in enumerate(lines):
    stripped = line.strip()
    if stripped.startswith('<script') and 'src=' not in stripped:
        print(f"Inline <script> at line {i+1}: {stripped[:80]}")
    elif stripped == '</script>':
        print(f"</script> at line {i+1}")
    elif '阅读进度' in line:
        print(f"阅读进度 at line {i+1}: {stripped[:80]}")

# 找最后一个 </div> （可能是主容器闭合）
print("\n=== 最后10个 </div> ===")
div_positions = [(i+1, line.strip()) for i, line in enumerate(lines) if '</div>' in line]
for pos, line in div_positions[-10:]:
    print(f"  Line {pos}: {line[:80]}")
