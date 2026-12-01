"""检查 MySQL data 目录下 gs2026 库的表大小"""
import os, glob

datadir = r'D:\mysql8\Data'

# 列出所有数据库目录
for db_dir in sorted(glob.glob(os.path.join(datadir, '*'))):
    if os.path.isdir(db_dir):
        dbname = os.path.basename(db_dir)
        total = 0
        tbl_sizes = []
        for tbl_dir in glob.glob(os.path.join(db_dir, '*')):
            if os.path.isdir(tbl_dir):
                tbl_size = sum(os.path.getsize(os.path.join(r,f)) for r,d,fs in os.walk(tbl_dir) for f in fs)
                tblname = os.path.basename(tbl_dir)
                tbl_sizes.append((tblname, tbl_size))
                total += tbl_size
        
        if total > 0:
            print(f'\n=== {dbname} ({total/1024/1024:.1f} MB) ===')
            for tblname, sz in sorted(tbl_sizes, key=lambda x: -x[1]):
                if sz > 100*1024:  # >100KB
                    print(f'  {tblname}: {sz/1024:.0f} KB')
