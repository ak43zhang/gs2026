# -*- coding: utf-8 -*-
import sys
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, 'src')
from gs2026.utils.mysql_util import get_mysql_tool
from sqlalchemy import text

mt = get_mysql_tool()

# 检查 date 字段格式
with mt.engine.connect() as conn:
    r = conn.execute(text("SELECT date, open FROM data_bond_daily_ods WHERE bond_code='123261' ORDER BY date DESC LIMIT 3"))
    for row in r:
        print(f"date={row[0]}, type={type(row[0])}, open={row[1]}")
