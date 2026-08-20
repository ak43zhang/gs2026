"""
蓝名单执行器（竞价选债）

借鉴绿名单模式3的append存储方式：
- 多次生成时先删除当天数据，再插入新数据
- 使用upsert幂等写入
"""

from .bond_list_executor import BondListExecutor
from datetime import date, timedelta
from typing import Dict, List, Set
import pandas as pd
import logging

logger = logging.getLogger(__name__)


class BlueBondExecutor(BondListExecutor):
    """蓝名单执行器（竞价选债）"""
    
    color = "blue"
    weight = 2
    name = "蓝名单"
    table_name = "blue_bond_list"
    _full_mode_behavior = "append"
    
    # 前端展示元数据
    badge_text = "蓝"
    badge_bg = "#1890ff"
    
    # 竞价模式配置
    AUCTION_MODES = {
        'auction1': {
            'name': '股票强势',
            'desc': '正股竞价涨幅大于阈值',
            'params': {'stock_threshold': 5.0}
        },
        'auction2': {
            'name': '股债双强',
            'desc': '股票涨幅前N且债券涨幅前N',
            'params': {'top_n': 10}
        },
        'auction3': {
            'name': '新债次日',
            'desc': '新上市债券的第二天',
            'params': {}
        }
    }
    
    def generate(self, target_date: date, mode: str = "full") -> Dict:
        """生成蓝名单"""
        from datetime import datetime
        
        today = date.today()
        
        # 只有当天才检查时间（09:26后）
        if target_date == today:
            now = datetime.now()
            if now.hour < 9 or (now.hour == 9 and now.minute < 26):
                return {
                    'success': False,
                    'error': '竞价数据尚未就绪，请9:26后重试'
                }
        
        # 检查数据就绪（对历史日期，检查表是否存在）
        if not self._check_data_ready(target_date):
            if target_date < today:
                return {
                    'success': False,
                    'error': f'{target_date} 的竞价数据不存在，无法生成历史蓝名单'
                }
            return {
                'success': False,
                'error': '竞价数据未就绪，请稍后再试'
            }
        
        # 构建竞价宽表
        wide_df = self._build_wide_table(target_date)
        if wide_df.empty:
            return {
                'success': False,
                'error': '竞价宽表为空'
            }
        
        # 获取新债列表（用于模式3）
        new_bonds = self._get_new_bonds(target_date)
        wide_df['is_new_bond'] = wide_df['code'].isin(new_bonds)
        
        # 运行各竞价模式
        results = []
        by_model = {}
        
        for model_id, model_cfg in self.AUCTION_MODES.items():
            filtered = self._filter_by_mode(wide_df, model_id, model_cfg['params'], target_date)
            
            for _, row in filtered.iterrows():
                results.append({
                    'code': row['code'],
                    'buy_date': target_date,
                    'model': model_id,
                    'mode_name': model_cfg['name'],
                    'select_reason': self._build_reason(row, model_id),
                    'bond_change': float(row.get('bond_change', 0)),
                    'stock_change': float(row.get('stock_change', 0)),
                    'bond_rank': int(row.get('bond_rank', 0)),
                    'stock_rank': int(row.get('stock_rank', 0))
                })
            
            by_model[model_id] = len(filtered)
            logger.info(f'[蓝名单] 模式 {model_id}: {len(filtered)} 条')
        
        # 保存：先删当天，再插入
        if results:
            self.delete_by_date(target_date)
            df = pd.DataFrame(results)
            self._upsert(df)
        
        codes = list(set([r['code'] for r in results]))
        
        return {
            'success': True,
            'count': len(codes),
            'codes': codes,
            'by_model': by_model
        }
    
    def _get_new_bonds(self, target_date: date) -> Set[str]:
        """
        获取新债列表（上市时间=昨天的债券）
        
        从data_bond表查询上市时间（字段名：上市时间）
        """
        from gs2026.utils.config_util import get_engine
        from sqlalchemy import text
        
        yesterday = target_date - timedelta(days=1)
        
        engine = get_engine()
        
        # 查询data_bond表获取上市时间（字段名：上市时间，债券代码）
        sql = text("""
            SELECT DISTINCT 债券代码 
            FROM data_bond 
            WHERE 上市时间 = :yesterday
        """)
        
        try:
            with engine.connect() as conn:
                rows = conn.execute(sql, {'yesterday': yesterday}).fetchall()
            
            return set([r[0] for r in rows])
        except Exception as e:
            logger.warning(f'[蓝名单] 查询新债失败: {e}')
            return set()
    
    def _get_auction_time(self, target_date: date) -> str:
        """
        查询竞价数据写入的具体时间
        
        返回格式：HH:MM:SS 或 None（未找到）
        """
        from gs2026.utils.config_util import get_engine
        from sqlalchemy import text
        
        engine = get_engine()
        date_str = target_date.strftime('%Y%m%d')
        
        # 查询股票竞价表，获取09:25左右的时间
        # 按时间排序，取最早的一条（应该接近09:25）
        sql = text(f"""
            SELECT DISTINCT time 
            FROM monitor_gp_sssj_{date_str}
            WHERE time >= '09:25:00' AND time < '09:30:00'
            ORDER BY time ASC
            LIMIT 1
        """)
        
        try:
            with engine.connect() as conn:
                row = conn.execute(sql).fetchone()
                if row:
                    return row[0]
        except Exception as e:
            logger.warning(f'[蓝名单] 查询竞价时间失败: {e}')
        
        return None
    
    def _check_data_ready(self, target_date: date) -> bool:
        """检查竞价数据是否就绪"""
        auction_time = self._get_auction_time(target_date)
        return auction_time is not None
    
    def _build_wide_table(self, target_date: date) -> pd.DataFrame:
        """
        构建竞价宽表
        
        流程：
        1. 查竞价时间
        2. 查债券竞价数据（monitor_zq_sssj）
        3. 查股票竞价数据（monitor_gp_sssj）
        4. 通过data_bond映射（债券代码→正股代码）关联股债
        """
        from gs2026.utils.config_util import get_engine
        from sqlalchemy import text
        
        engine = get_engine()
        date_str = target_date.strftime('%Y%m%d')
        
        # 先获取竞价时间
        auction_time = self._get_auction_time(target_date)
        if not auction_time:
            logger.warning(f'[蓝名单] 未找到竞价时间')
            return pd.DataFrame()
        
        logger.info(f'[蓝名单] 使用竞价时间: {auction_time}')
        
        # 读取股票竞价数据（实际字段：stock_code, short_name, change_pct, amount）
        sql_stock = text(f"""
            SELECT 
                stock_code,
                short_name as stock_name,
                change_pct as stock_change,
                amount as stock_amount
            FROM monitor_gp_sssj_{date_str}
            WHERE time = :auction_time
        """)
        
        # 读取债券竞价数据（实际字段：bond_code, bond_name, change_pct, amount）
        sql_bond = text(f"""
            SELECT 
                bond_code as code,
                bond_name as name,
                change_pct as bond_change,
                amount as bond_amount
            FROM monitor_zq_sssj_{date_str}
            WHERE time = :auction_time
        """)
        
        # 读取股债映射（data_bond：债券代码→正股代码）
        sql_map = text("""
            SELECT 
                债券代码 as code,
                正股代码 as stock_code
            FROM data_bond
        """)
        
        with engine.connect() as conn:
            df_stock = pd.read_sql(sql_stock, conn, params={'auction_time': auction_time})
            df_bond = pd.read_sql(sql_bond, conn, params={'auction_time': auction_time})
            df_map = pd.read_sql(sql_map, conn)
        
        if df_bond.empty:
            logger.warning(f'[蓝名单] 债券竞价数据为空')
            return pd.DataFrame()
        
        # 债券代码标准化（去除可能的市场前缀差异）
        df_bond['code'] = df_bond['code'].astype(str).str.strip()
        df_map['code'] = df_map['code'].astype(str).str.strip()
        df_map['stock_code'] = df_map['stock_code'].astype(str).str.strip()
        df_stock['stock_code'] = df_stock['stock_code'].astype(str).str.strip()
        
        # 债券关联正股代码
        df_bond = df_bond.merge(df_map, on='code', how='left')
        
        # 关联股票竞价数据
        df = df_bond.merge(
            df_stock[['stock_code', 'stock_change', 'stock_amount']],
            on='stock_code',
            how='left'
        )
        
        # 填充缺失的股票涨幅为0
        df['stock_change'] = df['stock_change'].fillna(0)
        df['stock_amount'] = df['stock_amount'].fillna(0)
        
        # 计算排名
        df['bond_rank'] = df['bond_change'].rank(ascending=False, method='min').astype(int)
        df['stock_rank'] = df['stock_change'].rank(ascending=False, method='min').astype(int)
        
        logger.info(f'[蓝名单] 宽表构建完成: {len(df)} 条')
        return df
    
    def _filter_by_mode(self, df: pd.DataFrame, model_id: str, params: Dict, target_date: date) -> pd.DataFrame:
        """按模式筛选"""
        if model_id == 'auction1':
            threshold = params.get('stock_threshold', 5.0)
            return df[df['stock_change'] > threshold].copy()
        
        elif model_id == 'auction2':
            top_n = params.get('top_n', 10)
            return df[
                (df['stock_rank'] <= top_n) & 
                (df['bond_rank'] <= top_n)
            ].copy()
        
        elif model_id == 'auction3':
            return df[df['is_new_bond'] == True].copy()
        
        return pd.DataFrame()
    
    def _build_reason(self, row: pd.Series, model_id: str) -> str:
        """构建入选理由"""
        if model_id == 'auction1':
            return f"正股强势{row['stock_change']:.1f}%"
        elif model_id == 'auction2':
            return f"股债双前10（股{int(row['stock_rank'])}/债{int(row['bond_rank'])})"
        elif model_id == 'auction3':
            return "新债次日"
        return ""
    
    def _upsert(self, df: pd.DataFrame):
        """幂等写入"""
        from gs2026.utils.mysql_util import get_mysql_tool
        
        mysql_tool = get_mysql_tool()
        records = df.to_dict('records')
        
        mysql_tool.batch_insert_on_duplicate(
            self.table_name,
            records,
            key_fields=['code', 'buy_date', 'model']
        )
        
        logger.info(f'[蓝名单] upsert完成: {len(records)} 条')
    
    def get_list(self, target_date: date) -> List[str]:
        """获取名单"""
        from gs2026.utils.config_util import get_engine
        from sqlalchemy import text
        
        engine = get_engine()
        sql = text(f"""
            SELECT DISTINCT code FROM {self.table_name}
            WHERE buy_date = :date
        """)
        
        with engine.connect() as conn:
            rows = conn.execute(sql, {'date': target_date}).fetchall()
        
        return [r[0] for r in rows]
    
    def get_details(self, target_date: date) -> Dict[str, Dict]:
        """获取详情"""
        from gs2026.utils.config_util import get_engine
        from sqlalchemy import text
        
        engine = get_engine()
        sql = text(f"""
            SELECT code, model, mode_name, select_reason,
                   bond_change, stock_change, bond_rank, stock_rank
            FROM {self.table_name}
            WHERE buy_date = :date
        """)
        
        with engine.connect() as conn:
            rows = conn.execute(sql, {'date': target_date}).fetchall()
        
        details = {}
        for row in rows:
            code = row[0]
            details[code] = {
                'model': row[1],
                'mode_name': row[2],
                'reason': row[3],
                'bond_change': float(row[4]) if row[4] else 0,
                'stock_change': float(row[5]) if row[5] else 0,
                'bond_rank': row[6],
                'stock_rank': row[7]
            }
        
        return details
