"""
業務邏輯層 —— auth、orders、notifications 三塊邏輯全部混在一起。
函式之間互相呼叫，形成緊密耦合。
"""

import json
from datetime import datetime, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from models import Notification, Order, User, db


# ========================================================================
#  Auth 相關（但會直接操作 Notification）
# ========================================================================


def register_user(username, email, password, phone=None):
    """註冊新使用者，同時發送歡迎通知 —— auth 直接建立 notification。"""
    if User.query.filter((User.username == username) | (User.email == email)).first():
        return None, "使用者名稱或 Email 已存在"

    user = User(
        username=username,
        email=email,
        phone=phone,
        password_hash=generate_password_hash(password),
    )
    db.session.add(user)
    db.session.flush()  # 先拿到 user.id

    # 直接建歡迎通知（auth ↔ notification 耦合）
    welcome = Notification(
        user_id=user.id,
        type="welcome",
        channel="email",
        title="歡迎加入！",
        message=f"嗨 {username}，歡迎來到我們的商店！立即瀏覽商品並下單吧。",
    )
    db.session.add(welcome)
    db.session.commit()

    # 直接呼叫通知發送（耦合！）
    welcome.send()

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
    """重設密碼 —— auth 邏輯直接建立並發送通知。"""
    user = User.query.filter_by(email=email).first()
    if not user:
        return False, "找不到該 Email 的使用者"

    fake_token = "reset-token-abc123"
    notif = Notification(
        user_id=user.id,
        type="password_reset",
        channel="email",
        title="密碼重設請求",
        message=f"請點擊以下連結重設密碼：https://shop.example.com/reset/{fake_token}",
    )
    db.session.add(notif)
    db.session.commit()
    notif.send()

    return True, "重設連結已發送至您的信箱"


def update_user_profile(user_id, **kwargs):
    """更新個人資料，包含通知偏好 —— auth 與 notification 設定混在一起。"""
    user = User.query.get(user_id)
    if not user:
        return None, "使用者不存在"

    # auth 欄位
    if "email" in kwargs:
        user.email = kwargs["email"]
    if "phone" in kwargs:
        user.phone = kwargs["phone"]
    if "password" in kwargs:
        user.password_hash = generate_password_hash(kwargs["password"])

    # notification 偏好欄位（塞在同一個函式裡）
    if "notify_by_email" in kwargs:
        user.notify_by_email = kwargs["notify_by_email"]
    if "notify_by_sms" in kwargs:
        user.notify_by_sms = kwargs["notify_by_sms"]
    if "notify_on_order_status" in kwargs:
        user.notify_on_order_status = kwargs["notify_on_order_status"]
    if "notify_on_promotion" in kwargs:
        user.notify_on_promotion = kwargs["notify_on_promotion"]

    db.session.commit()
    return user, None


def get_user_dashboard(user_id):
    """使用者儀表板 —— 一次撈 auth + order + notification 資料。"""
    user = User.query.get(user_id)
    if not user:
        return None

    recent_orders = (
        Order.query.filter_by(user_id=user_id)
        .order_by(Order.created_at.desc())
        .limit(5)
        .all()
    )

    unread_notifs = (
        Notification.query.filter_by(user_id=user_id, is_read=False)
        .order_by(Notification.created_at.desc())
        .limit(10)
        .all()
    )

    return {
        "user": {
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "is_admin": user.is_admin,
            "monthly_spending": user.recent_order_total(),
        },
        "recent_orders": [
            {
                "id": o.id,
                "status": o.status,
                "total": o.total_amount,
                "created_at": o.created_at.isoformat(),
            }
            for o in recent_orders
        ],
        "unread_notifications": [
            {
                "id": n.id,
                "type": n.type,
                "title": n.title,
                "created_at": n.created_at.isoformat(),
            }
            for n in unread_notifs
        ],
        "unread_count": user.unread_notification_count(),
    }


# ========================================================================
#  Orders 相關（但會直接操作 User 和 Notification）
# ========================================================================


