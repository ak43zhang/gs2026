"""诊断 MySQL 磁盘和表大小"""
import subprocess

# 磁盘空间
r = subprocess.run(['wmic', 'logicaldisk', 'get', 'size,freespace,caption'], capture_output=True, text=True)
print('=== 磁盘空间 ===')
print(r.stdout)

# MySQL 数据目录
import os
mysql_dirs = [
    r'C:\ProgramData\MySQL',
    r'C:\Program Files\MySQL',
    r'D:\MySQL',
    r'C:\mysql\data',
]
for d in mysql_dirs:
    if os.path.exists(d):
        total = 0
        for root, dirs, files in os.walk(d):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except:
                    pass
        print(f'MySQL dir {d}: {total/1024/1024:.1f} MB')

# 找 MySQL 配置中的 datadir
r2 = subprocess.run(['sc', 'query', 'type=', 'service', 'state=', 'all'], capture_output=True, text=True)
print('=== Services with MySQL ===')
for line in r2.stdout.split('\n'):
    if 'MYSQL' in line.upper() or 'MARIADB' in line.upper():
        print(line)
