"""检查 MySQL 错误日志和 ssj 表结构"""
import sys, os
sys.path.insert(0, r'F:\pyworkspace2026\gs2026\src')

from sqlalchemy import create_engine, text

engine = create_engine('mysql+pymysql://root:123456@192.168.0.102:3306/gs?charset=utf8&ssl_disabled=True', pool_pre_ping=True)
today = '20261009'

with engine.connect() as conn:
    # 1. 查 MySQL 错误日志 - 通过 performance_schema
    print("=== 最近错误事件 ===")
    try:
        result = conn.execute(text("""
            SELECT EVENT_NAME, MESSAGE_TEXT, OCCURRED_AT
            FROM performance_schema.error_log
            ORDER BY OCCURRED_AT DESC
            LIMIT 20
        """))
        for row in result:
            print(f"  {row[2]}: [{row[0]}] {row[1][:200]}")
    except Exception as e:
        print(f"  error_log 不可用: {e}")
    
    # 2. 查 ssj 表结构和大小
    print("\n=== sssj 表信息 ===")
    result = conn.execute(text(f"""
        SELECT 
            table_name,
            engine,
            ROUND((data_length + index_length) / 1024 / 1024, 2) AS size_mb,
            data_length, index_length,
            auto_increment,
            table_rows
        FROM information_schema.TABLES
        WHERE table_schema = 'gs'
          AND table_name LIKE 'monitor_zq_sssj_{today}'
    """))
    for row in result:
        print(f"  table: {row[0]}")
        print(f"  engine: {row[1]}")
        print(f"  size: {row[2]} MB")
        print(f"  data_length: {row[3]/1024/1024:.2f} MB")
        print(f"  index_length: {row[4]/1024/1024:.2f} MB")
        print(f"  auto_increment: {row[5]}")
        print(f"  table_rows: {row[6]}")
    
    # 3. 查看14:00:03 和 14:00:06 的具体数据
    print("\n=== 14:00:03 数据(最后全量) ===")
    result = conn.execute(text(f"""
        SELECT bond_code, bond_name, price, change_pct, volume
        FROM monitor_zq_sssj_{today}
        WHERE time = '14:00:03'
        ORDER BY bond_code
        LIMIT 5
    """))
    for row in result:
        print(f"  {row}")
    
    print(f"\n  14:00:03 总行数: ", end="")
    result = conn.execute(text(f"SELECT COUNT(*) FROM monitor_zq_sssj_{today} WHERE time = '14:00:03'"))
    print(result.scalar())
    
    print(f"\n=== 14:00:06 数据(首次降量) ===")
    result = conn.execute(text(f"""
        SELECT bond_code, bond_name, price, change_pct, volume
        FROM monitor_zq_sssj_{today}
        WHERE time = '14:00:06'
        ORDER BY bond_code
        LIMIT 5
    """))
    for row in result:
        print(f"  {row}")
    
    print(f"\n  14:00:06 总行数: ", end="")
    result = conn.execute(text(f"SELECT COUNT(*) FROM monitor_zq_sssj_{today} WHERE time = '14:00:06'"))
    print(result.scalar())
    
    # 4. 查所有 sssj 表（看是不是只有今天有问题）
    print("\n=== 所有 monitor_zq_sssj 表 ===")
    result = conn.execute(text("""
        SELECT table_name, table_rows,
               ROUND((data_length + index_length) / 1024 / 1024, 2) AS size_mb
        FROM information_schema.TABLES
        WHERE table_schema = 'gs'
          AND table_name LIKE 'monitor_zq_sssj%'
        ORDER BY table_name DESC
        LIMIT 10
    """))
    for row in result:
        print(f"  {row[0]}: {row[1]} rows, {row[2]} MB")