def create_order(user_id, items, shipping_address):
    """建立訂單 —— 直接查 User、建 Notification。"""
    user = User.query.get(user_id)
    if not user:
        return None, "使用者不存在"
    if not user.is_active:
        return None, "帳號已停用，無法下單"

    # 計算總額（簡化版）
    total = sum(item["price"] * item["quantity"] for item in items)

    order = Order(
        user_id=user_id,
        items=json.dumps(items, ensure_ascii=False),
        total_amount=total,
        shipping_address=shipping_address,
        status="pending",
    )
    db.session.add(order)
    db.session.flush()

    # 直接建立訂單確認通知（order ↔ notification 耦合）
    notif = Notification(
        user_id=user_id,
        order_id=order.id,
        type="order_status",
        channel="email" if user.notify_by_email else "sms",
        title=f"訂單 #{order.id} 已建立",
        message=f"您的訂單已成功建立，總金額 ${total:.2f}，我們會盡快處理。",
    )
    db.session.add(notif)
    db.session.commit()

    # 發送通知
    notif.send()

    # VIP 邏輯（auth + order 耦合）：月消費超過 10000 自動升級
    if user.recent_order_total() > 10000:
        _send_vip_notification(user)

    return order, None


def cancel_order(user_id, order_id):
    """取消訂單 —— 檢查 user 權限、更新 order、發 notification。"""
    user = User.query.get(user_id)
    order = Order.query.get(order_id)

    if not order:
        return False, "訂單不存在"
    if order.user_id != user_id and not user.is_admin:
        return False, "無權限取消此訂單"
    if order.status in ("shipped", "delivered"):
        return False, "訂單已出貨，無法取消"

    order.update_status("cancelled")  # 這會在 model 裡建通知

    # 額外：通知管理員（三方耦合的典型例子）
    admins = User.query.filter_by(is_admin=True).all()
    for admin in admins:
        admin_notif = Notification(
            user_id=admin.id,
            order_id=order.id,
            type="order_status",
            channel="email",
            title=f"訂單 #{order.id} 已取消",
            message=f"使用者 {user.username} 取消了訂單 #{order.id}（金額: ${order.total_amount:.2f}）。",
        )
        db.session.add(admin_notif)
    db.session.commit()

    # 發送管理員通知
    for admin in admins:
        unsent = Notification.query.filter_by(user_id=admin.id, is_sent=False).all()
        for n in unsent:
            n.send()

    return True, "訂單已取消"


def get_order_detail(user_id, order_id):
    """取得訂單詳情 —— 混合了 auth 權限檢查和 notification 資料。"""
    user = User.query.get(user_id)
    order = Order.query.get(order_id)

    if not order:
        return None, "訂單不存在"
    if order.user_id != user_id and not user.is_admin:
        return None, "無權限查看此訂單"

    # 同時撈該訂單的通知紀錄（order ↔ notification 耦合）
    order_notifs = Notification.query.filter_by(order_id=order_id).all()

    return {
        "id": order.id,
        "status": order.status,
        "items": json.loads(order.items),
        "total_amount": order.total_amount,
        "shipping_address": order.shipping_address,
        "created_at": order.created_at.isoformat(),
        "updated_at": order.updated_at.isoformat(),
        "customer": {
            "username": user.username if order.user_id == user_id else order.customer.username,
            "email": order.customer.email,
        },
        "notifications": [
            {
                "id": n.id,
                "type": n.type,
                "title": n.title,
                "is_sent": n.is_sent,
                "created_at": n.created_at.isoformat(),
            }
            for n in order_notifs
        ],
    }, None


def process_order(order_id):
    """管理員處理訂單 —— 更新狀態、發通知。"""
    order = Order.query.get(order_id)
    if not order:
        return False, "訂單不存在"
    if order.status != "pending":
        return False, f"訂單狀態為 {order.status}，無法處理"

    order.update_status("confirmed")  # model 裡會建通知
    return True, "訂單已確認"


def ship_order(order_id, tracking_number=None):
    """出貨 —— 發送含追蹤碼的通知。"""
    order = Order.query.get(order_id)
    if not order:
        return False, "訂單不存在"
    if order.status != "confirmed":
        return False, f"訂單狀態為 {order.status}，無法出貨"

    order.update_status("shipped")

    # 額外發送含追蹤碼的通知（重複建通知的壞味道）
    if tracking_number:
        user = User.query.get(order.user_id)
        track_notif = Notification(
            user_id=order.user_id,
            order_id=order.id,
            type="order_status",
            channel="sms" if user.notify_by_sms else "email",
            title=f"訂單 #{order.id} 已出貨",
            message=f"您的包裹已出貨！追蹤碼：{tracking_number}",
        )
        db.session.add(track_notif)
        db.session.commit()
        track_notif.send()

    return True, "訂單已出貨"


# ========================================================================
#  Notification 相關（但會直接操作 User 和 Order）
# ========================================================================


