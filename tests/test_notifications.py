"""Tests for the notifications module — event handlers and service layer."""

import pytest

from src.notifications.models import Notification, NotificationPreference
from src.notifications.services import (
    get_notification_stats,
    get_unread_count,
    get_user_notification_prefs,
    get_user_notifications,
    mark_notification_read,
    send_promotion_notification,
    update_notification_prefs,
)
from src.orders.services import cancel_order, create_order


# ========================================================================
#  Event handler integration tests
# ========================================================================


class TestOnUserRegistered:
    """on_user_registered fires when register_user is called via fixtures."""

    def test_welcome_notification_created(self, app, alice):
        notifs = Notification.query.filter_by(user_id=alice.id, type="welcome").all()
        assert len(notifs) == 1
        assert notifs[0].channel == "email"
        assert notifs[0].is_sent is True
        assert notifs[0].delivery_address == "alice@example.com"

    def test_default_prefs_created(self, app, alice):
        prefs = NotificationPreference.query.filter_by(user_id=alice.id).first()
        assert prefs is not None
        assert prefs.notify_by_email is True
        assert prefs.notify_by_sms is False
        assert prefs.notify_on_promotion is True


class TestOnOrderCreated:
    """on_order_created fires when create_order is called."""

    def test_order_notification_created(self, app, alice, sample_items):
        order, err = create_order(alice.id, sample_items, "台北市信義區")
        assert err is None

        notifs = Notification.query.filter_by(
            user_id=alice.id, type="order_status", order_id=order.id
        ).all()
        assert len(notifs) == 1
        assert f"#{order.id}" in notifs[0].title
        assert notifs[0].is_sent is True
        assert notifs[0].delivery_address == "alice@example.com"

    def test_carol_gets_sms_channel(self, app, carol, sample_items):
        order, _ = create_order(carol.id, sample_items, "高雄市")
        notif = Notification.query.filter_by(
            user_id=carol.id, type="order_status", order_id=order.id
        ).first()
        assert notif is not None
        assert notif.channel == "sms"
        assert notif.delivery_address == "0933333333"


class TestOnOrderCancelled:
    """on_order_cancelled fires when cancel_order is called."""

    def test_owner_and_admins_notified(self, app, admin_user, alice, sample_items):
        order, _ = create_order(alice.id, sample_items, "台北市")
        ok, _ = cancel_order(alice.id, order.id)
        assert ok

        # Owner gets a cancellation notification
        owner_notifs = Notification.query.filter_by(
            user_id=alice.id, type="order_status", order_id=order.id
        ).all()
        cancel_notifs = [n for n in owner_notifs if "取消" in n.title]
        assert len(cancel_notifs) == 1

        # Admin gets a cancellation notification
        admin_notifs = Notification.query.filter_by(
            user_id=admin_user.id, type="order_status", order_id=order.id
        ).all()
        assert len(admin_notifs) >= 1
        assert any("取消" in n.title for n in admin_notifs)
        assert admin_notifs[0].delivery_address == "admin@shop.example.com"


# ========================================================================
#  Service layer tests
# ========================================================================


class TestGetUserNotifications:
    def test_returns_notifications(self, app, alice):
        notifs = get_user_notifications(alice.id)
        assert len(notifs) >= 1  # at least the welcome notification

    def test_unread_only_filter(self, app, alice):
        all_notifs = get_user_notifications(alice.id)
        assert len(all_notifs) >= 1

        # Mark the first one as read
        mark_notification_read(alice.id, all_notifs[0].id)

        unread = get_user_notifications(alice.id, unread_only=True)
        assert len(unread) == len(all_notifs) - 1


class TestMarkNotificationRead:
    def test_marks_as_read(self, app, alice):
        notif = get_user_notifications(alice.id)[0]
        assert notif.is_read is False

        result = mark_notification_read(alice.id, notif.id)
        assert result is True
        assert notif.is_read is True

    def test_cannot_mark_other_users_notification(self, app, alice, bob):
        alice_notif = get_user_notifications(alice.id)[0]
        result = mark_notification_read(bob.id, alice_notif.id)
        assert result is False
        assert alice_notif.is_read is False


class TestGetUnreadCount:
    def test_correct_count(self, app, alice, sample_items):
        # alice already has 1 welcome notification (unread)
        initial = get_unread_count(alice.id)
        assert initial >= 1

        create_order(alice.id, sample_items, "台北市")
        assert get_unread_count(alice.id) == initial + 1

        # Mark one as read, count drops
        notif = get_user_notifications(alice.id)[0]
        mark_notification_read(alice.id, notif.id)
        assert get_unread_count(alice.id) == initial


class TestNotificationPrefs:
    def test_get_prefs(self, app, alice):
        prefs = get_user_notification_prefs(alice.id)
        assert prefs["user_id"] == alice.id
        assert prefs["notify_by_email"] is True

    def test_update_prefs(self, app, alice):
        update_notification_prefs(alice.id, notify_by_sms=True, notify_on_promotion=False)
        prefs = get_user_notification_prefs(alice.id)
        assert prefs["notify_by_sms"] is True
        assert prefs["notify_on_promotion"] is False
        # Unchanged fields stay the same
        assert prefs["notify_by_email"] is True

    def test_carol_sms_prefs(self, app, carol):
        prefs = get_user_notification_prefs(carol.id)
        assert prefs["notify_by_sms"] is True
        assert prefs["notify_by_email"] is False


class TestSendPromotionNotification:
    def test_all_audience(self, app, alice, bob):
        count = send_promotion_notification("春季特賣", "全館八折", target_audience="all")
        # alice and bob both have notify_on_promotion=True by default
        assert count >= 2

        for user in (alice, bob):
            notif = Notification.query.filter_by(
                user_id=user.id, type="promotion"
            ).first()
            assert notif is not None
            assert notif.title == "春季特賣"

    def test_respects_promotion_pref_off(self, app, alice, bob):
        update_notification_prefs(bob.id, notify_on_promotion=False)
        count = send_promotion_notification("限時優惠", "今天限定", target_audience="all")
        # bob opted out, should not receive
        bob_notif = Notification.query.filter_by(
            user_id=bob.id, type="promotion"
        ).first()
        assert bob_notif is None

    def test_carol_gets_sms_promotion(self, app, carol):
        send_promotion_notification("SMS特賣", "手機專屬優惠", target_audience="all")
        notif = Notification.query.filter_by(user_id=carol.id, type="promotion").first()
        assert notif is not None
        assert notif.channel == "sms"
        assert notif.delivery_address == "0933333333"


class TestGetNotificationStats:
    def test_returns_correct_counts(self, app, alice, bob, sample_items):
        # alice and bob each have a welcome notification from fixture
        create_order(alice.id, sample_items, "台北市")

        stats = get_notification_stats()
        assert stats["total"] >= 3  # 2 welcome + 1 order_status
        assert stats["sent"] == stats["total"]  # all are sent
        assert stats["unread"] == stats["total"]  # none read yet
        assert "welcome" in stats["by_type"]
        assert "order_status" in stats["by_type"]
        assert len(stats["top_recipients"]) >= 1
        # alice has the most notifications (welcome + order_status)
        assert stats["top_recipients"][0]["username"] in ("alice", "bob")
