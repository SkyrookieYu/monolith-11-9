"""Orders module tests — service layer."""

import pytest

from src.orders.models import Order
from src.orders.services import (
    cancel_order,
    create_order,
    get_active_buyer_ids,
    get_order_detail,
    get_order_stats,
    get_recent_order_total,
    get_recent_orders,
    process_order,
    ship_order,
)
from src.notifications.models import Notification


# ── create_order ──────────────────────────────────────────────────────


class TestCreateOrder:
    def test_success(self, app, alice, sample_items):
        order, err = create_order(alice.id, sample_items, "台北市信義區")
        assert err is None
        assert order is not None
        assert order.total_amount == 3100  # 2500*1 + 300*2
        assert order.status == "pending"

    def test_creates_notification(self, app, alice, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市信義區")
        notif = Notification.query.filter_by(order_id=order.id, user_id=alice.id).first()
        assert notif is not None
        assert "已建立" in notif.title

    def test_inactive_user_fails(self, app, alice, sample_items, db):
        from src.auth.models import User

        u = User.query.get(alice.id)
        u.is_active = False
        db.session.commit()

        order, err = create_order(alice.id, sample_items, "台北市")
        assert order is None
        assert "停用" in err

    def test_vip_event_fires(self, app, alice, sample_items):
        """When cumulative total > 10000, a VIP notification is created."""
        expensive = [{"name": "高級鍵盤", "price": 11000, "quantity": 1}]
        order, _ = create_order(alice.id, expensive, "台北市")
        vip_notif = Notification.query.filter_by(
            user_id=alice.id, type="promotion"
        ).first()
        assert vip_notif is not None
        assert "VIP" in vip_notif.title

    def test_no_vip_below_threshold(self, app, alice, sample_items):
        create_order(alice.id, sample_items, "台北市")  # total=3100
        vip_notif = Notification.query.filter_by(
            user_id=alice.id, type="promotion"
        ).first()
        assert vip_notif is None


# ── cancel_order ──────────────────────────────────────────────────────


class TestCancelOrder:
    def test_owner_cancels(self, app, alice, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        ok, msg = cancel_order(alice.id, order.id)
        assert ok is True
        assert Order.query.get(order.id).status == "cancelled"

    def test_non_owner_fails(self, app, alice, bob, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        ok, msg = cancel_order(bob.id, order.id)
        assert ok is False
        assert "無權限" in msg

    def test_admin_can_cancel(self, app, alice, admin_user, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        ok, msg = cancel_order(admin_user.id, order.id)
        assert ok is True
        assert Order.query.get(order.id).status == "cancelled"

    def test_cannot_cancel_shipped(self, app, alice, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        order.update_status("confirmed")
        order.update_status("shipped")
        ok, msg = cancel_order(alice.id, order.id)
        assert ok is False
        assert "已出貨" in msg

    def test_publishes_cancelled_event(self, app, alice, admin_user, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        cancel_order(alice.id, order.id)
        # The event handler notifies both the owner and all admins
        cancel_notifs = Notification.query.filter_by(
            order_id=order.id, type="order_status"
        ).all()
        cancel_msgs = [n for n in cancel_notifs if "取消" in n.title]
        assert len(cancel_msgs) >= 1


# ── get_order_detail ──────────────────────────────────────────────────


class TestGetOrderDetail:
    def test_owner_sees_detail(self, app, alice, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        detail, err = get_order_detail(alice.id, order.id)
        assert err is None
        assert detail["id"] == order.id
        assert detail["total_amount"] == 3100
        assert detail["customer"]["username"] == "alice"

    def test_non_owner_gets_error(self, app, alice, bob, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        detail, err = get_order_detail(bob.id, order.id)
        assert detail is None
        assert "無權限" in err

    def test_admin_sees_detail(self, app, alice, admin_user, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        detail, err = get_order_detail(admin_user.id, order.id)
        assert err is None
        assert detail["customer"]["username"] == "alice"


# ── process_order ─────────────────────────────────────────────────────


class TestProcessOrder:
    def test_pending_to_confirmed(self, app, alice, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        ok, msg = process_order(order.id)
        assert ok is True
        assert Order.query.get(order.id).status == "confirmed"

    def test_cannot_process_non_pending(self, app, alice, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        process_order(order.id)  # now confirmed
        ok, msg = process_order(order.id)
        assert ok is False
        assert "confirmed" in msg


# ── ship_order ────────────────────────────────────────────────────────


class TestShipOrder:
    def test_confirmed_to_shipped(self, app, alice, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        process_order(order.id)
        ok, msg = ship_order(order.id, tracking_number="TW123456")
        assert ok is True
        assert Order.query.get(order.id).status == "shipped"

    def test_cannot_ship_non_confirmed(self, app, alice, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        ok, msg = ship_order(order.id)
        assert ok is False
        assert "pending" in msg


# ── get_recent_order_total ────────────────────────────────────────────


class TestGetRecentOrderTotal:
    def test_correct_sum(self, app, alice, sample_items):
        create_order(alice.id, sample_items, "台北市")
        create_order(alice.id, sample_items, "台北市")
        total = get_recent_order_total(alice.id)
        assert total == 6200  # 3100 * 2

    def test_zero_for_no_orders(self, app, alice):
        assert get_recent_order_total(alice.id) == 0


# ── get_recent_orders ─────────────────────────────────────────────────


class TestGetRecentOrders:
    def test_returns_correct_list(self, app, alice, sample_items):
        create_order(alice.id, sample_items, "台北市")
        create_order(alice.id, sample_items, "新北市")
        orders = get_recent_orders(alice.id)
        assert len(orders) == 2
        assert all("id" in o and "status" in o for o in orders)

    def test_respects_limit(self, app, alice, sample_items):
        for _ in range(5):
            create_order(alice.id, sample_items, "台北市")
        orders = get_recent_orders(alice.id, limit=3)
        assert len(orders) == 3


# ── get_order_stats ───────────────────────────────────────────────────


class TestGetOrderStats:
    def test_correct_stats(self, app, alice, bob, sample_items):
        create_order(alice.id, sample_items, "台北市")
        create_order(bob.id, sample_items, "新北市")
        o3, _ = create_order(alice.id, sample_items, "高雄市")
        cancel_order(alice.id, o3.id)

        stats = get_order_stats()
        assert stats["total"] == 3
        assert stats["pending"] == 2
        assert stats["revenue"] == 6200  # only non-cancelled: 3100 * 2


# ── get_active_buyer_ids ──────────────────────────────────────────────


class TestGetActiveBuyerIds:
    def test_returns_user_ids(self, app, alice, bob, sample_items):
        create_order(alice.id, sample_items, "台北市")
        create_order(bob.id, sample_items, "新北市")
        ids = get_active_buyer_ids()
        assert alice.id in ids
        assert bob.id in ids

    def test_empty_when_no_orders(self, app, alice):
        assert get_active_buyer_ids() == set()
