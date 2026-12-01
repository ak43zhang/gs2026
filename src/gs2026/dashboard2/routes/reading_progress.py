"""
阅读进度API路由
支持阅读位置的保存、查询、同步
"""
from flask import Blueprint, request, jsonify, g
from datetime import datetime
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
import json
import logging

from gs2026.dashboard2.config import Config

logger = logging.getLogger(__name__)
reading_bp = Blueprint('reading', __name__, url_prefix='/api/reading-progress')

# 数据库连接
def get_db():
    """获取数据库连接"""
    if 'reading_db' not in g:
        g.reading_db = create_engine(
            Config.MYSQL_URI,
            pool_recycle=3600,
            pool_pre_ping=True
        )
    return g.reading_db

@reading_bp.route('/', methods=['POST'])
def save_progress():
    """保存阅读进度"""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'success': False, 'message': 'No data provided'}), 400

        user_id = data.get('userId', 'anonymous')
        doc_id = data.get('docId')
        
        if not doc_id:
            return jsonify({'success': False, 'message': 'docId is required'}), 400

        progress_id = f"{user_id}_{doc_id}"
        position = data.get('position', {})
        stats = data.get('stats', {})
        meta = data.get('meta', {})

        engine = get_db()
        with engine.connect() as conn:
            # 使用INSERT ... ON DUPLICATE KEY UPDATE
            sql = text("""
                INSERT INTO reading_progress (
                    id, user_id, doc_id, doc_type, doc_path, doc_title, doc_version,
                    position_json, percent, total_read_time, last_read_at, read_count,
                    device_type, browser_info, screen_size,
                    local_version, server_version, last_sync_at, sync_status
                ) VALUES (
                    :id, :user_id, :doc_id, :doc_type, :doc_path, :doc_title, :doc_version,
                    :position_json, :percent, :total_read_time, FROM_UNIXTIME(:last_read_at), :read_count,
                    :device_type, :browser_info, :screen_size,
                    :local_version, :server_version, NOW(), 'synced'
                ) ON DUPLICATE KEY UPDATE
                    position_json = VALUES(position_json),
                    percent = VALUES(percent),
                    total_read_time = total_read_time + VALUES(total_read_time),
                    last_read_at = VALUES(last_read_at),
                    read_count = read_count + 1,
                    server_version = server_version + 1,
                    last_sync_at = NOW(),
                    sync_status = 'synced',
                    updated_at = NOW()
            """)

            conn.execute(sql, {
                'id': progress_id,
                'user_id': user_id,
                'doc_id': doc_id,
                'doc_type': data.get('docType', 'html'),
                'doc_path': data.get('docPath', ''),
                'doc_title': data.get('docTitle', ''),
                'doc_version': data.get('docVersion'),
                'position_json': json.dumps(position),
                'percent': position.get('percent', 0),
                'total_read_time': int(stats.get('totalReadTime', 0)) // 1000,  # 前端传毫秒，存秒
                'last_read_at': stats.get('lastReadAt', int(datetime.now().timestamp())),
                'read_count': 1,
                'device_type': meta.get('deviceType', 'desktop'),
                'browser_info': meta.get('browserInfo', '')[:255],
                'screen_size': meta.get('screenSize', ''),
                'local_version': stats.get('localVersion', 1),
                'server_version': 1
            })
            conn.commit()

        return jsonify({'success': True, 'message': 'Progress saved'})

    except Exception as e:
        logger.error(f"Save progress error: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@reading_bp.route('/batch', methods=['POST'])
def save_progress_batch():
    """批量保存阅读进度"""
    try:
        data = request.get_json()
        if not data or 'progress' not in data:
            return jsonify({'success': False, 'message': 'No progress data provided'}), 400

        progress_list = data['progress']
        engine = get_db()

        with engine.connect() as conn:
            for item in progress_list:
                user_id = item.get('userId', 'anonymous')
                doc_id = item.get('docId')
                
                if not doc_id:
                    continue

                progress_id = f"{user_id}_{doc_id}"
                position = item.get('position', {})
                stats = item.get('stats', {})
                meta = item.get('meta', {})

                sql = text("""
                    INSERT INTO reading_progress (
                        id, user_id, doc_id, doc_type, doc_path, doc_title, doc_version,
                        position_json, percent, total_read_time, last_read_at, read_count,
                        device_type, browser_info, screen_size,
                        local_version, server_version, last_sync_at, sync_status
                    ) VALUES (
                        :id, :user_id, :doc_id, :doc_type, :doc_path, :doc_title, :doc_version,
                        :position_json, :percent, :total_read_time, FROM_UNIXTIME(:last_read_at), :read_count,
                        :device_type, :browser_info, :screen_size,
                        :local_version, :server_version, NOW(), 'synced'
                    ) ON DUPLICATE KEY UPDATE
                        position_json = VALUES(position_json),
                        percent = VALUES(percent),
                        total_read_time = total_read_time + VALUES(total_read_time),
                        last_read_at = VALUES(last_read_at),
                        read_count = read_count + 1,
                        server_version = server_version + 1,
                        last_sync_at = NOW(),
                        sync_status = 'synced',
                        updated_at = NOW()
                """)

                conn.execute(sql, {
                    'id': progress_id,
                    'user_id': user_id,
                    'doc_id': doc_id,
                    'doc_type': item.get('docType', 'html'),
                    'doc_path': item.get('docPath', ''),
                    'doc_title': item.get('docTitle', ''),
                    'doc_version': item.get('docVersion'),
                    'position_json': json.dumps(position),
                    'percent': position.get('percent', 0),
                    'total_read_time': int(stats.get('totalReadTime', 0)) // 1000,  # 前端传毫秒，存秒
                    'last_read_at': stats.get('lastReadAt', int(datetime.now().timestamp())),
                    'read_count': 1,
                    'device_type': meta.get('deviceType', 'desktop'),
                    'browser_info': meta.get('browserInfo', '')[:255],
                    'screen_size': meta.get('screenSize', ''),
                    'local_version': stats.get('localVersion', 1),
                    'server_version': 1
                })

            conn.commit()

        return jsonify({
            'success': True,
            'message': f'{len(progress_list)} items saved',
            'saved': len(progress_list)
        })

    except Exception as e:
        logger.error(f"Batch save error: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@reading_bp.route('/<doc_id>', methods=['GET'])
def get_progress(doc_id):
    """获取阅读进度"""
    try:
        user_id = request.args.get('userId', 'anonymous')
        progress_id = f"{user_id}_{doc_id}"

        engine = get_db()
        with engine.connect() as conn:
            result = conn.execute(text("""
                SELECT doc_id, doc_title, doc_type, position_json, percent,
                       total_read_time, last_read_at, read_count
                FROM reading_progress
                WHERE id = :id
            """), {'id': progress_id}).fetchone()

            if not result:
                return jsonify({'success': True, 'data': None})

            return jsonify({
                'success': True,
                'data': {
                    'docId': result[0],
                    'docTitle': result[1],
                    'docType': result[2],
                    'position': json.loads(result[3]),
                    'percent': result[4],
                    'stats': {
                        'totalReadTime': result[5],
                        'lastReadAt': result[6].timestamp() if result[6] else None,
                        'readCount': result[7]
                    }
                }
            })

    except Exception as e:
        logger.error(f"Get progress error: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@reading_bp.route('/', methods=['GET'])
def list_recent():
    """获取最近阅读列表"""
    try:
        user_id = request.args.get('userId', 'anonymous')
        limit = min(int(request.args.get('limit', 10)), 50)
        doc_type = request.args.get('docType')

        engine = get_db()
        with engine.connect() as conn:
            if doc_type:
                result = conn.execute(text("""
                    SELECT doc_id, doc_title, doc_type, percent, last_read_at
                    FROM reading_progress
                    WHERE user_id = :user_id AND doc_type = :doc_type
                    ORDER BY last_read_at DESC
                    LIMIT :limit
                """), {'user_id': user_id, 'doc_type': doc_type, 'limit': limit})
            else:
                result = conn.execute(text("""
                    SELECT doc_id, doc_title, doc_type, percent, last_read_at
                    FROM reading_progress
                    WHERE user_id = :user_id
                    ORDER BY last_read_at DESC
                    LIMIT :limit
                """), {'user_id': user_id, 'limit': limit})

            items = []
            for row in result:
                items.append({
                    'docId': row[0],
                    'docTitle': row[1],
                    'docType': row[2],
                    'percent': row[3],
                    'lastReadAt': row[4].timestamp() if row[4] else None
                })

            return jsonify({'success': True, 'data': items})

    except Exception as e:
        logger.error(f"List recent error: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@reading_bp.route('/<doc_id>', methods=['DELETE'])
def delete_progress(doc_id):
    """删除阅读进度"""
    try:
        user_id = request.args.get('userId', 'anonymous')
        progress_id = f"{user_id}_{doc_id}"

        engine = get_db()
        with engine.connect() as conn:
            conn.execute(text("""
                DELETE FROM reading_progress WHERE id = :id
            """), {'id': progress_id})
            conn.commit()

        return jsonify({'success': True, 'message': 'Progress deleted'})

    except Exception as e:
        logger.error(f"Delete progress error: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@reading_bp.route('/stats/summary', methods=['GET'])
def get_stats():
    """获取阅读统计"""
    try:
        user_id = request.args.get('userId', 'anonymous')
        days = int(request.args.get('days', 30))

        engine = get_db()
        with engine.connect() as conn:
            # 总统计
            total_result = conn.execute(text("""
                SELECT SUM(total_read_time) as total_time,
                       COUNT(*) as doc_count,
                       AVG(percent) as avg_percent
                FROM reading_progress
                WHERE user_id = :user_id
                AND last_read_at >= DATE_SUB(NOW(), INTERVAL :days DAY)
            """), {'user_id': user_id, 'days': days}).fetchone()

            # 按类型统计
            type_result = conn.execute(text("""
                SELECT doc_type, COUNT(*) as count,
                       SUM(total_read_time) as time
                FROM reading_progress
                WHERE user_id = :user_id
                AND last_read_at >= DATE_SUB(NOW(), INTERVAL :days DAY)
                GROUP BY doc_type
            """), {'user_id': user_id, 'days': days})

            by_type = {}
            for row in type_result:
                by_type[row[0]] = {'count': row[1], 'time': row[2]}

            return jsonify({
                'success': True,
                'data': {
                    'totalTime': total_result[0] or 0,
                    'docCount': total_result[1] or 0,
                    'avgPercent': float(total_result[2]) if total_result[2] else 0,
                    'byType': by_type
                }
            })

    except Exception as e:
        logger.error(f"Get stats error: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500
