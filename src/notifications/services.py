"""
通知模組的業務邏輯層 —— 從 monolith services.py 拆解而來。
透過依賴注入取得 auth / orders 服務，不直接 import 其他模組。
透過事件處理函式響應來自 auth / orders 模組的事件。
"""

from database import db
from src.notifications.models import Notification, NotificationPreference


# ========================================================================
#  依賴注入
# ========================================================================

_auth_service = None
_orders_service = None


def init_auth_service(service):
    global _auth_service
    _auth_service = service


def init_orders_service(service):
    global _orders_service
    _orders_service = service


# ========================================================================
#  核心 helper
# ========================================================================


def _resolve_channel_and_address(prefs, user_info):
    """根據偏好和使用者資訊，決定通知管道與收件地址。
    回傳 (channel, delivery_address)；若無可用管道則回傳 (None, None)。
    """
    if prefs and prefs.notify_by_email:
        return "email", user_info.get("email") if user_info else None
    if prefs and prefs.notify_by_sms:
        return "sms", user_info.get("phone") if user_info else None
    # 無偏好時預設 email
    return "email", user_info.get("email") if user_info else None


def _send_to_user(user_id, type, title, message, order_id=None, pref_flag=None):
    """查偏好 → 查使用者資訊 → 決定管道 → 建立並發送通知。
    pref_flag: 若指定（如 "notify_on_order_status"），會檢查該偏好是否開啟。
    """
    prefs = _get_or_create_prefs(user_id)
    if pref_flag and not getattr(prefs, pref_flag, True):
        return None

    user_info = _auth_service.get_user_by_id(user_id)
    channel, delivery_address = _resolve_channel_and_address(prefs, user_info)

    return create_and_send_notification(
        user_id=user_id,
        order_id=order_id,
        type=type,
        channel=channel,
        delivery_address=delivery_address,
        title=title,
        message=message,
    )


def create_and_send_notification(user_id, type, title, message, channel="email",
                                 delivery_address=None, order_id=None):
    """建立通知紀錄並立即發送。"""
    notif = Notification(
        user_id=user_id,
        order_id=order_id,
        type=type,
        channel=channel,
        title=title,
        message=message,
        delivery_address=delivery_address,
    )
    db.session.add(notif)
    _send_notification(notif)
    return notif


def _send_notification(notif):
    """模擬發送通知，不再查詢 User 模型。"""
    if notif.channel == "email":
        print(f"[EMAIL] To: {notif.delivery_address} | Subject: {notif.title} | Body: {notif.message}")
    elif notif.channel == "sms":
        print(f"[SMS] To: {notif.delivery_address} | {notif.message}")

    notif.is_sent = True
    db.session.commit()


def _get_or_create_prefs(user_id):
    """取得使用者的通知偏好設定，若不存在則建立預設值。"""
    prefs = NotificationPreference.query.filter_by(user_id=user_id).first()
    if not prefs:
        prefs = NotificationPreference(user_id=user_id)
        db.session.add(prefs)
        db.session.commit()
    return prefs


# ========================================================================
#  事件處理函式
# ========================================================================


def on_user_registered(user_id, username, email):
    """處理 user.registered 事件。"""
    create_and_send_notification(
        user_id=user_id,
        type="welcome",
        channel="email",
        delivery_address=email,
        title="歡迎加入！",
        message=f"嗨 {username}，歡迎來到我們的商店！立即瀏覽商品並下單吧。",
    )
    _get_or_create_prefs(user_id)


def on_password_reset(user_id, email, reset_token):
    """處理 user.password_reset 事件。"""
    create_and_send_notification(
        user_id=user_id,
        type="password_reset",
        channel="email",
        delivery_address=email,
        title="密碼重設請求",
        message=f"請點擊以下連結重設密碼：https://shop.example.com/reset/{reset_token}",
    )


def on_order_created(order_id, user_id, total_amount):
    """處理 order.created 事件。"""
    _send_to_user(
        user_id, "order_status",
        title=f"訂單 #{order_id} 已建立",
        message=f"您的訂單已成功建立，總金額 ${total_amount:.2f}，我們會盡快處理。",
        order_id=order_id,
        pref_flag="notify_on_order_status",
    )


def on_order_status_changed(order_id, user_id, old_status, new_status):
    """處理 order.status_changed 事件。"""
    _send_to_user(
        user_id, "order_status",
        title=f"訂單 #{order_id} 狀態更新",
        message=f"您的訂單狀態已從 {old_status} 變更為 {new_status}。",
        order_id=order_id,
        pref_flag="notify_on_order_status",
    )


def on_order_cancelled(order_id, user_id, username, total_amount, admin_ids):
    """處理 order.cancelled 事件 —— 通知訂單擁有者及所有管理員。"""
    _send_to_user(
        user_id, "order_status",
        title=f"訂單 #{order_id} 已取消",
        message="您的訂單狀態已從 pending 變更為 cancelled。",
        order_id=order_id,
        pref_flag="notify_on_order_status",
    )

    # 批次取得所有管理員資訊，避免 N+1
    admin_infos = {aid: _auth_service.get_user_by_id(aid) for aid in admin_ids}
    for admin_id, admin_info in admin_infos.items():
        create_and_send_notification(
            user_id=admin_id,
            order_id=order_id,
            type="order_status",
            channel="email",
            delivery_address=admin_info.get("email") if admin_info else None,
            title=f"訂單 #{order_id} 已取消",
            message=f"使用者 {username} 取消了訂單 #{order_id}（金額: ${total_amount:.2f}）。",
        )


