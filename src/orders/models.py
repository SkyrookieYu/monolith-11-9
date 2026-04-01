"""
訂單資料模型 —— 從 monolith models.py 拆出，移除與 User / Notification 的耦合。
"""

from datetime import datetime, timezone

from database import db


class Order(db.Model):
    """訂單模型 —— 解耦後不再直接引用 User 或 Notification。"""

    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False)  # 不再使用 ForeignKey，與 auth 模組解耦
    status = db.Column(db.String(20), default="pending")  # pending / confirmed / shipped / delivered / cancelled
    items = db.Column(db.Text, nullable=False)  # JSON 字串，簡化處理
    total_amount = db.Column(db.Float, nullable=False)
    shipping_address = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def update_status(self, new_status):
        """純粹更新狀態，不再建立通知（通知由事件系統處理）。"""
        self.status = new_status
        self.updated_at = datetime.now(timezone.utc)
        db.session.add(self)
        db.session.commit()
        return self
