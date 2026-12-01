"""查找 MySQL 配置和数据目录"""
import subprocess, os, glob

# 找 MySQL 安装
for p in [r'C:\Program Files\MySQL', r'C:\ProgramData\MySQL', r'C:\mysql']:
    if os.path.exists(p):
        for root, dirs, files in os.walk(p):
            for f in files:
                if f.endswith('.cnf') or f.endswith('.ini') or f == 'my.ini':
                    print(f'Found config: {os.path.join(root, f)}')

# 找 MySQL 服务
r = subprocess.run(['powershell', '-NoProfile', '-Command', 
    'Get-Service | Where-Object { $_.Name -match \"(?i)mysql\" } | Select-Object Name, Status, StartName | Format-List'],
    capture_output=True, text=True, encoding='gbk')
print('=== MySQL Services ===')
print(r.stdout)

# 找 MySQL 进程和数据目录
r2 = subprocess.run(['powershell', '-NoProfile', '-Command',
    'Get-Process | Where-Object { $_.Name -match \"(?i)mysqld\" } | Select-Object Name, Path | Format-List'],
    capture_output=True, text=True, encoding='gbk')
print('=== MySQL Process ===')
print(r2.stdout)