def on_order_shipped(order_id, user_id, tracking_number):
    """處理 order.shipped 事件。"""
    _send_to_user(
        user_id, "order_status",
        title=f"訂單 #{order_id} 已出貨",
        message=f"您的包裹已出貨！追蹤碼：{tracking_number}",
        order_id=order_id,
        pref_flag="notify_on_order_status",
    )


def on_vip_reached(order_id, user_id):
    """處理 order.vip_reached 事件。"""
    user_info = _auth_service.get_user_by_id(user_id)
    username = user_info.get("username", "") if user_info else ""
    delivery_address = user_info.get("email") if user_info else None

    create_and_send_notification(
        user_id=user_id,
        type="promotion",
        channel="email",
        delivery_address=delivery_address,
        title="恭喜成為 VIP 會員！",
        message=f"親愛的 {username}，您的月消費已超過 $10,000，已升級為 VIP 會員，享有專屬優惠！",
    )


# ========================================================================
#  通知查詢與管理
# ========================================================================


def get_user_notifications(user_id, unread_only=False, limit=None):
    """取得使用者通知列表。"""
    query = Notification.query.filter_by(user_id=user_id)
    if unread_only:
        query = query.filter_by(is_read=False)
    query = query.order_by(Notification.created_at.desc())
    if limit:
        query = query.limit(limit)
    return query.all()


def mark_notification_read(user_id, notification_id):
    """標記通知已讀。"""
    notif = Notification.query.get(notification_id)
    if not notif or notif.user_id != user_id:
        return False
    notif.is_read = True
    db.session.commit()
    return True


def get_unread_count(user_id):
    """取得未讀通知數量。"""
    return Notification.query.filter_by(user_id=user_id, is_read=False).count()


def get_user_notification_prefs(user_id):
    """取得使用者的通知偏好設定。"""
    prefs = _get_or_create_prefs(user_id)
    return {
        "user_id": prefs.user_id,
        "notify_by_email": prefs.notify_by_email,
        "notify_by_sms": prefs.notify_by_sms,
        "notify_on_order_status": prefs.notify_on_order_status,
        "notify_on_promotion": prefs.notify_on_promotion,
    }


def update_notification_prefs(user_id, **kwargs):
    """更新使用者的通知偏好設定。"""
    prefs = _get_or_create_prefs(user_id)

    if "notify_by_email" in kwargs:
        prefs.notify_by_email = kwargs["notify_by_email"]
    if "notify_by_sms" in kwargs:
        prefs.notify_by_sms = kwargs["notify_by_sms"]
    if "notify_on_order_status" in kwargs:
        prefs.notify_on_order_status = kwargs["notify_on_order_status"]
    if "notify_on_promotion" in kwargs:
        prefs.notify_on_promotion = kwargs["notify_on_promotion"]

    db.session.commit()
    return prefs


def send_promotion_notification(title, message, target_audience="all"):
    """發送促銷通知 —— 透過注入的 service 取得受眾資訊。"""
    prefs_list = NotificationPreference.query.filter_by(notify_on_promotion=True).all()

    if target_audience == "vip":
        prefs_list = [
            p for p in prefs_list
            if _orders_service.get_recent_order_total(p.user_id) > 5000
        ]
    elif target_audience == "inactive_buyers":
        active_ids = set(_orders_service.get_active_buyer_ids(since_days=60))
        prefs_list = [p for p in prefs_list if p.user_id not in active_ids]

    # 批次取得所有目標使用者資訊，避免 N+1
    user_ids = [p.user_id for p in prefs_list]
    user_infos = {uid: _auth_service.get_user_by_id(uid) for uid in user_ids}

    sent_count = 0
    for p in prefs_list:
        channel, delivery_address = _resolve_channel_and_address(p, user_infos.get(p.user_id))
        if not channel or not delivery_address:
            continue

        create_and_send_notification(
            user_id=p.user_id,
            type="promotion",
            channel=channel,
            delivery_address=delivery_address,
            title=title,
            message=message,
        )
        sent_count += 1

    return sent_count


def send_pending_notifications():
    """批次發送未寄出的通知。"""
    unsent = Notification.query.filter_by(is_sent=False).all()
    results = {"success": 0, "failed": 0}
    for notif in unsent:
        try:
            _send_notification(notif)
            results["success"] += 1
        except Exception:
            results["failed"] += 1
    return results


def get_notification_stats():
    """通知統計。"""
    total = Notification.query.count()
    sent = Notification.query.filter_by(is_sent=True).count()
    unread = Notification.query.filter_by(is_read=False).count()

    by_type = (
        db.session.query(Notification.type, db.func.count(Notification.id))
        .group_by(Notification.type)
        .all()
    )

    # 批次取得 top recipients 的使用者名稱
    top_user_rows = (
        db.session.query(Notification.user_id, db.func.count(Notification.id))
        .group_by(Notification.user_id)
        .order_by(db.func.count(Notification.id).desc())
        .limit(5)
        .all()
    )

    user_ids = [uid for uid, _ in top_user_rows]
    user_infos = {uid: _auth_service.get_user_by_id(uid) for uid in user_ids} if _auth_service else {}

    top_recipients = []
    for uid, count in top_user_rows:
        info = user_infos.get(uid)
        username = info.get("username", f"user_{uid}") if info else f"user_{uid}"
        top_recipients.append({"username": username, "count": count})

    return {
        "total": total,
        "sent": sent,
        "unread": unread,
        "by_type": {t: c for t, c in by_type},
        "top_recipients": top_recipients,
    }
