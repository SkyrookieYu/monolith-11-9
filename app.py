"""
Monolith Flask App —— 所有路由集中在一個檔案。
Auth、Orders、Notifications 的 API 端點全部混在一起。
"""

import json

from flask import Flask, jsonify, request
from flask_login import LoginManager, current_user, login_required, login_user, logout_user

from config import Config
from models import User, db
from services import (
    admin_overview,
    cancel_order,
    create_order,
    get_notification_stats,
    get_order_detail,
    get_user_dashboard,
    get_user_notifications,
    mark_notification_read,
    process_order,
    register_user,
    reset_password,
    login_user as service_login_user,
    send_pending_notifications,
    send_promotion_notification,
    ship_order,
    update_user_profile,
)

app = Flask(__name__)
app.config.from_object(Config)

db.init_app(app)

login_manager = LoginManager()
login_manager.init_app(app)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


@login_manager.unauthorized_handler
def unauthorized():
    return jsonify({"error": "請先登入"}), 401


# 建立資料表
with app.app_context():
    db.create_all()


# ========================================================================
#  Auth 路由
# ========================================================================


@app.route("/api/auth/register", methods=["POST"])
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


@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.get_json()
    user, error = service_login_user(data.get("username"), data.get("password"))
    if error:
        return jsonify({"error": error}), 401
    login_user(user)
    return jsonify({"message": "登入成功", "user_id": user.id})


@app.route("/api/auth/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return jsonify({"message": "已登出"})


@app.route("/api/auth/reset-password", methods=["POST"])
def reset_pw():
    data = request.get_json()
    success, message = reset_password(data.get("email"))
    status = 200 if success else 404
    return jsonify({"message": message}), status


@app.route("/api/auth/profile", methods=["GET"])
@login_required
def get_profile():
    dashboard = get_user_dashboard(current_user.id)
    return jsonify(dashboard)


@app.route("/api/auth/profile", methods=["PUT"])
@login_required
def update_profile():
    data = request.get_json()
    user, error = update_user_profile(current_user.id, **data)
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"message": "個人資料已更新"})


# ========================================================================
#  Order 路由
# ========================================================================


@app.route("/api/orders", methods=["POST"])
@login_required
def create_new_order():
    data = request.get_json()
    order, error = create_order(
        user_id=current_user.id,
        items=data.get("items", []),
        shipping_address=data.get("shipping_address", ""),
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"message": "訂單已建立", "order_id": order.id}), 201


@app.route("/api/orders/<int:order_id>", methods=["GET"])
@login_required
def get_order(order_id):
    detail, error = get_order_detail(current_user.id, order_id)
    if error:
        return jsonify({"error": error}), 404
    return jsonify(detail)


@app.route("/api/orders/<int:order_id>/cancel", methods=["POST"])
@login_required
def cancel(order_id):
    success, message = cancel_order(current_user.id, order_id)
    status = 200 if success else 400
    return jsonify({"message": message}), status


@app.route("/api/orders/<int:order_id>/process", methods=["POST"])
@login_required
def process(order_id):
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    success, message = process_order(order_id)
    status = 200 if success else 400
    return jsonify({"message": message}), status


@app.route("/api/orders/<int:order_id>/ship", methods=["POST"])
@login_required
def ship(order_id):
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    data = request.get_json() or {}
    success, message = ship_order(order_id, data.get("tracking_number"))
    status = 200 if success else 400
    return jsonify({"message": message}), status


# ========================================================================
#  Notification 路由
# ========================================================================


@app.route("/api/notifications", methods=["GET"])
@login_required
def list_notifications():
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


@app.route("/api/notifications/<int:notif_id>/read", methods=["POST"])
@login_required
def mark_read(notif_id):
    success = mark_notification_read(current_user.id, notif_id)
    if not success:
        return jsonify({"error": "通知不存在或無權限"}), 404
    return jsonify({"message": "已標記為已讀"})


@app.route("/api/notifications/send-promotion", methods=["POST"])
@login_required
def send_promo():
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    data = request.get_json()
    count = send_promotion_notification(
        title=data.get("title"),
        message=data.get("message"),
        target_audience=data.get("target_audience", "all"),
    )
    return jsonify({"message": f"已發送 {count} 則促銷通知"})


@app.route("/api/notifications/send-pending", methods=["POST"])
@login_required
def send_pending():
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    results = send_pending_notifications()
    return jsonify(results)


@app.route("/api/notifications/stats", methods=["GET"])
@login_required
def notif_stats():
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    stats = get_notification_stats()
    return jsonify(stats)


# ========================================================================
#  管理員總覽（三塊全部混在一起的極端例子）
# ========================================================================


@app.route("/api/admin/overview", methods=["GET"])
@login_required
def admin_dashboard():
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    return jsonify(admin_overview())


# ========================================================================
#  啟動
# ========================================================================

if __name__ == "__main__":
    app.run(debug=True, port=5000)
