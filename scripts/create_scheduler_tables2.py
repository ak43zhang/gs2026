"""创建调度中心系统表 - 用SQLAlchemy引擎"""
from sqlalchemy import create_engine, text
import time

engine = create_engine('mysql+pymysql://root:123456@192.168.0.101:3306/gs', pool_recycle=3600)

for attempt in range(3):
    try:
        with engine.connect() as conn:
            # 1. 任务注册表
            conn.execute(text("""
            CREATE TABLE IF NOT EXISTS sys_scheduler_task (
                id                      VARCHAR(64)       NOT NULL PRIMARY KEY,
                name                    VARCHAR(128)      NOT NULL,
                category                ENUM('collection','analysis','other') NOT NULL DEFAULT 'other',
                script_path             VARCHAR(512)      NOT NULL,
                module_name             VARCHAR(256)      NOT NULL,
                cron_expr               VARCHAR(32)       NOT NULL DEFAULT '0 9 * * 1-5',
                description             VARCHAR(512),
                enabled                 TINYINT(1)        NOT NULL DEFAULT 0,
                auto_restart            TINYINT(1)        NOT NULL DEFAULT 1,
                timeout_sec             INT               NOT NULL DEFAULT 3600,
                heartbeat_timeout_sec   INT               NOT NULL DEFAULT 90,
                max_retry               INT               NOT NULL DEFAULT 3,
                retry_delay_sec         INT               NOT NULL DEFAULT 10,
                depends_on              VARCHAR(256),
                sort_order              INT               NOT NULL DEFAULT 0,
                created_at              DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at              DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                last_started_at         DATETIME,
                last_stopped_at         DATETIME,
                last_heartbeat_at       DATETIME,
                INDEX idx_enabled   (enabled),
                INDEX idx_category  (category),
                INDEX idx_updated   (updated_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='定时任务注册表';
            """))
            print("OK: sys_scheduler_task")

            # 2. 运行事件日志
            conn.execute(text("""
            CREATE TABLE IF NOT EXISTS sys_task_run_event (
                id              BIGINT AUTO_INCREMENT PRIMARY KEY,
                task_id         VARCHAR(64)  NOT NULL,
                event           ENUM('started','exited','restarted','stopped','crashed') NOT NULL,
                pid             INT,
                exit_code       INT,
                created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_task_id    (task_id),
                INDEX idx_created_at (created_at),
                INDEX idx_event      (event)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='任务运行事件日志';
            """))
            print("OK: sys_task_run_event")

            # 3. 崩溃详情
            conn.execute(text("""
            CREATE TABLE IF NOT EXISTS sys_task_crash_log (
                id                  BIGINT AUTO_INCREMENT PRIMARY KEY,
                task_id             VARCHAR(64)  NOT NULL,
                crash_type          VARCHAR(64)  NOT NULL,
                exit_code           INT,
                elapsed_seconds     FLOAT,
                last_log_lines      JSON,
                auto_restarted      TINYINT(1),
                created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_task_id    (task_id),
                INDEX idx_created_at (created_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='任务崩溃详情记录';
            """))
            print("OK: sys_task_crash_log")

            conn.commit()

            # 检查现有数据
            result = conn.execute(text("SELECT COUNT(*) FROM sys_scheduler_task"))
            count = result.scalar()
            print(f"\nsys_scheduler_task 现有记录: {count}")

            if count == 0:
                tasks = [
                    ('monitor_stock', '股票实时采集', 'collection', 'src/gs2026/monitor/monitor_stock.py', 'gs2026.monitor.monitor_stock', '0 9 * * 1-5', '交易日9:00启动', 1, 1, 3600, 90, 3, 10, '', 1),
                    ('monitor_bond', '债券实时采集', 'collection', 'src/gs2026/monitor/monitor_bond.py', 'gs2026.monitor.monitor_bond', '0 9 * * 1-5', '交易日9:00启动', 1, 1, 3600, 90, 3, 10, '', 2),
                    ('monitor_industry', '行业数据采集', 'collection', 'src/gs2026/monitor/monitor_industry.py', 'gs2026.monitor.monitor_industry', '0 9 * * 1-5', '交易日9:00启动', 0, 1, 600, 180, 2, 30, '', 3),
                    ('monitor_dp_signal', '打板信号采集', 'collection', 'src/gs2026/monitor/monitor_dp_signal.py', 'gs2026.monitor.monitor_dp_signal', '0 9 * * 1-5', '交易日9:00启动', 0, 1, 600, 180, 2, 30, '', 4),
                    ('monitor_gp_zq_rising_signal', '股债拉升信号采集', 'collection', 'src/gs2026/monitor/monitor_gp_zq_rising_signal.py', 'gs2026.monitor.monitor_gp_zq_rising_signal', '0 9 * * 1-5', '交易日9:00启动', 0, 1, 600, 180, 2, 30, '', 5),
                    ('anomaly_analyzer', '异常AI分析', 'analysis', 'src/gs2026/analysis/worker/realtime/anomaly_analyzer.py', 'gs2026.analysis.worker.realtime.anomaly_analyzer', '0 9 * * 1-5', '交易日9:00启动', 0, 1, 1800, 90, 3, 10, '', 6),
                    ('anomaly_correlator', '异常关联分析', 'analysis', 'src/gs2026/analysis/worker/realtime/anomaly_correlator.py', 'gs2026.analysis.worker.realtime.anomaly_correlator', '0 9 * * 1-5', '交易日9:00启动(依赖analyzer)', 0, 1, 1800, 90, 3, 10, 'anomaly_analyzer', 7),
                ]
                for t in tasks:
                    conn.execute(text("""
                        INSERT INTO sys_scheduler_task 
                        (id, name, category, script_path, module_name, cron_expr, description, enabled, auto_restart, timeout_sec, heartbeat_timeout_sec, max_retry, retry_delay_sec, depends_on, sort_order)
                        VALUES (:id, :name, :category, :script, :module, :cron, :desc, :enabled, :auto_restart, :timeout, :hb_timeout, :max_retry, :retry_delay, :depends, :sort)
                    """), {
                        'id': t[0], 'name': t[1], 'category': t[2], 'script': t[3], 'module': t[4],
                        'cron': t[5], 'desc': t[6], 'enabled': t[7], 'auto_restart': t[8],
                        'timeout': t[9], 'hb_timeout': t[10], 'max_retry': t[11],
                        'retry_delay': t[12], 'depends': t[13], 'sort': t[14]
                    })
                conn.commit()
                print(f"已插入 {len(tasks)} 条任务记录")
            
            # 验证
            result = conn.execute(text("SELECT id, name, enabled, cron_expr FROM sys_scheduler_task ORDER BY sort_order"))
            rows = result.fetchall()
            print(f"\n当前任务列表 ({len(rows)} 个):")
            for r in rows:
                status = "ON" if r[2] else "off"
                print(f"  {r[0]:40s} [{status}]  {r[3]}")
            
            print("\nAll done.")
            break
    except Exception as e:
        print(f"Attempt {attempt+1} failed: {e}")
        time.sleep(3)
else:
    print("All attempts failed.")
