import sys
sys.path.insert(0, 'F:/pyworkspace2026/gs2026/src')
from gs2026.utils.config_util import get_engine
from sqlalchemy import text
import re

engine = get_engine()
with engine.connect() as conn:
    rows = conn.execute(text("""
        SELECT table_name, table_rows,
               ROUND((data_length+index_length)/1024/1024,1) AS size_mb
        FROM information_schema.tables 
        WHERE table_schema=DATABASE() AND table_name LIKE 'monitor_%'
        ORDER BY table_name
    """)).fetchall()

    # 分离：日期后缀表 vs 基础表（无日期后缀）
    date_pat = re.compile(r'_(\d{8}|\d{6}|\d{4})$')
    base_tables = []
    for name, trows, size in rows:
        if not date_pat.search(name):
            base_tables.append((name, trows or 0, size or 0))

    print(f"=== monitor_* 基础表（无日期后缀，共{len(base_tables)}张）===")
    for name, trows, size in sorted(base_tables):
        print(f"  {name}: {trows}行, {size:.1f}MB")
