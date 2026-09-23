import sys
sys.path.insert(0, 'F:/pyworkspace2026/gs2026/src')
from gs2026.utils.config_util import get_engine
from sqlalchemy import text

engine = get_engine()
with engine.connect() as conn:
    # 所有表 + 行数估算 + 数据大小
    rows = conn.execute(text("""
        SELECT table_name, table_rows,
               ROUND((data_length+index_length)/1024/1024, 1) AS size_mb
        FROM information_schema.tables 
        WHERE table_schema=DATABASE()
        ORDER BY table_name
    """)).fetchall()

    monitor_tables = []
    other_tables = []
    for r in rows:
        name, trows, size = r[0], r[1] or 0, r[2] or 0
        if name.startswith('monitor_'):
            monitor_tables.append((name, trows, size))
        else:
            other_tables.append((name, trows, size))

    print(f"总表数: {len(rows)}")
    print(f"monitor_* 表数: {len(monitor_tables)}")
    print(f"其他表数: {len(other_tables)}")

    # monitor 表按前缀归类（去掉日期后缀）
    import re
    def strip_date(name):
        return re.sub(r'_\d{8}$|_\d{6}$|_\d{4}$', '_{date}', name)

    print("\n=== monitor_* 表前缀归类 ===")
    prefix_map = {}
    total_monitor_size = 0
    for name, trows, size in monitor_tables:
        p = strip_date(name)
        if p not in prefix_map:
            prefix_map[p] = {'count': 0, 'rows': 0, 'size': 0}
        prefix_map[p]['count'] += 1
        prefix_map[p]['rows'] += trows
        prefix_map[p]['size'] += size
        total_monitor_size += size
    for p in sorted(prefix_map.keys()):
        info = prefix_map[p]
        print(f"  {p}: {info['count']}张, 共{info['rows']}行, {info['size']:.1f}MB")
    print(f"\nmonitor_* 总大小: {total_monitor_size:.1f}MB")

    print("\n=== 非monitor表（前30，按大小降序）===")
    other_by_size = sorted(other_tables, key=lambda x: -x[2])
    for name, trows, size in other_by_size[:30]:
        print(f"  {name}: {trows}行, {size:.1f}MB")
