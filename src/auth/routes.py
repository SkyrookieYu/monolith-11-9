"""
Auth 模組的路由 —— 使用 Flask Blueprint，url_prefix="/api/auth"。
透過注入的服務介面取得 orders 與 notifications 資料，不直接 import 其他模組。
"""

from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required, login_user, logout_user

from src.auth.services import (
    get_user_by_id,
    login_user as service_login_user,
    register_user,
    reset_password,
    update_user_profile,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

# 透過注入的方式取得其他模組的服務，避免直接 import
_order_service = None
_notif_service = None


def init_services(order_svc, notif_svc):
    """初始化注入的服務參考，供 GET /profile 聚合路由使用。"""
    global _order_service, _notif_service
    _order_service = order_svc
    _notif_service = notif_svc


# ========================================================================
#  Auth 路由
# ========================================================================


@auth_bp.route("/register", methods=["POST"])
def register():
    data = request.get_json()
    user, error = register_user(
        username=data.get("username"),
        email=data.get("email"),
        password=data.get("password"),
        phone=data.get("phone"),
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"message": "註冊成功", "user_id": user.id}), 201


@auth_bp.route("/login", methods=["POST"])
def login():
    data = request.get_json()
    user, error = service_login_user(data.get("username"), data.get("password"))
    if error:
        return jsonify({"error": error}), 401
    login_user(user)
    return jsonify({"message": "登入成功", "user_id": user.id})


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return jsonify({"message": "已登出"})


@auth_bp.route("/reset-password", methods=["POST"])
def reset_pw():
    data = request.get_json()
    success, message = reset_password(data.get("email"))
    status = 200 if success else 404
    return jsonify({"message": message}), status


@auth_bp.route("/profile", methods=["GET"])
@login_required
def get_profile():
    """聚合路由 —— 組合 auth、order、notification 資料回傳使用者儀表板。"""
    user_info = get_user_by_id(current_user.id)

    # 從注入的 order 服務取得訂單資料
    recent_orders = []
    monthly_spending = 0
    if _order_service:
        recent_orders = _order_service.get_recent_orders(current_user.id, limit=5)
        monthly_spending = _order_service.get_recent_order_total(current_user.id)

    # 從注入的 notification 服務取得通知資料
    unread_notifications = []
    unread_count = 0
    if _notif_service:
        notifs = _notif_service.get_user_notifications(current_user.id, unread_only=True)
        unread_notifications = [
            {
                "id": n.id,
                "type": n.type,
                "title": n.title,
                "created_at": n.created_at.isoformat(),
            }
            for n in notifs
        ]
        unread_count = _notif_service.get_unread_count(current_user.id)

    return jsonify({
        "user": {
            "id": user_info["id"],
            "username": user_info["username"],
            "email": user_info["email"],
            "is_admin": user_info["is_admin"],
            "monthly_spending": monthly_spending,
        },
        "recent_orders": recent_orders,
        "unread_notifications": unread_notifications,
        "unread_count": unread_count,
    })


@auth_bp.route("/profile", methods=["PUT"])
@login_required
def update_profile():
    data = request.get_json()
    user, error = update_user_profile(current_user.id, **data)
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"message": "個人資料已更新"})
