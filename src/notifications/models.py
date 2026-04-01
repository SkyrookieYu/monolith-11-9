"""
通知模組的資料模型 —— 從 monolith models.py 拆解而來。
Notification 與 NotificationPreference 兩個模型，
不再直接引用 User 或 Order，改用 user_id / order_id 整數欄位。
"""

from datetime import datetime, timezone

from database import db


class Notification(db.Model):
    """通知模型 —— 不再直接依賴 User 或 Order 模型。"""

    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False)  # 不使用 ForeignKey，解除與 User 的耦合
    order_id = db.Column(db.Integer, nullable=True)  # 不使用 ForeignKey，解除與 Order 的耦合
    type = db.Column(db.String(30), nullable=False)  # order_status / promotion / welcome / password_reset
    channel = db.Column(db.String(10), nullable=False)  # email / sms
    title = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, default=False)
    is_sent = db.Column(db.Boolean, default=False)
    delivery_address = db.Column(db.String(200), nullable=True)  # 儲存 email 或手機號碼，發送時不需再查 User
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class NotificationPreference(db.Model):
    """通知偏好設定 —— 從 User 模型中拆出，獨立管理。"""

    __tablename__ = "notification_preferences"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, unique=True, nullable=False)  # 不使用 ForeignKey
    notify_by_email = db.Column(db.Boolean, default=True)
    notify_by_sms = db.Column(db.Boolean, default=False)
    notify_on_order_status = db.Column(db.Boolean, default=True)
    notify_on_promotion = db.Column(db.Boolean, default=True)
