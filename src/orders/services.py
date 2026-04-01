"""
訂單業務邏輯 —— 從 monolith services.py 拆出。
跨模組依賴透過注入的 _auth_service 與事件系統 (events.publish) 處理，
不再直接 import User 或 Notification。
"""

import json
from datetime import datetime, timedelta, timezone

from database import db
from events import publish

from src.orders.models import Order

# ========================================================================
#  依賴注入：auth 服務
# ========================================================================

_auth_service = None


def init_auth_service(service):
    """注入 auth 服務，供跨模組查詢使用。"""
    global _auth_service
    _auth_service = service


# ========================================================================
#  服務介面函式（供其他模組透過注入呼叫）
# ========================================================================


def get_recent_order_total(user_id, days=30):
    """查詢使用者最近 N 天的消費總額。"""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    total = (
        db.session.query(db.func.sum(Order.total_amount))
        .filter(Order.user_id == user_id, Order.created_at >= cutoff)
        .scalar()
    )
    return total or 0


def get_recent_orders(user_id, limit=5):
    """取得使用者最近的訂單摘要列表。"""
    orders = (
        Order.query.filter_by(user_id=user_id)
        .order_by(Order.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": o.id,
            "status": o.status,
            "total_amount": o.total_amount,
            "created_at": o.created_at.isoformat(),
        }
        for o in orders
    ]


def get_order_stats():
    """訂單統計資料（供管理員總覽使用）。"""
    total = Order.query.count()
    pending = Order.query.filter_by(status="pending").count()
    revenue = (
        db.session.query(db.func.sum(Order.total_amount))
        .filter(Order.status.notin_(["cancelled"]))
        .scalar()
    ) or 0
    return {"total": total, "pending": pending, "revenue": float(revenue)}


def get_active_buyer_ids(since_days=60):
    """取得最近 N 天內有下單的使用者 ID 集合。"""
    cutoff = datetime.now(timezone.utc) - timedelta(days=since_days)
    rows = (
        db.session.query(Order.user_id)
        .filter(Order.created_at >= cutoff)
        .distinct()
        .all()
    )
    return {row[0] for row in rows}


# ========================================================================
#  核心業務函式（從 monolith 遷移並解耦）
# ========================================================================


def create_order(user_id, items, shipping_address):
    """建立訂單 —— 透過注入的 auth_service 檢查使用者狀態，透過事件發送通知。"""
    # 透過注入服務檢查使用者是否有效（取代直接查 User）
    if not _auth_service.check_user_active(user_id):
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
    db.session.commit()

    # 發佈訂單建立事件（取代直接建立 Notification）
    publish("order.created", order_id=order.id, user_id=user_id, total_amount=total)

    # VIP 邏輯：月消費超過 10000 發佈事件，讓 notifications 模組處理
    if get_recent_order_total(user_id) > 10000:
        publish("order.vip_reached", order_id=order.id, user_id=user_id)

    return order, None


def cancel_order(user_id, order_id):
    """取消訂單 —— 透過注入服務檢查權限，透過事件通知管理員。"""
    order = Order.query.get(order_id)

    if not order:
        return False, "訂單不存在"
    if order.user_id != user_id and not _auth_service.check_user_admin(user_id):
        return False, "無權限取消此訂單"
    if order.status in ("shipped", "delivered"):
        return False, "訂單已出貨，無法取消"

    order.update_status("cancelled")

    # 取得使用者名稱，用於事件 payload
    user_info = _auth_service.get_user_by_id(user_id)
    username = user_info["username"] if user_info else "unknown"

    # 發佈取消事件（取代直接建立管理員通知）
    publish(
        "order.cancelled",
        order_id=order.id,
        user_id=order.user_id,
        username=username,
        total_amount=order.total_amount,
        admin_ids=_auth_service.get_admin_user_ids(),
    )

    return True, "訂單已取消"


def get_order_detail(user_id, order_id):
    """取得訂單詳情 —— 移除通知紀錄（那是 notifications 模組的職責）。"""
    order = Order.query.get(order_id)

    if not order:
        return None, "訂單不存在"
    if order.user_id != user_id and not _auth_service.check_user_admin(user_id):
        return None, "無權限查看此訂單"

    # 透過注入服務取得客戶資訊（取代直接查 User）
    customer = _auth_service.get_user_by_id(order.user_id)

    return {
        "id": order.id,
        "status": order.status,
        "items": json.loads(order.items),
        "total_amount": order.total_amount,
        "shipping_address": order.shipping_address,
        "created_at": order.created_at.isoformat(),
        "updated_at": order.updated_at.isoformat(),
        "customer": {
            "username": customer["username"] if customer else "unknown",
            "email": customer["email"] if customer else "",
        },
    }, None


def process_order(order_id):
    """管理員處理訂單 —— 確認訂單並發佈狀態變更事件。"""
    order = Order.query.get(order_id)
    if not order:
        return False, "訂單不存在"
    if order.status != "pending":
        return False, f"訂單狀態為 {order.status}，無法處理"

    order.update_status("confirmed")

    # 發佈狀態變更事件（取代 model 裡直接建通知）
    publish(
        "order.status_changed",
        order_id=order.id,
        user_id=order.user_id,
        old_status="pending",
        new_status="confirmed",
    )

    return True, "訂單已確認"


def ship_order(order_id, tracking_number=None):
    """出貨 —— 更新狀態並發佈出貨事件。"""
    order = Order.query.get(order_id)
    if not order:
        return False, "訂單不存在"
    if order.status != "confirmed":
        return False, f"訂單狀態為 {order.status}，無法出貨"

    order.update_status("shipped")

    # 發佈出貨事件（取代直接建立追蹤碼通知）
    publish(
        "order.shipped",
        order_id=order.id,
        user_id=order.user_id,
        tracking_number=tracking_number or "",
    )

    return True, "訂單已出貨"
