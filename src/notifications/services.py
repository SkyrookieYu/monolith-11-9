"""
通知模組的業務邏輯層 —— 從 monolith services.py 拆解而來。
透過依賴注入取得 auth / orders 服務，不直接 import 其他模組。
透過事件處理函式響應來自 auth / orders 模組的事件。
"""

from database import db
from src.notifications.models import Notification, NotificationPreference


# ========================================================================
#  依賴注入 —— 跨模組查詢透過注入的 service 物件，而非直接 import
# ========================================================================

_auth_service = None
_orders_service = None


def init_auth_service(service):
    """注入 auth 服務，用於查詢使用者資訊。"""
    global _auth_service
    _auth_service = service


def init_orders_service(service):
    """注入 orders 服務，用於查詢訂單資訊。"""
    global _orders_service
    _orders_service = service


# ========================================================================
#  核心 helper 函式
# ========================================================================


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
    db.session.flush()

    _send_notification(notif)
    return notif


def _send_notification(notif):
    """模擬發送通知 —— 取代原本 Notification.send() 方法，不再查詢 User 模型。"""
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
#  事件處理函式 —— 訂閱來自 auth / orders 模組的事件
# ========================================================================


def on_user_registered(user_id, username, email):
    """處理 user_registered 事件 —— 發送歡迎通知並建立預設偏好設定。"""
    # 發送歡迎通知
    create_and_send_notification(
        user_id=user_id,
        type="welcome",
        channel="email",
        delivery_address=email,
        title="歡迎加入！",
        message=f"嗨 {username}，歡迎來到我們的商店！立即瀏覽商品並下單吧。",
    )

    # 建立預設通知偏好
    _get_or_create_prefs(user_id)


def on_password_reset(user_id, email, reset_token):
    """處理 password_reset 事件 —— 發送密碼重設通知。"""
    create_and_send_notification(
        user_id=user_id,
        type="password_reset",
        channel="email",
        delivery_address=email,
        title="密碼重設請求",
        message=f"請點擊以下連結重設密碼：https://shop.example.com/reset/{reset_token}",
    )


def on_order_created(order_id, user_id, total_amount):
    """處理 order_created 事件 —— 檢查偏好後發送訂單建立通知。"""
    prefs = _get_or_create_prefs(user_id)
    if not prefs.notify_on_order_status:
        return

    # 透過注入的 auth_service 取得使用者資訊
    user_info = _auth_service.get_user_by_id(user_id)
    delivery_address = user_info.get("email") if user_info else None

    # 根據偏好決定通知頻道
    channel = "email" if prefs.notify_by_email else "sms"

    create_and_send_notification(
        user_id=user_id,
        order_id=order_id,
        type="order_status",
        channel=channel,
        delivery_address=delivery_address,
        title=f"訂單 #{order_id} 已建立",
        message=f"您的訂單已成功建立，總金額 ${total_amount:.2f}，我們會盡快處理。",
    )


def on_order_status_changed(order_id, user_id, old_status, new_status):
    """處理 order_status_changed 事件 —— 檢查偏好後發送狀態變更通知。"""
    prefs = _get_or_create_prefs(user_id)
    if not prefs.notify_on_order_status:
        return

    # 透過注入的 auth_service 取得使用者資訊
    user_info = _auth_service.get_user_by_id(user_id)
    delivery_address = user_info.get("email") if user_info else None

    channel = "email" if prefs.notify_by_email else "sms"

    create_and_send_notification(
        user_id=user_id,
        order_id=order_id,
        type="order_status",
        channel=channel,
        delivery_address=delivery_address,
        title=f"訂單 #{order_id} 狀態更新",
        message=f"您的訂單狀態已從 {old_status} 變更為 {new_status}。",
    )


