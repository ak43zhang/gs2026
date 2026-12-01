"""连接远程 MySQL 检查磁盘和表数据"""
import sys
sys.path.insert(0, r'F:\pyworkspace2026\gs2026\src')

from sqlalchemy import create_engine, text
import pandas as pd

engine = create_engine('mysql+pymysql://root:123456@192.168.0.102:3306/gs?charset=utf8&ssl_disabled=True', pool_pre_ping=True)

with engine.connect() as conn:
    # 1. 磁盘空间
    print("=== 磁盘空间 ===")
    result = conn.execute(text("""
        SELECT @@datadir AS datadir, 
               @@version AS version,
               @@innodb_data_file_path AS innodb_file
    """))
    for row in result:
        print(f"  datadir: {row[0]}")
        print(f"  version: {row[1]}")
        print(f"  innodb_data_file_path: {row[2]}")
    
    # 2. 各数据库大小
    print("\n=== 数据库大小 (MB) ===")
    result = conn.execute(text("""
        SELECT table_schema, 
               ROUND(SUM(data_length + index_length) / 1024 / 1024, 2) AS size_mb,
               ROUND(SUM(data_length) / 1024 / 1024, 2) AS data_mb,
               ROUND(SUM(index_length) / 1024 / 1024, 2) AS idx_mb
        FROM information_schema.TABLES
        GROUP BY table_schema
        ORDER BY size_mb DESC
    """))
    for row in result:
        print(f"  {row[0]}: total={row[1]}MB, data={row[2]}MB, idx={row[3]}MB")
    
    # 3. gs 库下的大表
    print("\n=== gs 库大表 (>1MB) ===")
    result = conn.execute(text("""
        SELECT table_name,
               ROUND((data_length + index_length) / 1024 / 1024, 2) AS size_mb,
               ROUND(data_length / 1024 / 1024, 2) AS data_mb,
               table_rows
        FROM information_schema.TABLES
        WHERE table_schema = 'gs'
          AND (data_length + index_length) > 1024 * 1024
        ORDER BY size_mb DESC
    """))
    for row in result:
        print(f"  {row[0]}: {row[1]}MB (data={row[2]}MB, rows={row[3]})")
    
    # 4. 今天债券 sssj 表
    print("\n=== 今日债券 sssj 表 ===")
    today = '20261009'
    result = conn.execute(text(f"SHOW TABLES LIKE 'monitor_zq_sssj_{today}'"))
    tables = result.fetchall()
    print(f"  表存在: {len(tables) > 0}")
    
    if tables:
        result = conn.execute(text(f"""
            SELECT COUNT(*) as total_rows,
                   COUNT(DISTINCT bond_code) as unique_bonds,
                   COUNT(DISTINCT time) as time_points,
                   MIN(time) as min_time,
                   MAX(time) as max_time
            FROM monitor_zq_sssj_{today}
        """))
        row = result.fetchone()
        print(f"  总行数: {row[0]}")
        print(f"  唯一债券数: {row[1]}")
        print(f"  时间点数: {row[2]}")
        print(f"  时间范围: {row[3]} ~ {row[4]}")
        
        # 最新时间点数据量
        result = conn.execute(text(f"""
            SELECT time, COUNT(*) as cnt
            FROM monitor_zq_sssj_{today}
            GROUP BY time
            ORDER BY time DESC
            LIMIT 5
        """))
        print(f"\n  最近5个时间点:")
        for row in result:
            print(f"    {row[0]}: {row[1]} 条")
        
        # 检查本川转债
        result = conn.execute(text(f"""
            SELECT bond_code, bond_name, price, change_pct, volume, time
            FROM monitor_zq_sssj_{today}
            WHERE bond_code = '123268'
            ORDER BY time DESC
            LIMIT 3
        """))
        print(f"\n  本川转债 (123268) 最新3条:")
        for row in result:
            print(f"    time={row[5]}, price={row[2]}, change_pct={row[3]}, volume={row[4]}")
