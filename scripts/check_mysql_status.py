"""通过 SQL 查询 MySQL 状态和错误"""
import sys
sys.path.insert(0, r'F:\pyworkspace2026\gs2026\src')

from sqlalchemy import create_engine, text
import pandas as pd

engine = create_engine('mysql+pymysql://root:123456@192.168.0.102:3306/gs?charset=utf8&ssl_disabled=True', pool_pre_ping=True)

with engine.connect() as conn:
    # 1. InnoDB 状态
    print("=== InnoDB Status (错误相关) ===")
    result = conn.execute(text("SHOW ENGINE INNODB STATUS"))
    for row in result:
        status = row[2]
        # 只取最后 3000 字符，重点看 LATEST DETECTED DEADLOCK 和 ERROR 部分
        print(status[-3000:])
    
    # 2. 变量检查
    print("\n=== 关键变量 ===")
    for var in ['innodb_data_file_path', 'innodb_file_per_table', 'innodb_autoextend_increment',
                'max_allowed_packet', 'innodb_log_file_size', 'innodb_strict_mode']:
        result = conn.execute(text(f"SHOW VARIABLES LIKE '{var}'"))
        for row in result:
            print(f"  {row[0]}: {row[1]}")
    
    # 3. 最近写入失败的记录 - 检查 sssj 表是否有 NULL/异常
    print("\n=== 今日债券 sssj 异常数据检查 ===")
    today = '20261009'
    
    # 检查最新时间点是否有 NULL price
    result = conn.execute(text(f"""
        SELECT time, COUNT(*) as total, 
               SUM(CASE WHEN price IS NULL OR price = 0 THEN 1 ELSE 0 END) as zero_price,
               SUM(CASE WHEN bond_code IS NULL THEN 1 ELSE 0 END) as null_code,
               SUM(CASE WHEN change_pct IS NULL OR change_pct != change_pct THEN 1 ELSE 0 END) as nan_pct
        FROM monitor_zq_sssj_{today}
        WHERE time >= '14:30:00'
        GROUP BY time
        ORDER BY time DESC
        LIMIT 10
    """))
    print("  14:30后各时间点数据质量:")
    for row in result:
        print(f"    {row[0]}: total={row[1]}, zero_price={row[2]}, null_code={row[3]}, nan_pct={row[4]}")
    
    # 4. 看本川转债最后写入时间和之后的 tick 是否有它
    print("\n=== 本川转债写入时间线 ===")
    result = conn.execute(text(f"""
        SELECT time, price, change_pct, volume
        FROM monitor_zq_sssj_{today}
        WHERE bond_code = '123268'
        ORDER BY time DESC
        LIMIT 10
    """))
    for row in result:
        print(f"  {row[0]}: price={row[1]}, change_pct={row[2]}, volume={row[3]}")
    
    # 14:30 之后有哪些债券
    print("\n=== 14:30后有的债券 vs 14:00前有的债券 ===")
    result = conn.execute(text(f"""
        SELECT 
            (SELECT COUNT(DISTINCT bond_code) FROM monitor_zq_sssj_{today} WHERE time >= '14:30:00') as recent_count,
            (SELECT COUNT(DISTINCT bond_code) FROM monitor_zq_sssj_{today} WHERE time < '14:00:00') as early_count
    """))
    for row in result:
        print(f"  14:30后唯一债券: {row[0]}, 14:00前唯一债券: {row[1]}")
