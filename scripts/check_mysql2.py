"""从 MySQL 配置读取 datadir 并检查数据库大小"""
import configparser, os, glob

# 读取 my.ini
cfg_path = r'C:\ProgramData\MySQL\MySQL Server 8.0\my.ini'
config = configparser.ConfigParser()
config.read(cfg_path)
datadir = config.get('mysqld', 'datadir', fallback=None)
print(f'datadir: {datadir}')

if datadir:
    # 列出所有数据库大小
    for db_dir in glob.glob(os.path.join(datadir, '*')):
        if os.path.isdir(db_dir):
            total = sum(os.path.getsize(os.path.join(r,f)) for r,d,fs in os.walk(db_dir) for f in fs)
            dbname = os.path.basename(db_dir)
            print(f'  {dbname}: {total/1024/1024:.1f} MB')
            
            # 列出该库下的表
            for tbl_dir in glob.glob(os.path.join(db_dir, '*')):
                if os.path.isdir(tbl_dir):
                    tbl_size = sum(os.path.getsize(os.path.join(r,f)) for r,d,fs in os.walk(tbl_dir) for f in fs)
                    tblname = os.path.basename(tbl_dir)
                    if tbl_size > 1024*1024:  # >1MB 才显示
                        print(f'    {tblname}: {tbl_size/1024/1024:.1f} MB')
