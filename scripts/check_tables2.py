"""检查现有表命名 - 直接连MySQL，不import gs2026"""
import pymysql

conn = pymysql.connect(host='192.168.0.101', port=3306, user='root', password='123456', database='gs')
cursor = conn.cursor()
cursor.execute("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA='gs' ORDER BY TABLE_NAME")
tables = [r[0] for r in cursor.fetchall()]

sys_tables = [t for t in tables if t.startswith('sys_')]
other_tables = [t for t in tables if not t.startswith('sys_')]

print(f"系统表 (sys_ 前缀): {len(sys_tables)} 个")
for t in sys_tables:
    print(f"  {t}")

print(f"\n业务/数据表 (无前缀): {len(other_tables)} 个")
for t in other_tables:
    print(f"  {t}")

# 检查monitor_开头的
monitor_tables = [t for t in tables if t.startswith('monitor_')]
print(f"\nmonitor_ 开头的表: {len(monitor_tables)} 个")
for t in monitor_tables[:15]:
    print(f"  {t}")

conn.close()
