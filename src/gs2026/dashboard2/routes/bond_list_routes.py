"""
模式清单路由

提供名单生成、查询、状态检查等接口
"""

from flask import Blueprint, jsonify, request
from datetime import datetime
from ..services.bond_list_registry import BondListRegistry, init_registry

bond_list_bp = Blueprint('bond_list', __name__)

# 初始化注册中心
_registry = init_registry()


@bond_list_bp.route('/bond-list/badges-meta', methods=['GET'])
def get_badges_meta():
    """
    获取所有名单的前端展示元数据（通用扩展关键）
    
    前端据此动态渲染badge，新增名单零改动
    
    响应：
    {
        "success": true,
        "badges": [
            {"color": "green", "weight": 9, "name": "绿名单", "badge_text": "绿", "badge_bg": "#43a047"},
            {"color": "blue", "weight": 2, "name": "蓝名单", "badge_text": "蓝", "badge_bg": "#1890ff"}
        ]
    }
    """
    try:
        badges = BondListRegistry.get_badges_meta()
        return jsonify({'success': True, 'badges': badges})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e), 'badges': []})


@bond_list_bp.route('/bond-list/generate', methods=['POST'])
def generate_bond_list():
    """生成指定模式清单"""
    data = request.get_json() or {}
    color = data.get('color')
    date_str = data.get('date') or datetime.now().strftime('%Y%m%d')
    
    if not color:
        return jsonify({'success': False, 'error': '缺少color参数'}), 400
    
    try:
        target_date = datetime.strptime(date_str, '%Y%m%d').date()
    except ValueError:
        return jsonify({'success': False, 'error': '日期格式错误'}), 400
    
    executor = BondListRegistry.get(color)
    if not executor:
        return jsonify({'success': False, 'error': f'未知的名单类型: {color}'}), 400
    
    # 执行生成
    result = executor.generate(target_date, mode='full')
    
    return jsonify(result)


@bond_list_bp.route('/bond-list/status', methods=['GET'])
def get_execution_status():
    """获取绿名单执行状态（前端轮询用）"""
    execution_id = request.args.get('execution_id')
    
    if not execution_id:
        return jsonify({'success': False, 'error': '缺少execution_id'}), 400
    
    # 绿名单专用状态查询
    # 【关键】必须用 Registry 单例，与 generate 时同一实例，
    # 否则 new 新实例拿不到后台线程更新的 _execution_status
    if execution_id.startswith('green_'):
        executor = BondListRegistry.get('green')
        if executor and hasattr(executor, 'get_execution_status'):
            status = executor.get_execution_status(execution_id)
            return jsonify(status)
    
    return jsonify({'status': 'unknown', 'step': '未知'})


@bond_list_bp.route('/bond-list/detail', methods=['GET'])
def get_bond_list_detail():
    """获取指定模式清单的详细数据"""
    color = request.args.get('color')
    date_str = request.args.get('date') or datetime.now().strftime('%Y%m%d')
    
    if not color:
        return jsonify({'success': False, 'error': '缺少color参数'}), 400
    
    try:
        target_date = datetime.strptime(date_str, '%Y%m%d').date()
    except ValueError:
        return jsonify({'success': False, 'error': '日期格式错误'}), 400
    
    executor = BondListRegistry.get(color)
    if not executor:
        return jsonify({'success': False, 'error': f'未知的名单类型: {color}'}), 400
    
    codes = executor.get_list(target_date)
    details = executor.get_details(target_date)
    
    # 统计各模式数量
    by_model = {}
    for code, detail in details.items():
        # 绿名单用primary_model，蓝名单用model
        model = detail.get('primary_model') or detail.get('model', 'unknown')
        by_model[model] = by_model.get(model, 0) + 1
    
    return jsonify({
        'success': True,
        'color': color,
        'name': executor.name,
        'weight': executor.weight,
        'date': date_str,
        'count': len(codes),
        'codes': codes,
        'details': details,
        'by_model': by_model
    })
