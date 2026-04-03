"""
Auth 模組測試 —— 涵蓋 service 層與 route 層。
"""

import pytest
from werkzeug.security import check_password_hash

from src.auth.models import User
from src.auth.services import (
    check_user_active,
    check_user_admin,
    get_admin_user_ids,
    get_user_by_id,
    get_user_count,
    login_user,
    register_user,
    reset_password,
    update_user_profile,
)


# ========================================================================
#  Service 層：register_user
# ========================================================================


class Test註冊使用者:
    def test_註冊成功(self, app):
        user, error = register_user("newuser", "new@example.com", "pass123", phone="0911111111")
        assert error is None
        assert user is not None
        assert user.username == "newuser"
        assert user.email == "new@example.com"
        assert user.phone == "0911111111"

    def test_重複使用者名稱(self, alice):
        user, error = register_user("alice", "other@example.com", "pass123")
        assert user is None
        assert "已存在" in error

    def test_重複電子郵件(self, alice):
        user, error = register_user("someone", "alice@example.com", "pass123")
        assert user is None
        assert "已存在" in error


# ========================================================================
#  Service 層：login_user
# ========================================================================


class Test登入使用者:
    def test_登入成功(self, alice):
        user, error = login_user("alice", "alice123")
        assert error is None
        assert user.id == alice.id

    def test_密碼錯誤(self, alice):
        user, error = login_user("alice", "wrongpassword")
        assert user is None
        assert "密碼錯誤" in error

    def test_帳號已停用(self, alice, db):
        alice.is_active = False
        db.session.commit()
        user, error = login_user("alice", "alice123")
        assert user is None
        assert "停用" in error


# ========================================================================
#  Service 層：reset_password
# ========================================================================


class Test重設密碼:
    def test_重設成功_發佈事件(self, alice):
        captured = []
        from events import subscribe
        subscribe("user.password_reset", lambda **kw: captured.append(kw))

        success, message = reset_password("alice@example.com")
        assert success is True
        assert "已發送" in message
        assert len(captured) == 1
        assert captured[0]["user_id"] == alice.id

    def test_未知信箱(self, app):
        success, message = reset_password("nobody@example.com")
        assert success is False
        assert "找不到" in message


# ========================================================================
#  Service 層：update_user_profile
# ========================================================================


class Test更新使用者資料:
    def test_更新電子郵件(self, alice):
        user, error = update_user_profile(alice.id, email="newalice@example.com")
        assert error is None
        assert user.email == "newalice@example.com"

    def test_更新電話(self, alice):
        user, error = update_user_profile(alice.id, phone="0999999999")
        assert error is None
        assert user.phone == "0999999999"

    def test_更新密碼(self, alice):
        user, error = update_user_profile(alice.id, password="newpassword")
        assert error is None
        assert check_password_hash(user.password_hash, "newpassword")


# ========================================================================
#  Service 層：get_user_by_id
# ========================================================================


class Test取得使用者:
    def test_找到使用者(self, alice):
        result = get_user_by_id(alice.id)
        assert result is not None
        assert result["username"] == "alice"
        assert result["email"] == "alice@example.com"

    def test_找不到使用者(self, app):
        result = get_user_by_id(99999)
        assert result is None


# ========================================================================
#  Service 層：check_user_active / check_user_admin
# ========================================================================


class Test檢查使用者狀態:
    def test_啟用使用者(self, alice):
        assert check_user_active(alice.id) is True

    def test_停用使用者(self, alice, db):
        alice.is_active = False
        db.session.commit()
        assert check_user_active(alice.id) is False

    def test_不存在的使用者(self, app):
        assert check_user_active(99999) is False

    def test_管理員(self, admin_user):
        assert check_user_admin(admin_user.id) is True

    def test_非管理員(self, alice):
        assert check_user_admin(alice.id) is False

    def test_不存在的使用者_非管理員(self, app):
        assert check_user_admin(99999) is False


# ========================================================================
#  Service 層：get_admin_user_ids
# ========================================================================


class Test取得管理員列表:
    def test_回傳管理員ID(self, admin_user, alice, bob):
        ids = get_admin_user_ids()
        assert admin_user.id in ids
        assert alice.id not in ids
        assert bob.id not in ids


# ========================================================================
#  Service 層：get_user_count
# ========================================================================


class Test取得使用者統計:
    def test_正確計數(self, alice, bob, db):
        bob.is_active = False
        db.session.commit()
        result = get_user_count()
        assert result["total"] == 2
        assert result["active"] == 1


# ========================================================================
#  Route 層：POST /api/auth/register
# ========================================================================


class Test註冊路由:
    def test_註冊成功_201(self, client):
        resp = client.post("/api/auth/register", json={
            "username": "routeuser",
            "email": "route@example.com",
            "password": "pass123",
        })
        assert resp.status_code == 201
        assert resp.get_json()["user_id"] is not None

    def test_重複註冊_400(self, client, alice):
        resp = client.post("/api/auth/register", json={
            "username": "alice",
            "email": "alice@example.com",
            "password": "pass123",
        })
        assert resp.status_code == 400
        assert "error" in resp.get_json()


# ========================================================================
#  Route 層：POST /api/auth/login
# ========================================================================


class Test登入路由:
    def test_登入成功(self, client, alice):
        resp = client.post("/api/auth/login", json={
            "username": "alice",
            "password": "alice123",
        })
        assert resp.status_code == 200
        assert resp.get_json()["user_id"] == alice.id

    def test_密碼錯誤_401(self, client, alice):
        resp = client.post("/api/auth/login", json={
            "username": "alice",
            "password": "wrong",
        })
        assert resp.status_code == 401
        assert "error" in resp.get_json()


# ========================================================================
#  Route 層：POST /api/auth/reset-password
# ========================================================================


class Test重設密碼路由:
    def test_重設成功_200(self, client, alice):
        resp = client.post("/api/auth/reset-password", json={
            "email": "alice@example.com",
        })
        assert resp.status_code == 200

    def test_未知信箱_404(self, client):
        resp = client.post("/api/auth/reset-password", json={
            "email": "nobody@example.com",
        })
        assert resp.status_code == 404
