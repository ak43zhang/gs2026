# -*- coding: utf-8 -*-
import sys
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, 'src')
from gs2026.utils.mysql_util import get_mysql_tool
from sqlalchemy import text
import pandas as pd

mt = get_mysql_tool()

CODE = '123261'
END = '2026-08-10'

print("=== 测试SQL参数化查询 ===")
with mt.engine.connect() as conn:
    sql = text("""
        SELECT date, open, close, ma5 FROM data_bond_daily_ods
        WHERE bond_code = :code AND date <= :end
        ORDER BY date DESC LIMIT 5
    """)
    df = pd.read_sql(sql, conn, params={'code': CODE, 'end': END})
    print(f"查询条件: code={CODE}, end={END}")
    print(f"返回行数: {len(df)}")
    print(df.to_string())
