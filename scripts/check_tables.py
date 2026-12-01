"""检查现有表命名和进程信息"""
import sys
sys.path.insert(0, 'F:/pyworkspace2026/gs2026/src')

from gs2026.utils.mysql_util import create_engine
from sqlalchemy import text

# engine = get_engine()
engine = create_engine('mysql+pymysql://root:123456@192.168.0.101:3306/gs')
with engine.connect() as conn:
    # 所有表
    tables = conn.execute(text(
        "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA='gs' ORDER BY TABLE_NAME"
    )).fetchall()
    
    print("=== 全部表 ===")
    sys_tables = []
    data_tables = []
    for t in tables:
        name = t[0]
        if name.startswith('sys_'):
            sys_tables.append(name)
        else:
            data_tables.append(name)
    
    print(f"\n系统表 (sys_ 前缀): {len(sys_tables)} 个")
    for t in sys_tables:
        print(f"  {t}")
    
    print(f"\n数据/业务表 (无前缀): {len(data_tables)} 个")
    for t in data_tables:
        print(f"  {t}")
    
    # 检查是否有 monitor_ 开头的表
    monitor_tables = [t[0] for t in tables if t[0].startswith('monitor_')]
    print(f"\nmonitor_ 开头的表: {len(monitor_tables)} 个")
    for t in monitor_tables[:10]:
        print(f"  {t}")
    if len(monitor_tables) > 10:
        print(f"  ... 还有 {len(monitor_tables)-10} 个")
