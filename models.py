"""
所有資料模型放在同一個檔案，彼此直接引用。
User、Order、Notification 三者緊密耦合。
"""

from datetime import datetime, timezone

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class User(UserMixin, db.Model):
    """使用者模型 —— 同時承擔 auth 與 notification 偏好的職責。"""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    phone = db.Column(db.String(20), nullable=True)
    password_hash = db.Column(db.String(256), nullable=False)
    is_active = db.Column(db.Boolean, default=True)
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    # 通知偏好直接塞在 User 裡（耦合：auth ↔ notification）
    notify_by_email = db.Column(db.Boolean, default=True)
    notify_by_sms = db.Column(db.Boolean, default=False)
    notify_on_order_status = db.Column(db.Boolean, default=True)
    notify_on_promotion = db.Column(db.Boolean, default=True)

    # 訂單關聯
    orders = db.relationship("Order", backref="customer", lazy="dynamic")
    notifications = db.relationship("Notification", backref="recipient", lazy="dynamic")

    # ---- 直接在 model 裡做業務邏輯（不好的做法，方便後續拆解練習） ----
    def recent_order_total(self):
        """計算最近 30 天消費總額 —— Order 邏輯洩漏到 User。"""
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(days=30)
        total = (
            db.session.query(db.func.sum(Order.total_amount))
            .filter(Order.user_id == self.id, Order.created_at >= cutoff)
            .scalar()
        )
        return total or 0

    def unread_notification_count(self):
        """未讀通知數 —— Notification 邏輯洩漏到 User。"""
        return Notification.query.filter_by(user_id=self.id, is_read=False).count()


class Order(db.Model):
    """訂單模型 —— 直接引用 User 欄位、在 model 層觸發通知。"""

    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    status = db.Column(db.String(20), default="pending")  # pending / confirmed / shipped / delivered / cancelled
    items = db.Column(db.Text, nullable=False)  # JSON 字串，簡化處理
    total_amount = db.Column(db.Float, nullable=False)
    shipping_address = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    notifications = db.relationship("Notification", backref="order", lazy="dynamic")

    def update_status(self, new_status):
        """更新狀態並直接建立通知 —— Order 與 Notification 耦合。"""
        old_status = self.status
        self.status = new_status
        self.updated_at = datetime.now(timezone.utc)
        db.session.add(self)

        # 直接在 model 裡建通知（耦合！）
        user = User.query.get(self.user_id)
        if user and user.notify_on_order_status:
            notif = Notification(
                user_id=self.user_id,
                order_id=self.id,
                type="order_status",
                channel="email" if user.notify_by_email else "sms",
                title=f"訂單 #{self.id} 狀態更新",
                message=f"您的訂單狀態已從 {old_status} 變更為 {new_status}。",
            )
            db.session.add(notif)

        db.session.commit()
        return self


class Notification(db.Model):
    """通知模型 —— 同時知道 User 和 Order 的細節。"""

    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=True)
    type = db.Column(db.String(30), nullable=False)  # order_status / promotion / welcome / password_reset
    channel = db.Column(db.String(10), nullable=False)  # email / sms
    title = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, default=False)
    is_sent = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def send(self):
        """模擬發送 —— 直接讀取 User 的 email/phone（耦合！）。"""
        user = User.query.get(self.user_id)
        if not user:
            return False

        if self.channel == "email":
            # 模擬寄信
            print(f"[EMAIL] To: {user.email} | Subject: {self.title} | Body: {self.message}")
        elif self.channel == "sms":
            if not user.phone:
                print(f"[SMS FAILED] User {user.username} 沒有設定手機號碼")
                return False
            print(f"[SMS] To: {user.phone} | {self.message}")

        self.is_sent = True
        db.session.commit()
        return True
