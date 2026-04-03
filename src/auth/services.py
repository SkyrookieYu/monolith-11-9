"""
Auth 模組的業務邏輯層。
透過事件匯流排（events.publish）與其他模組溝通，不直接 import orders 或 notifications。
"""

from werkzeug.security import check_password_hash, generate_password_hash

from database import db
from events import publish
from src.auth.models import User


# ========================================================================
#  從原始 monolith 遷移的函式（已解耦）
# ========================================================================


def register_user(username, email, password, phone=None):
    """註冊新使用者，透過事件通知其他模組（取代直接建立 Notification）。"""
    if User.query.filter((User.username == username) | (User.email == email)).first():
        return None, "使用者名稱或 Email 已存在"

    user = User(
        username=username,
        email=email,
        phone=phone,
        password_hash=generate_password_hash(password),
    )
    db.session.add(user)
    db.session.commit()

    # 發佈事件，讓 notifications 模組自行處理歡迎通知
    publish("user.registered", user_id=user.id, username=username, email=email)

    return user, None


def login_user(username, password):
    """登入驗證。"""
    user = User.query.filter_by(username=username).first()
    if not user or not check_password_hash(user.password_hash, password):
        return None, "使用者名稱或密碼錯誤"
    if not user.is_active:
        return None, "帳號已被停用"
    return user, None


def reset_password(email):
    """重設密碼 —— 透過事件發佈，讓 notifications 模組處理通知發送。"""
    user = User.query.filter_by(email=email).first()
    if not user:
        return False, "找不到該 Email 的使用者"

    fake_token = "reset-token-abc123"

    # 發佈事件，取代直接建立 Notification
    publish("user.password_reset", user_id=user.id, email=user.email, reset_token=fake_token)

    return True, "重設連結已發送至您的信箱"


def update_user_profile(user_id, **kwargs):
    """更新個人資料 —— 只處理 auth 相關欄位（email、phone、password）。
    通知偏好已移至 notifications 模組。
    """
    user = User.query.get(user_id)
    if not user:
        return None, "使用者不存在"

    # 僅處理 auth 欄位
    if "email" in kwargs:
        user.email = kwargs["email"]
    if "phone" in kwargs:
        user.phone = kwargs["phone"]
    if "password" in kwargs:
        user.password_hash = generate_password_hash(kwargs["password"])

    db.session.commit()
    return user, None


# ========================================================================
#  新增的服務介面函式（供其他模組透過注入呼叫）
# ========================================================================


def get_user_by_id(user_id):
    """回傳使用者基本資料字典，找不到則回傳 None。"""
    user = User.query.get(user_id)
    if not user:
        return None
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "phone": user.phone,
        "is_active": user.is_active,
        "is_admin": user.is_admin,
    }


def check_user_active(user_id):
    """檢查使用者是否為啟用狀態。"""
    user = User.query.get(user_id)
    if not user:
        return False
    return user.is_active


def check_user_admin(user_id):
    """檢查使用者是否為管理員。"""
    user = User.query.get(user_id)
    if not user:
        return False
    return user.is_admin


def get_admin_user_ids():
    """回傳所有管理員的 user id 列表。"""
    rows = db.session.query(User.id).filter_by(is_admin=True).all()
    return [row[0] for row in rows]


def get_user_count():
    """回傳使用者統計：總數與啟用數。"""
    row = db.session.query(
        db.func.count(User.id),
        db.func.count(db.case((User.is_active == True, 1))),  # noqa: E712
    ).one()
    return {"total": row[0], "active": row[1]}
