"""深入分析：152只债券问题"""
import sys
sys.path.insert(0, r'F:\pyworkspace2026\gs2026\src')

from sqlalchemy import create_engine, text
import pandas as pd

engine = create_engine('mysql+pymysql://root:123456@192.168.0.102:3306/gs?charset=utf8&ssl_disabled=True', pool_pre_ping=True)
today = '20261009'

with engine.connect() as conn:
    # 1. 每个时间点的行数 - 找310降到152的转折点
    print("=== 每时间点行数 ===")
    result = conn.execute(text(f"""
        SELECT time, COUNT(*) as cnt, COUNT(DISTINCT bond_code) as bonds
        FROM monitor_zq_sssj_{today}
        GROUP BY time
        ORDER BY time ASC
    """))
    rows = result.fetchall()
    print(f"总时间点数: {len(rows)}")
    
    for i, row in enumerate(rows):
        t, cnt, bonds = row
        if cnt < 200:
            print(f"  {t}: {cnt}条 ({bonds}只)")
    
    # 找下降点
    print("\n=== 寻找310->152下降点 ===")
    for i in range(1, len(rows)):
        prev_cnt = rows[i-1][1]
        curr_cnt = rows[i][1]
        if prev_cnt >= 250 and curr_cnt < 200:
            print(f"  *** DROP at {rows[i][0]}: {prev_cnt} -> {curr_cnt} ***")
        elif prev_cnt >= 200 and curr_cnt < 200:
            print(f"  Possible drop: {rows[i][0]}: {prev_cnt} -> {curr_cnt}")
    
    # 2. 下降前最后一个310+的时间点
    print("\n=== 最后几个全量时间点 ===")
    for row in rows:
        t, cnt, bonds = row
        if cnt >= 250:
            last_full = t
    print(f"  最后一个全量时间点: {last_full}")
    
    # 3. 152只债券是哪152只
    print("\n=== 14:30后有的债券 vs 14:00前有的债券 ===")
    result = conn.execute(text(f"""
        SELECT 
            (SELECT COUNT(DISTINCT bond_code) FROM monitor_zq_sssj_{today} WHERE time >= '14:30:00') as recent_count,
            (SELECT COUNT(DISTINCT bond_code) FROM monitor_zq_sssj_{today} WHERE time <= '14:00:00') as early_count
    """))
    for row in result:
        print(f"  14:30后: {row[0]}只, 14:00前: {row[1]}只")
    
    # 4. 看本川转债最后写入时间
    print("\n=== 本川转债写入历史 ===")
    result = conn.execute(text(f"""
        SELECT time, price, change_pct, volume
        FROM monitor_zq_sssj_{today}
        WHERE bond_code = '123268'
        ORDER BY time DESC
        LIMIT 5
    """))
    for row in result:
        print(f"  {row[0]}: price={row[1]}, change_pct={row[2]}, vol={row[3]}")
    
    # 5. 检查是否有错误日志表
    print("\n=== 检查错误相关表 ===")
    for tbl_name in ['error_log', 'mysql_error', 'slow_requests', 'slow_queries']:
        result = conn.execute(text(f"SHOW TABLES LIKE '{tbl_name}'"))
        if result.fetchone():
            cnt = conn.execute(text(f"SELECT COUNT(*) FROM {tbl_name}")).scalar()
            print(f"  {tbl_name}: {cnt} rows")
            if cnt > 0:
                result2 = conn.execute(text(f"SELECT * FROM {tbl_name} ORDER BY id DESC LIMIT 3"))
                for r in result2:
                    print(f"    {r}")
