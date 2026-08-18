# -*- coding: utf-8 -*-
import sys
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, 'src')
# 直接测试日K查询逻辑(绕过Flask engine, 用mysql_tool)
from gs2026.utils.mysql_util import get_mysql_tool
from sqlalchemy import text
import pandas as pd
from datetime import datetime

mt = get_mysql_tool()
engine = mt.engine

def get_kline(bond_code, end_date=None, n=120):
    date_cond = ""
    params = {'code': str(bond_code), 'n': int(n)}
    if end_date:
        ed = end_date.replace('-', '')
        params['end'] = f"{ed[:4]}-{ed[4:6]}-{ed[6:8]}"
        date_cond = "AND date <= :end"
    sql = text(f"""SELECT date, open, high, low, close, volume, ma5, ma10, ma20, ma60, pre_close, zf AS change_pct
        FROM data_bond_daily_ods WHERE bond_code = :code {date_cond} ORDER BY date DESC LIMIT :n""")
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params=params)
    if df.empty: return []
    df = df.iloc[::-1].reset_index(drop=True)
    df['date'] = df['date'].astype(str)
    return df.to_dict('records')

CODE = '123261'
print("=== 1. 最新120根日K ===")
data = get_kline(CODE, None, 120)
print(f"  返回{len(data)}根")
print(f"  首根: {data[0]['date']} O={data[0]['open']} C={data[0]['close']}")
print(f"  末根: {data[-1]['date']} O={data[-1]['open']} H={data[-1]['high']} L={data[-1]['low']} C={data[-1]['close']} MA5={data[-1]['ma5']} MA20={data[-1]['ma20']}")

print("\n=== 2. 历史回看 end=20260810 ===")
data2 = get_kline(CODE, '20260810', 120)
print(f"  返回{len(data2)}根, 末根日期={data2[-1]['date']} (应<=2026-08-10)")

print("\n=== 3. ECharts candlestick格式验证 ===")
last = data[-1]
print(f"  [open,close,low,high] = [{last['open']},{last['close']},{last['low']},{last['high']}]")
print(f"  时间升序: {data[0]['date']} → {data[-1]['date']} {'✅' if data[0]['date']<data[-1]['date'] else '❌'}")
