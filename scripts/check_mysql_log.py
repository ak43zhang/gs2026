"""检查 MySQL 写入错误日志和磁盘空间"""
import subprocess, os

# 1. 错误日志最后 100 行
err_log = r'F:\mysql8\Data\DESKTOP-CUQ6E94.err'
if os.path.exists(err_log):
    size = os.path.getsize(err_log)
    print(f'Error log size: {size/1024:.0f} KB')
    with open(err_log, 'r', encoding='utf-8', errors='replace') as f:
        lines = f.readlines()
    print(f'Total lines: {len(lines)}')
    
    # 找最近的错误
    print('\n=== 最近错误 (最后50行含 error/Error/ERROR/warning/Warning/WARNING/full/disk) ===')
    error_lines = []
    for i, line in enumerate(lines):
        if any(kw in line for kw in ['error', 'Error', 'ERROR', 'warning', 'Warning', 'WARNING', 'full', 'disk', 'Disk', 'FULL', 'Out of', 'out of', 'INSERT', 'failed', 'Failed']):
            error_lines.append((i, line.strip()))
    
    # 最后20条错误
    for idx, line in error_lines[-30:]:
        print(f'  L{idx}: {line}')
    
    # 2. 最后20行日志（看最近状态）
    print('\n=== 日志最后 20 行 ===')
    for line in lines[-20:]:
        print(f'  {line.strip()}')
else:
    print(f'Error log not found: {err_log}')

# 3. 远程磁盘空间 (F: drive)
print('\n=== F: 盘空间 ===')
r = subprocess.run(['powershell', '-NoProfile', '-Command', 
    'Get-PSDrive F | Select-Object @{N=\"FreeGB\";E={[math]::Round($_.Free/1GB,2)}}, @{N=\"UsedGB\";E={[math]::Round($_.Used/1GB,2)}} | Format-List'],
    capture_output=True, text=True)
print(r.stdout)

# 4. MySQL datadir 大小
datadir = r'F:\mysql8\Data'
total = sum(os.path.getsize(os.path.join(r,f)) for r,d,fs in os.walk(datadir) for f in fs)
print(f'MySQL datadir total: {total/1024/1024:.0f} MB ({total/1024/1024/1024:.2f} GB)')

# ibdata1 大小
ibdata = os.path.join(datadir, 'ibdata1')
if os.path.exists(ibdata):
    print(f'ibdata1: {os.path.getsize(ibdata)/1024/1024:.0f} MB')
