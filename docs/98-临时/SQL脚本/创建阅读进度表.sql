-- 阅读进度系统数据库表
-- 创建日期: 2026-08-14

-- 阅读进度主表
CREATE TABLE IF NOT EXISTS reading_progress (
    id VARCHAR(128) PRIMARY KEY COMMENT '复合主键: userId_docId',
    user_id VARCHAR(64) NOT NULL COMMENT '用户ID',
    doc_id VARCHAR(255) NOT NULL COMMENT '文档ID',
    doc_type ENUM('html', 'markdown', 'pdf', 'code', 'text', 'jupyter') NOT NULL DEFAULT 'html' COMMENT '文档类型',
    doc_path VARCHAR(512) NOT NULL COMMENT '文档路径/URL',
    doc_title VARCHAR(255) COMMENT '文档标题',
    doc_version VARCHAR(32) COMMENT '文档版本（用于内容变更检测）',
    
    -- 位置信息（JSON存储，灵活适配不同格式）
    position_json JSON NOT NULL COMMENT '位置详情: {scrollTop, percent, elementId, headingText, timestamp}',
    percent DECIMAL(5,2) NOT NULL DEFAULT 0 COMMENT '阅读百分比 0-100',
    
    -- 统计信息
    total_read_time INT DEFAULT 0 COMMENT '累计阅读时长（秒）',
    last_read_at DATETIME COMMENT '最后阅读时间',
    read_count INT DEFAULT 1 COMMENT '阅读次数',
    
    -- 设备信息
    device_type ENUM('desktop', 'mobile', 'tablet') DEFAULT 'desktop' COMMENT '设备类型',
    browser_info VARCHAR(255) COMMENT '浏览器信息',
    screen_size VARCHAR(32) COMMENT '屏幕尺寸',
    
    -- 同步信息
    local_version INT DEFAULT 1 COMMENT '本地版本号',
    server_version INT DEFAULT 1 COMMENT '服务器版本号',
    last_sync_at DATETIME COMMENT '最后同步时间',
    sync_status ENUM('synced', 'pending', 'conflict') DEFAULT 'synced' COMMENT '同步状态',
    
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '首次记录时间',
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
    
    -- 索引
    INDEX idx_user_last_read (user_id, last_read_at) COMMENT '用户最近阅读查询',
    INDEX idx_doc_type (doc_type) COMMENT '按类型查询',
    INDEX idx_percent (percent) COMMENT '按进度查询',
    INDEX idx_sync_status (sync_status) COMMENT '同步状态查询'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='阅读进度表';

-- 阅读会话表（用于分析用户阅读习惯）
CREATE TABLE IF NOT EXISTS reading_sessions (
    session_id VARCHAR(64) PRIMARY KEY COMMENT '会话ID',
    user_id VARCHAR(64) COMMENT '用户ID（可能未登录）',
    start_time DATETIME NOT NULL COMMENT '会话开始时间',
    end_time DATETIME COMMENT '会话结束时间',
    duration INT DEFAULT 0 COMMENT '会话时长（秒）',
    doc_count INT DEFAULT 0 COMMENT '阅读文档数',
    
    -- 设备信息
    device_type VARCHAR(16) COMMENT '设备类型',
    os_info VARCHAR(64) COMMENT '操作系统',
    browser_info VARCHAR(128) COMMENT '浏览器',
    screen_size VARCHAR(32) COMMENT '屏幕尺寸',
    
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    
    INDEX idx_user_time (user_id, start_time) COMMENT '用户会话查询'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='阅读会话表';

-- 阅读历史明细表（用于详细分析）
CREATE TABLE IF NOT EXISTS reading_history (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id VARCHAR(64) NOT NULL COMMENT '用户ID',
    doc_id VARCHAR(255) NOT NULL COMMENT '文档ID',
    session_id VARCHAR(64) COMMENT '会话ID',
    event_type ENUM('start', 'scroll', 'pause', 'resume', 'end') NOT NULL COMMENT '事件类型',
    position_json JSON COMMENT '位置详情',
    percent DECIMAL(5,2) COMMENT '阅读百分比',
    read_time INT DEFAULT 0 COMMENT '本次阅读时长（秒）',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '事件时间',
    
    INDEX idx_user_doc (user_id, doc_id) COMMENT '用户文档查询',
    INDEX idx_time (created_at) COMMENT '时间查询',
    INDEX idx_session (session_id) COMMENT '会话查询'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='阅读历史明细';

-- 添加表注释
ALTER TABLE reading_progress COMMENT = '存储用户的阅读进度，支持多文件类型';
ALTER TABLE reading_sessions COMMENT = '记录用户的阅读会话信息';
ALTER TABLE reading_history COMMENT = '记录详细的阅读事件历史';

-- 查看表结构
-- DESCRIBE reading_progress;
-- DESCRIBE reading_sessions;
-- DESCRIBE reading_history;
