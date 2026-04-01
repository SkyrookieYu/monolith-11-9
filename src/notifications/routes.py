"""
通知模組的路由 —— 從 monolith app.py 拆解而來。
使用 Flask Blueprint，掛載在 /api/notifications。
"""

from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required

from src.notifications.services import (
    get_notification_stats,
    get_unread_count,
    get_user_notification_prefs,
    get_user_notifications,
    mark_notification_read,
    send_pending_notifications,
    send_promotion_notification,
    update_notification_prefs,
)

notifications_bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")


@notifications_bp.route("/", methods=["GET"])
@login_required
def list_notifications():
    """取得目前使用者的通知列表，支援 ?unread_only=true 篩選。"""
    unread_only = request.args.get("unread_only", "false").lower() == "true"
    notifs = get_user_notifications(current_user.id, unread_only)
    return jsonify([
        {
            "id": n.id,
            "type": n.type,
            "channel": n.channel,
            "title": n.title,
            "message": n.message,
            "is_read": n.is_read,
            "created_at": n.created_at.isoformat(),
        }
        for n in notifs
    ])


@notifications_bp.route("/<int:notif_id>/read", methods=["POST"])
@login_required
def mark_read(notif_id):
    """標記通知為已讀。"""
    success = mark_notification_read(current_user.id, notif_id)
    if not success:
        return jsonify({"error": "通知不存在或無權限"}), 404
    return jsonify({"message": "已標記為已讀"})


@notifications_bp.route("/send-promotion", methods=["POST"])
@login_required
def send_promo():
    """發送促銷通知 —— 僅限管理員。"""
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    data = request.get_json()
    count = send_promotion_notification(
        title=data.get("title"),
        message=data.get("message"),
        target_audience=data.get("target_audience", "all"),
    )
    return jsonify({"message": f"已發送 {count} 則促銷通知"})


@notifications_bp.route("/send-pending", methods=["POST"])
@login_required
def send_pending():
    """批次發送未寄出的通知 —— 僅限管理員。"""
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    results = send_pending_notifications()
    return jsonify(results)


@notifications_bp.route("/stats", methods=["GET"])
@login_required
def notif_stats():
    """通知統計 —— 僅限管理員。"""
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    stats = get_notification_stats()
    return jsonify(stats)


@notifications_bp.route("/preferences", methods=["PUT"])
@login_required
def update_prefs():
    """更新目前使用者的通知偏好設定。"""
    data = request.get_json()
    update_notification_prefs(current_user.id, **data)
    return jsonify({"message": "通知偏好已更新"})


@notifications_bp.route("/preferences", methods=["GET"])
@login_required
def get_prefs():
    """取得目前使用者的通知偏好設定。"""
    prefs = get_user_notification_prefs(current_user.id)
    return jsonify(prefs)
