"""
共用 fixtures —— 提供 app、client、db、預設使用者與訂單。
"""

import pytest

from app import create_app
from database import db as _db
from events import clear as clear_events
from src.auth.services import register_user
from src.notifications.services import update_notification_prefs
from src.orders.services import create_order


@pytest.fixture()
def app():
    """建立測試用 Flask 應用（使用 in-memory SQLite）。"""
    test_app = create_app()
    test_app.config.update({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
    })

    with test_app.app_context():
        _db.create_all()
        yield test_app
        _db.session.remove()
        _db.drop_all()

    clear_events()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def db(app):
    return _db


@pytest.fixture()
def admin_user(app):
    """建立一個管理員使用者。"""
    user, _ = register_user("admin", "admin@shop.example.com", "admin123", phone="0912345678")
    from src.auth.models import User
    u = User.query.get(user.id)
    u.is_admin = True
    _db.session.commit()
    return u


@pytest.fixture()
def alice(app):
    user, _ = register_user("alice", "alice@example.com", "alice123", phone="0922222222")
    return user


@pytest.fixture()
def bob(app):
    user, _ = register_user("bob", "bob@example.com", "bob123")
    return user


@pytest.fixture()
def carol(app):
    user, _ = register_user("carol", "carol@example.com", "carol123", phone="0933333333")
    update_notification_prefs(user.id, notify_by_sms=True, notify_by_email=False)
    return user


@pytest.fixture()
def sample_items():
    return [
        {"name": "機械鍵盤", "price": 2500, "quantity": 1},
        {"name": "滑鼠墊", "price": 300, "quantity": 2},
    ]
