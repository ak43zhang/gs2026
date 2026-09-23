import sys
sys.path.insert(0, 'F:/pyworkspace2026/gs2026/src')
from gs2026.utils.config_util import get_engine
from sqlalchemy import text

engine = get_engine()
targets = ['monitor_bond_stock_mapping','monitor_bond_info','monitor_industry_info']
with engine.connect() as conn:
    for t in targets:
        exists = conn.execute(text("""
            SELECT COUNT(*) FROM information_schema.tables 
            WHERE table_schema=DATABASE() AND table_name=:t
        """), {'t': t}).scalar()
        print(f"{t}: {'存在' if exists else '不存在'}")

    # 模糊查所有含 mapping/bond_info/industry 的表
    print("\n=== 含 mapping/bond_info/industry_info 的表 ===")
    rows = conn.execute(text("""
        SELECT table_name FROM information_schema.tables 
        WHERE table_schema=DATABASE() 
        AND (table_name LIKE '%mapping%' OR table_name LIKE '%bond_info%' 
             OR table_name LIKE '%industry_info%' OR table_name LIKE '%bond_stock%')
        ORDER BY table_name
    """)).fetchall()
    for r in rows:
        print(f"  {r[0]}")
