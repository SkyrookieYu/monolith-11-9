"""
應用程式入口 —— 組裝三個獨立模組（auth、orders、notifications）。
負責初始化 DB、註冊 Blueprint、注入跨模組依賴、訂閱事件。
"""

from flask import Flask, jsonify
from flask_login import LoginManager, current_user, login_required

from config import Config
from database import db
from events import subscribe


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)

    # Flask-Login 設定
    login_manager = LoginManager()
    login_manager.init_app(app)

    from src.auth.models import User

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

    @login_manager.unauthorized_handler
    def unauthorized():
        return jsonify({"error": "請先登入"}), 401

    # ---- 匯入各模組服務 ----
    from src.auth import services as auth_svc
    from src.orders import services as order_svc
    from src.notifications import services as notif_svc

    # ---- 注入跨模組依賴 ----
    order_svc.init_auth_service(auth_svc)
    notif_svc.init_auth_service(auth_svc)
    notif_svc.init_orders_service(order_svc)

    # auth 路由中的 profile 需要聚合 orders + notifications 資料
    from src.auth.routes import init_services as auth_init_services
    auth_init_services(order_svc, notif_svc)

    # ---- 註冊事件訂閱 ----
    subscribe("user.registered", notif_svc.on_user_registered)
    subscribe("user.password_reset", notif_svc.on_password_reset)
    subscribe("order.created", notif_svc.on_order_created)
    subscribe("order.status_changed", notif_svc.on_order_status_changed)
    subscribe("order.cancelled", notif_svc.on_order_cancelled)
    subscribe("order.shipped", notif_svc.on_order_shipped)
    subscribe("order.vip_reached", notif_svc.on_vip_reached)

    # ---- 註冊 Blueprints ----
    from src.auth.routes import auth_bp
    from src.orders.routes import orders_bp
    from src.notifications.routes import notifications_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(notifications_bp)

    # ---- 聚合路由：管理員總覽 ----
    @app.route("/api/admin/overview", methods=["GET"])
    @login_required
    def admin_overview():
        if not current_user.is_admin:
            return jsonify({"error": "需要管理員權限"}), 403
        return jsonify({
            "users": auth_svc.get_user_count(),
            "orders": order_svc.get_order_stats(),
            "notifications": notif_svc.get_notification_stats(),
        })

    # ---- 建立資料表 ----
    with app.app_context():
        db.create_all()

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True, port=5000)
