"""
填入測試資料，方便手動測試拆解後的模組。
執行方式：python seed.py
"""

from app import create_app
from database import db
from src.auth.services import register_user
from src.notifications.services import (
    send_promotion_notification,
    update_notification_prefs,
)
from src.orders.services import create_order

app = create_app()

with app.app_context():
    db.drop_all()
    db.create_all()
    print("資料表已重建。\n")

    # 建立使用者（register_user 會透過事件觸發歡迎通知 + 建立通知偏好）
    admin, _ = register_user("admin", "admin@shop.example.com", "admin123", phone="0912345678")
    # 手動設為管理員
    from src.auth.models import User
    admin_user = User.query.get(admin.id)
    admin_user.is_admin = True
    db.session.commit()
    print(f"[Admin] {admin.username} (id={admin.id})")

    alice, _ = register_user("alice", "alice@example.com", "alice123", phone="0922222222")
    bob, _ = register_user("bob", "bob@example.com", "bob123")
    carol, _ = register_user("carol", "carol@example.com", "carol123", phone="0933333333")

    # carol 偏好 sms（透過 notifications 模組的服務更新）
    update_notification_prefs(carol.id, notify_by_sms=True, notify_by_email=False)
    print(f"[User]  alice (id={alice.id}), bob (id={bob.id}), carol (id={carol.id})\n")

    # 建立訂單（create_order 會透過事件觸發訂單通知）
    items_1 = [{"name": "機械鍵盤", "price": 2500, "quantity": 1}, {"name": "滑鼠墊", "price": 300, "quantity": 2}]
    items_2 = [{"name": "螢幕", "price": 8000, "quantity": 1}]
    items_3 = [{"name": "耳機", "price": 1500, "quantity": 1}]

    o1, _ = create_order(alice.id, items_1, "台北市信義區信義路五段 7 號")
    o2, _ = create_order(alice.id, items_2, "台北市信義區信義路五段 7 號")
    o3, _ = create_order(bob.id, items_3, "新北市板橋區中山路一段 1 號")
    print(f"[Order] #{o1.id} (alice), #{o2.id} (alice), #{o3.id} (bob)\n")

    # 發送促銷通知
    count = send_promotion_notification("春季大促銷！", "全館 85 折，限時三天！", target_audience="all")
    print(f"[Promo] 已發送 {count} 則促銷通知\n")

    print("Seed 完成！")
