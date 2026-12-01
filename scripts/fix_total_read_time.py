from sqlalchemy import create_engine, text

engine = create_engine('mysql+pymysql://root:123456@192.168.0.103:3306/gs?charset=utf8', pool_pre_ping=True)

with engine.connect() as conn:
    # 1. 修改列类型
    conn.execute(text('ALTER TABLE reading_progress MODIFY COLUMN total_read_time BIGINT NOT NULL DEFAULT 0'))
    conn.commit()
    print('OK: total_read_time int -> bigint')
    
    # 2. 验证
    result = conn.execute(text(
        "SELECT COLUMN_NAME, DATA_TYPE, COLUMN_TYPE FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA='gs' AND TABLE_NAME='reading_progress' AND COLUMN_NAME='total_read_time'"
    ))
    for row in result:
        print(f'Column: {row[0]}, Type: {row[1]}, Full: {row[2]}')