def get_user_notifications(user_id, unread_only=False):
    """取得使用者通知列表。"""
    query = Notification.query.filter_by(user_id=user_id)
    if unread_only:
        query = query.filter_by(is_read=False)
    return query.order_by(Notification.created_at.desc()).all()


def mark_notification_read(user_id, notification_id):
    """標記通知已讀。"""
    notif = Notification.query.get(notification_id)
    if not notif or notif.user_id != user_id:
        return False
    notif.is_read = True
    db.session.commit()
    return True


def send_promotion_notification(title, message, target_audience="all"):
    """發送促銷通知 —— 直接查 User 和 Order 來決定受眾（三方耦合）。"""
    if target_audience == "all":
        users = User.query.filter_by(is_active=True, notify_on_promotion=True).all()
    elif target_audience == "vip":
        # 直接在通知邏輯裡查訂單金額（notification ↔ order ↔ auth 耦合）
        users = User.query.filter_by(is_active=True, notify_on_promotion=True).all()
        users = [u for u in users if u.recent_order_total() > 5000]
    elif target_audience == "inactive_buyers":
        # 查超過 60 天沒下單的使用者
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(days=60)
        active_buyer_ids = (
            db.session.query(Order.user_id)
            .filter(Order.created_at >= cutoff)
            .distinct()
            .all()
        )
        active_ids = {row[0] for row in active_buyer_ids}
        users = [
            u
            for u in User.query.filter_by(is_active=True, notify_on_promotion=True).all()
            if u.id not in active_ids
        ]
    else:
        users = []

    sent_count = 0
    for user in users:
        channel = "email" if user.notify_by_email else ("sms" if user.notify_by_sms else None)
        if not channel:
            continue

        notif = Notification(
            user_id=user.id,
            type="promotion",
            channel=channel,
            title=title,
            message=message,
        )
        db.session.add(notif)
        db.session.flush()
        notif.send()
        sent_count += 1

    db.session.commit()
    return sent_count


def send_pending_notifications():
    """批次發送未寄出的通知 —— 直接存取 User 資料。"""
    unsent = Notification.query.filter_by(is_sent=False).all()
    results = {"success": 0, "failed": 0}
    for notif in unsent:
        if notif.send():
            results["success"] += 1
        else:
            results["failed"] += 1
    return results


def get_notification_stats():
    """通知統計 —— 混合查詢 User 和 Order 資料。"""
    total = Notification.query.count()
    sent = Notification.query.filter_by(is_sent=True).count()
    unread = Notification.query.filter_by(is_read=False).count()

    # 按類型統計（直接用 Order 和 User 資料）
    by_type = (
        db.session.query(Notification.type, db.func.count(Notification.id))
        .group_by(Notification.type)
        .all()
    )

    # 最活躍的使用者（notification ↔ auth 耦合）
    top_users = (
        db.session.query(User.username, db.func.count(Notification.id))
        .join(Notification, User.id == Notification.user_id)
        .group_by(User.username)
        .order_by(db.func.count(Notification.id).desc())
        .limit(5)
        .all()
    )

    return {
        "total": total,
        "sent": sent,
        "unread": unread,
        "by_type": {t: c for t, c in by_type},
        "top_recipients": [{"username": u, "count": c} for u, c in top_users],
    }


# ========================================================================
#  跨領域的 helper（三塊邏輯全部攪在一起的極端例子）
# ========================================================================


def _send_vip_notification(user):
    """當使用者消費達標時發送 VIP 通知。"""
    notif = Notification(
        user_id=user.id,
        type="promotion",
        channel="email",
        title="恭喜成為 VIP 會員！",
        message=f"親愛的 {user.username}，您的月消費已超過 $10,000，已升級為 VIP 會員，享有專屬優惠！",
    )
    db.session.add(notif)
    db.session.commit()
    notif.send()


def admin_overview():
    """管理員總覽 —— 一個函式碰三張表，三塊領域全混在一起。"""
    total_users = User.query.count()
    active_users = User.query.filter_by(is_active=True).count()
    total_orders = Order.query.count()
    pending_orders = Order.query.filter_by(status="pending").count()
    revenue = db.session.query(db.func.sum(Order.total_amount)).filter(
        Order.status.notin_(["cancelled"])
    ).scalar() or 0

    notif_stats = get_notification_stats()

    return {
        "users": {"total": total_users, "active": active_users},
        "orders": {
            "total": total_orders,
            "pending": pending_orders,
            "revenue": revenue,
        },
        "notifications": notif_stats,
    }