def on_order_cancelled(order_id, user_id, username, total_amount, admin_ids):
    """處理 order_cancelled 事件 —— 通知訂單擁有者及所有管理員。"""
    # 通知訂單擁有者（狀態變更）
    prefs = _get_or_create_prefs(user_id)
    user_info = _auth_service.get_user_by_id(user_id)
    delivery_address = user_info.get("email") if user_info else None

    channel = "email" if prefs.notify_by_email else "sms"

    create_and_send_notification(
        user_id=user_id,
        order_id=order_id,
        type="order_status",
        channel=channel,
        delivery_address=delivery_address,
        title=f"訂單 #{order_id} 已取消",
        message=f"您的訂單狀態已從 pending 變更為 cancelled。",
    )

    # 通知每位管理員
    for admin_id in admin_ids:
        admin_info = _auth_service.get_user_by_id(admin_id)
        admin_email = admin_info.get("email") if admin_info else None

        create_and_send_notification(
            user_id=admin_id,
            order_id=order_id,
            type="order_status",
            channel="email",
            delivery_address=admin_email,
            title=f"訂單 #{order_id} 已取消",
            message=f"使用者 {username} 取消了訂單 #{order_id}（金額: ${total_amount:.2f}）。",
        )


def on_order_shipped(order_id, user_id, tracking_number):
    """處理 order_shipped 事件 —— 發送含追蹤碼的出貨通知。"""
    prefs = _get_or_create_prefs(user_id)
    user_info = _auth_service.get_user_by_id(user_id)

    # 使用者偏好 sms 就用 sms，否則用 email
    if prefs.notify_by_sms:
        channel = "sms"
        delivery_address = user_info.get("phone") if user_info else None
    else:
        channel = "email"
        delivery_address = user_info.get("email") if user_info else None

    create_and_send_notification(
        user_id=user_id,
        order_id=order_id,
        type="order_status",
        channel=channel,
        delivery_address=delivery_address,
        title=f"訂單 #{order_id} 已出貨",
        message=f"您的包裹已出貨！追蹤碼：{tracking_number}",
    )


def on_vip_reached(order_id, user_id):
    """處理 vip_reached 事件 —— 發送 VIP 恭喜通知。"""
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
#  從原始 services.py 遷移的通知查詢與管理函式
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
    """取得使用者的通知偏好設定，以字典形式回傳。"""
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
    """發送促銷通知 —— 透過注入的 service 取得受眾資訊，不直接查 User 或 Order。"""
    # 取得所有啟用促銷通知的使用者
    prefs_list = NotificationPreference.query.filter_by(notify_on_promotion=True).all()

    if target_audience == "vip":
        # 篩選 VIP 使用者：最近消費超過 5000
        filtered_prefs = []
        for p in prefs_list:
            total = _orders_service.get_recent_order_total(p.user_id)
            if total > 5000:
                filtered_prefs.append(p)
        prefs_list = filtered_prefs
    elif target_audience == "inactive_buyers":
        # 排除近 60 天內有下單的活躍買家
        active_ids = set(_orders_service.get_active_buyer_ids(since_days=60))
        prefs_list = [p for p in prefs_list if p.user_id not in active_ids]
    # target_audience == "all" 時不需額外篩選

    sent_count = 0
    for p in prefs_list:
        # 根據偏好決定頻道
        if p.notify_by_email:
            channel = "email"
        elif p.notify_by_sms:
            channel = "sms"
        else:
            continue

        # 透過 auth_service 取得使用者的聯絡資訊
        user_info = _auth_service.get_user_by_id(p.user_id)
        if not user_info:
            continue

        if channel == "email":
            delivery_address = user_info.get("email")
        else:
            delivery_address = user_info.get("phone")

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
    """通知統計 —— 不直接查詢 User 表，改透過 auth_service 取得使用者名稱。"""
    total = Notification.query.count()
    sent = Notification.query.filter_by(is_sent=True).count()
    unread = Notification.query.filter_by(is_read=False).count()

    # 按類型統計
    by_type = (
        db.session.query(Notification.type, db.func.count(Notification.id))
        .group_by(Notification.type)
        .all()
    )

    # 最活躍的收件者 —— 先查通知數量，再透過 auth_service 解析使用者名稱
    top_user_rows = (
        db.session.query(Notification.user_id, db.func.count(Notification.id))
        .group_by(Notification.user_id)
        .order_by(db.func.count(Notification.id).desc())
        .limit(5)
        .all()
    )

    top_recipients = []
    for uid, count in top_user_rows:
        user_info = _auth_service.get_user_by_id(uid) if _auth_service else None
        username = user_info.get("username", f"user_{uid}") if user_info else f"user_{uid}"
        top_recipients.append({"username": username, "count": count})

    return {
        "total": total,
        "sent": sent,
        "unread": unread,
        "by_type": {t: c for t, c in by_type},
        "top_recipients": top_recipients,
    }
