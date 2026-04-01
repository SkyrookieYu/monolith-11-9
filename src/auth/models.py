"""
Auth 模組的資料模型 —— 只保留與身份驗證相關的欄位。
通知偏好、訂單關聯、通知關聯已移至各自的模組。
"""

from datetime import datetime, timezone

from flask_login import UserMixin

from database import db


class User(UserMixin, db.Model):
    """使用者模型 —— 僅負責 auth 相關職責。"""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    phone = db.Column(db.String(20), nullable=True)
    password_hash = db.Column(db.String(256), nullable=False)
    is_active = db.Column(db.Boolean, default=True)
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
