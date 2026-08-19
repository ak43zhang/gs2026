-- 蓝名单表：与green_bond_list结构相同
CREATE TABLE IF NOT EXISTS blue_bond_list (
    id INT AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(16) NOT NULL,
    buy_date DATE NOT NULL,
    model VARCHAR(8) NOT NULL,
    
    -- 扩展字段（蓝名单特有）
    mode_name VARCHAR(50),
    select_reason VARCHAR(100),
    bond_change DECIMAL(5,2),
    stock_change DECIMAL(5,2),
    bond_rank INT,
    stock_rank INT,
    
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uk_code_buydate_model (code, buy_date, model),
    INDEX idx_buy_date (buy_date),
    INDEX idx_model (model)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
