"""
绿名单执行器

执行流程：
1. 异步执行 bond_ods.py（初始化ODS表）
2. 异步执行 runner.py（生成绿名单）
3. 前端轮询获取执行状态
"""

from .bond_list_executor import BondListExecutor
from datetime import date
from typing import Dict, List
import subprocess
import os
import threading
import logging

logger = logging.getLogger(__name__)


class GreenBondExecutor(BondListExecutor):
    """绿名单执行器"""
    
    color = "green"
    weight = 9
    name = "绿名单"
    table_name = "green_bond_list"
    _full_mode_behavior = "mixed"  # 内部混合：1/2/4/5/6=rebuild, 3=append
    
    # 前端展示元数据
    badge_text = "绿"
    badge_bg = "#43a047"
    
    # 脚本路径
    WORK_DIR = "F:/pyworkspace2026/gs2026/src/gs2026/tools/green_bond"
    
    def __init__(self):
        super().__init__()
        self._execution_status = {}  # 执行状态缓存
    
    def generate(self, target_date: date, mode: str = "full") -> Dict:
        """
        启动绿名单生成（异步）
        
        实际执行在后台线程，前端通过get_execution_status查询进度
        """
        execution_id = f"green_{target_date.strftime('%Y%m%d')}"
        
        # 初始化状态
        self._execution_status[execution_id] = {
            'status': 'running',
            'step': '准备执行',
            'progress': 0,
            'result': None
        }
        
        # 启动后台线程
        thread = threading.Thread(
            target=self._execute_in_background,
            args=(target_date, execution_id)
        )
        thread.daemon = True
        thread.start()
        
        return {
            'success': True,
            'execution_id': execution_id,
            'message': '绿名单生成已启动，请轮询查询状态'
        }
    
    def _execute_in_background(self, target_date: date, execution_id: str):
        """后台执行绿名单生成"""
        try:
            # Step 1: 执行 bond_ods.py（全量构建ODS表，约1-2分钟）
            self._update_status(execution_id, 'running', '步骤1/3：构建ODS行情表（约1-2分钟）', 10)
            ods_success = self._run_ods_script(target_date)
            
            if not ods_success:
                self._update_status(execution_id, 'failed', 'bond_ods.py执行失败（详见后端日志）', 0)
                return
            
            # Step 2: 执行 runner.py（生成绿名单各模式，约数十秒）
            self._update_status(execution_id, 'running', '步骤2/3：运行绿名单模式筛选（约数十秒）', 50)
            runner_success = self._run_runner_script(target_date)
            
            if not runner_success:
                self._update_status(execution_id, 'failed', 'runner.py执行失败（详见后端日志）', 0)
                return
            
            # Step 3: 获取结果
            self._update_status(execution_id, 'running', '步骤3/3：读取结果', 90)
            result = self._load_result(target_date)
            
            self._update_status(execution_id, 'completed', '完成', 100, result)
            
        except Exception as e:
            logger.error(f'[绿名单] 后台执行失败: {e}')
            self._update_status(execution_id, 'failed', str(e), 0)
    
    def _run_ods_script(self, target_date: date) -> bool:
        """执行bond_ods.py（全量构建ODS表，通常耗时1-2分钟）"""
        try:
            result = subprocess.run(
                ['python', '-m', 'gs2026.tools.green_bond.bond_ods', '--mode', 'full'],
                cwd='F:/pyworkspace2026/gs2026',
                env={**os.environ, 'TARGET_DATE': target_date.strftime('%Y%m%d')},
                capture_output=True,
                text=True,
                timeout=600
            )
            
            logger.info(f'[绿名单] bond_ods.py 返回码: {result.returncode}')
            # 注意：loguru默认输出到stderr，正常日志也会进stderr
            # 只有returncode!=0才是真正失败，此时才记录stderr为错误
            if result.returncode != 0:
                logger.error(f'[绿名单] bond_ods.py 执行失败(returncode={result.returncode}): {result.stderr[-800:] if result.stderr else "无错误输出"}')
            else:
                logger.info(f'[绿名单] bond_ods.py 执行成功')
            
            return result.returncode == 0
            
        except subprocess.TimeoutExpired:
            logger.error(f'[绿名单] bond_ods.py 执行超时(>600s)')
            return False
        except Exception as e:
            logger.error(f'[绿名单] bond_ods.py 执行异常: {e}')
            return False
    
    def _run_runner_script(self, target_date: date) -> bool:
        """执行runner.py（生成绿名单各模式，通常耗时数十秒）"""
        try:
            result = subprocess.run(
                ['python', '-m', 'gs2026.tools.green_bond.runner', '--mode', 'full'],
                cwd='F:/pyworkspace2026/gs2026',
                env={**os.environ, 'TARGET_DATE': target_date.strftime('%Y%m%d')},
                capture_output=True,
                text=True,
                timeout=600
            )
            
            logger.info(f'[绿名单] runner.py 返回码: {result.returncode}')
            # 同上：只有returncode!=0才是真正失败
            if result.returncode != 0:
                logger.error(f'[绿名单] runner.py 执行失败(returncode={result.returncode}): {result.stderr[-800:] if result.stderr else "无错误输出"}')
            else:
                logger.info(f'[绿名单] runner.py 执行成功')
            
            return result.returncode == 0
            
        except subprocess.TimeoutExpired:
            logger.error(f'[绿名单] runner.py 执行超时(>600s)')
            return False
        except Exception as e:
            logger.error(f'[绿名单] runner.py 执行异常: {e}')
            return False
    
    def _load_result(self, target_date: date) -> Dict:
        """加载执行结果"""
        codes = self.get_list(target_date)
        details = self.get_details(target_date)
        
        # 统计各模式数量
        by_model = {}
        for code, detail in details.items():
            model = detail.get('model', 'unknown')
            by_model[model] = by_model.get(model, 0) + 1
        
        return {
            'count': len(codes),
            'codes': codes,
            'by_model': by_model
        }
    
    def _update_status(self, execution_id: str, status: str, step: str, progress: int, result: Dict = None):
        """更新执行状态"""
        self._execution_status[execution_id] = {
            'status': status,
            'step': step,
            'progress': progress,
            'result': result
        }
    
    def get_execution_status(self, execution_id: str) -> Dict:
        """获取执行状态（前端轮询用）"""
        return self._execution_status.get(execution_id, {
            'status': 'unknown',
            'step': '未知',
            'progress': 0
        })
    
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
        # 只查询实际存在的字段
        sql = text(f"""
            SELECT code, model
            FROM {self.table_name}
            WHERE buy_date = :date
        """)
        
        with engine.connect() as conn:
            rows = conn.execute(sql, {'date': target_date}).fetchall()
        
        details = {}
        for row in rows:
            code = row[0]
            model = row[1]
            if code not in details:
                details[code] = {
                    'models': [],
                    'primary_model': model,
                    'reason': f"模式{model}"
                }
            details[code]['models'].append(model)
        
        return details
