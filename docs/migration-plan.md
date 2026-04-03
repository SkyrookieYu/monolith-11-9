# Monolith 拆解遷移計畫

## Context

目前的單體應用將 Auth（使用者管理）、Orders（訂單處理）、Notifications（通知發送）三塊邏輯全部耦合在一起。六條雙向依賴形成循環，任何一處修改都會牽動其他兩塊。本計畫目標是將它們拆成三個獨立模組，透過明確的介面溝通。

---

## 一、目標目錄結構

```
project/
├── app.py                    # 主入口：組裝三個模組、註冊事件、注入依賴
├── config.py                 # 共用基礎設定
├── database.py               # 共用 db 實例（從 models.py 抽出）
├── events.py                 # 事件匯流排（解耦核心機制）
├── requirements.txt
├── seed.py
│
├── auth/
│   ├── __init__.py
│   ├── models.py             # User model（僅 auth 相關欄位）
│   ├── services.py           # 認證與使用者管理邏輯
│   └── routes.py             # /api/auth/* Blueprint
│
├── orders/
│   ├── __init__.py
│   ├── models.py             # Order model
│   ├── services.py           # 訂單業務邏輯
│   └── routes.py             # /api/orders/* Blueprint
│
└── notifications/
    ├── __init__.py
    ├── models.py             # Notification + NotificationPreference model
    ├── services.py           # 通知業務邏輯
    └── routes.py             # /api/notifications/* Blueprint
```

---

## 二、解耦策略

採用 **Event Bus + Service Interface 注入** 的混合方案：

- **Event Bus**：處理「A 做完某事後觸發 B」的副作用。例如註冊完成後發歡迎通知。
- **Service Interface 注入**：處理「A 需要 B 的資料才能繼續」的查詢。例如建單時檢查使用者是否活躍。

兩者搭配，可以完全打斷循環依賴，且不需要引入 HTTP 呼叫或訊息佇列的複雜度。

### 2.1 Event Bus 設計

```python
# events.py

_listeners = {}

def subscribe(event_name, callback):
    _listeners.setdefault(event_name, []).append(callback)

def publish(event_name, **payload):
    for callback in _listeners.get(event_name, []):
        callback(**payload)

def clear():
    _listeners.clear()
```

同步執行，與 request 共用同一個 DB transaction。簡單可靠，適合學習階段。

### 2.2 事件契約

| 事件名稱 | 發佈者 | 訂閱者 | Payload |
|----------|--------|--------|---------|
| `user.registered` | auth | notifications | `{user_id, username, email}` |
| `user.password_reset` | auth | notifications | `{user_id, email, reset_token}` |
| `order.created` | orders | notifications | `{order_id, user_id, total_amount}` |
| `order.status_changed` | orders | notifications | `{order_id, user_id, old_status, new_status}` |
| `order.shipped` | orders | notifications | `{order_id, user_id, tracking_number}` |
| `order.cancelled` | orders | notifications | `{order_id, user_id, username, total_amount, admin_ids}` |

### 2.3 Service Interface 定義

**auth 模組對外提供：**

```python
def get_user_by_id(user_id: int) -> dict | None
    # 回傳 {id, username, email, phone, is_active, is_admin}

def check_user_active(user_id: int) -> bool

def check_user_admin(user_id: int) -> bool

def get_admin_user_ids() -> list[int]

def get_user_count() -> dict
    # 回傳 {total, active}
```

**orders 模組對外提供：**

```python
def get_recent_order_total(user_id: int, days: int = 30) -> float

def get_recent_orders(user_id: int, limit: int = 5) -> list[dict]

def get_order_stats() -> dict
    # 回傳 {total, pending, revenue}

def get_active_buyer_ids(since_days: int = 60) -> set[int]
```

**notifications 模組對外提供：**

```python
def get_unread_count(user_id: int) -> int

def get_user_notification_prefs(user_id: int) -> dict
    # 回傳 {notify_by_email, notify_by_sms, notify_on_order_status, notify_on_promotion}

def get_notification_stats() -> dict
```

---

## 三、六個耦合點的拆解方式

### 耦合 1：Auth → Notifications

**現狀**：`register_user()` (services.py:19) 和 `reset_password()` (services.py:60) 直接建立 Notification 物件並呼叫 `send()`。

**解法**：改為發佈事件。

```python
# auth/services.py — register_user() 結尾
events.publish("user.registered", user_id=user.id, username=username, email=email)

# notifications/services.py — 事件處理
def on_user_registered(user_id, username, email):
    create_and_send_notification(
        user_id=user_id, type="welcome", channel="email",
        title="歡迎加入！",
        message=f"嗨 {username}，歡迎來到我們的商店！",
        delivery_address=email,
    )
```

### 耦合 2：Auth → Orders

**現狀**：`User.recent_order_total()` (models.py:39) 直接查詢 Order 表。

**解法**：移除此方法。需要此資料的地方改為在路由層分別呼叫 auth 和 orders 的服務後組合。

### 耦合 3：Orders → Auth

**現狀**：`create_order()` (services.py:166) 查 `user.is_active`，`cancel_order()` (services.py:210) 查 `user.is_admin`。

**解法**：透過注入的 auth service interface 查詢。

```python
# orders/services.py
_auth_service = None

def init_auth_service(service):
    global _auth_service
    _auth_service = service

def create_order(user_id, items, shipping_address):
    if not _auth_service.check_user_active(user_id):
        return None, "帳號已停用，無法下單"
    ...
```

### 耦合 4：Orders → Notifications

**現狀**：`Order.update_status()` (models.py:72) 在 model 層直接建立 Notification 並讀取 User 偏好。這是最嚴重的耦合點。

**解法**：
- `Order.update_status()` 簡化為純粹的狀態更新（只改 status + updated_at）
- service 層在狀態更新後發佈 `order.status_changed` 事件
- notifications 模組訂閱事件，自行查偏好、建通知

### 耦合 5：Notifications → Auth

**現狀**：`Notification.send()` (models.py:112) 直接查 User 取得 email/phone。

**解法**：
- 發送邏輯從 model 層移到 notifications service 層
- Notification model 新增 `delivery_address` 欄位，建立通知時就存入收件地址
- 通知變成自包含的記錄，發送時不需再查 User

### 耦合 6：Notifications → Orders

**現狀**：`send_promotion_notification()` (services.py:345) 用 `recent_order_total()` 篩 VIP 受眾。

**解法**：透過注入的 orders service interface 查詢。

```python
# notifications/services.py
_orders_service = None

def init_orders_service(service):
    global _orders_service
    _orders_service = service

def send_promotion_notification(title, message, target_audience="all"):
    if target_audience == "vip":
        users = _auth_service.get_active_users_with_prefs()
        users = [u for u in users
                 if _orders_service.get_recent_order_total(u["id"]) > 5000]
    ...
```

---

## 四、共用資料處理

### 4.1 通知偏好欄位

**現狀**：`notify_by_email`、`notify_by_sms`、`notify_on_order_status`、`notify_on_promotion` 四個欄位放在 User 表。

**目標**：建立獨立的 `NotificationPreference` 表，歸 notifications 模組管理。

```python
# notifications/models.py
class NotificationPreference(db.Model):
    __tablename__ = "notification_preferences"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, unique=True, nullable=False)  # 不用 ForeignKey
    notify_by_email = db.Column(db.Boolean, default=True)
    notify_by_sms = db.Column(db.Boolean, default=False)
    notify_on_order_status = db.Column(db.Boolean, default=True)
    notify_on_promotion = db.Column(db.Boolean, default=True)
```

`user_id` 不使用 ForeignKey，以保持模組獨立性。

### 4.2 共用 db 實例

三個模組共用同一個 SQLAlchemy `db` 實例，放在獨立的 `database.py`。各模組的 models.py 只從 `database.py` import db，不從其他模組 import。

### 4.3 跨模組聚合查詢

`get_user_dashboard()` 和 `admin_overview()` 涉及三個模組的資料。拆解後放在路由層，分別呼叫各模組的服務再組合：

```python
# app.py 或 auth/routes.py 中的聚合路由
@app.route("/api/auth/profile")
def get_profile():
    user_info = auth_svc.get_user_info(current_user.id)
    recent_orders = order_svc.get_recent_orders(current_user.id, limit=5)
    unread = notif_svc.get_user_notifications(current_user.id, unread_only=True, limit=10)
    spending = order_svc.get_recent_order_total(current_user.id)
    return jsonify({
        "user": {**user_info, "monthly_spending": spending},
        "recent_orders": recent_orders,
        "unread_notifications": unread,
        "unread_count": notif_svc.get_unread_count(current_user.id),
    })
```

---

## 五、分階段遷移步驟

### Phase 0：基礎建設

**目標**：建立解耦基礎設施與測試框架，不改變任何現有行為。

**步驟**：
1. 建立 `database.py`，將 `db = SQLAlchemy()` 從 `models.py` 移出
2. `models.py` 改為 `from database import db`
3. 建立 `events.py`（事件匯流排）
4. 建立 `auth/`、`orders/`、`notifications/` 目錄，各放空的 `__init__.py`
5. 建立 `tests/conftest.py`（共用 fixtures：app、client、db、預設使用者）
6. 確認 `python seed.py` 正常執行、所有 API 行為不變

### Phase 1：抽取 Notifications 模組

**為什麼先抽 Notifications？** 它是依賴鏈的葉子節點——被其他模組呼叫來發送通知，但核心功能不需要反向控制 auth 或 orders。先抽出它，auth 和 orders 就能立刻改用事件觸發通知，一次切斷最多耦合路徑。

**步驟**：

1. 建立 `notifications/models.py`
   - 搬移 `Notification` class，移除 ForeignKey
   - 新增 `delivery_address` 欄位
   - 建立 `NotificationPreference` model（新表）
   - `send()` 邏輯移到 service 層

2. 建立 `notifications/services.py`
   - 搬移：`get_user_notifications()`、`mark_notification_read()`、`send_pending_notifications()`、`get_notification_stats()`、`send_promotion_notification()`
   - 新增：`create_and_send_notification()` 統一入口
   - 新增：事件處理函式 `on_user_registered()`、`on_order_created()`、`on_order_status_changed()` 等
   - 新增：`init_auth_service()`、`init_orders_service()` 注入點

3. 建立 `notifications/routes.py`（Blueprint）

4. 修改原始 `services.py`
   - `register_user()` 和 `reset_password()` 改為 `events.publish()`
   - `create_order()`、`cancel_order()`、`ship_order()` 改為 `events.publish()`
   - `Order.update_status()` 移除通知建立邏輯

5. 修改 `app.py`：註冊 Blueprint + 事件訂閱

6. 撰寫 `tests/test_notifications.py`
   - 事件處理：歡迎通知、訂單通知、取消通知
   - 通知偏好：get/update、SMS/Email 管道切換
   - 促銷發送：all/vip/inactive 受眾

**驗證**：
- `python seed.py` 正常，通知仍然建立並「發送」
- `python -m pytest tests/test_notifications.py -v` 全部通過

### Phase 2：抽取 Auth 模組

**為什麼第二個抽 Auth？** Auth 是最基礎的模組，orders 依賴它做權限檢查。先穩定 auth 的介面，orders 就能透過乾淨的介面呼叫。

**步驟**：

1. 建立 `auth/models.py`
   - 搬移 `User` class
   - 移除 `recent_order_total()`（Order 邏輯不屬於 User）
   - 移除 `unread_notification_count()`（Phase 1 已處理）
   - 移除 `orders` 和 `notifications` relationship
   - 移除四個通知偏好欄位（資料已遷到 NotificationPreference）

2. 建立 `auth/services.py`
   - 搬移：`register_user()`、`login_user()`、`reset_password()`、`update_user_profile()`
   - `register_user()` 只保留使用者建立 + 發事件
   - `update_user_profile()` 移除通知偏好更新（改由 notifications API）
   - 新增對外介面：`get_user_by_id()`、`check_user_active()`、`check_user_admin()` 等

3. 建立 `auth/routes.py`（Blueprint）
   - `GET /api/auth/profile` 變成聚合路由

4. 修改 `app.py`：註冊 Blueprint + 注入 auth service 到其他模組

5. 撰寫 `tests/test_auth.py`
   - Service 層：註冊/登入/重設密碼、profile CRUD、service interface（get_user_by_id 等）
   - 路由層：register/login/reset-password API 端點

**驗證**：
- `python -m pytest tests/test_auth.py -v` 全部通過
- 完整的註冊 / 登入 / 登出流程

### Phase 3：抽取 Orders 模組

**步驟**：

1. 建立 `orders/models.py`
   - 搬移 `Order` class
   - `update_status()` 簡化為純狀態更新
   - 移除 ForeignKey、backref、relationship

2. 建立 `orders/services.py`
   - 搬移所有訂單函式
   - 權限檢查改用 `_auth_service`
   - 狀態變更後發佈事件
   - 新增對外介面：`get_recent_order_total()`、`get_order_stats()` 等
   - `init_auth_service()` 注入點

3. 建立 `orders/routes.py`（Blueprint）

4. 刪除原始 `models.py` 和 `services.py`（所有內容已搬移）

5. `admin_overview` 移到 `app.py` 作為聚合路由

6. 撰寫 `tests/test_orders.py`
   - 訂單生命週期：建立→確認→出貨、取消權限、VIP 事件
   - Service interface：get_recent_order_total、get_order_stats 等

**驗證**：
- `python -m pytest tests/ -v` 全部通過（三個模組的測試一起跑）
- 完整訂單生命週期：建立 → 確認 → 出貨 → 送達
- VIP 通知（月消費 > $10,000）

### Phase 4：最終清理

**步驟**：

1. 資料庫 migration：確認 NotificationPreference 資料完整，移除 User 表舊欄位
2. `config.py`：通知設定加上 `NOTIFICATION_` prefix 或移到 notifications 模組
3. 更新 `seed.py`：import 各模組的服務函式
4. 最終檢查：
   - 沒有任何跨模組的直接 model import
   - 所有溝通只透過 events.py 和注入的 service interface
   - `python seed.py` 完整通過
   - `python -m pytest tests/ -v` 全部通過

---

## 六、最終 app.py 組裝示意

```python
# app.py
from flask import Flask, jsonify
from flask_login import LoginManager, current_user
from config import Config
from database import db
from events import subscribe

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)

    login_manager = LoginManager()
    login_manager.init_app(app)

    from auth.models import User

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

    # 匯入各模組服務
    from auth import services as auth_svc
    from orders import services as order_svc
    from notifications import services as notif_svc

    # 注入跨模組依賴
    order_svc.init_auth_service(auth_svc)
    notif_svc.init_auth_service(auth_svc)
    notif_svc.init_orders_service(order_svc)

    # 註冊事件
    subscribe("user.registered", notif_svc.on_user_registered)
    subscribe("user.password_reset", notif_svc.on_password_reset)
    subscribe("order.created", notif_svc.on_order_created)
    subscribe("order.status_changed", notif_svc.on_order_status_changed)
    subscribe("order.cancelled", notif_svc.on_order_cancelled)
    subscribe("order.shipped", notif_svc.on_order_shipped)

    # 註冊 Blueprints
    from auth.routes import auth_bp
    from orders.routes import orders_bp
    from notifications.routes import notifications_bp

    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(orders_bp, url_prefix="/api/orders")
    app.register_blueprint(notifications_bp, url_prefix="/api/notifications")

    # 聚合路由
    @app.route("/api/admin/overview")
    def admin_overview():
        if not current_user.is_admin:
            return jsonify({"error": "需要管理員權限"}), 403
        return jsonify({
            "users": auth_svc.get_user_count(),
            "orders": order_svc.get_order_stats(),
            "notifications": notif_svc.get_notification_stats(),
        })

    with app.app_context():
        db.create_all()

    return app

if __name__ == "__main__":
    app = create_app()
    app.run(debug=True, port=5000)
```

---

## 七、注意事項

1. **Transaction 一致性**：Event Bus 是同步的，所有操作在同一個 DB transaction 內。通知建立失敗會導致訂單建立也 rollback。學習階段可接受，真正微服務需處理 eventual consistency。

2. **每階段都要驗證**：完成一個 Phase 就跑一次 `python seed.py` + 手動測 API。出問題只需回退該階段。

3. **ForeignKey 的取捨**：跨模組移除 ForeignKey 會失去 DB 層的 referential integrity，但換來模組獨立性。學習階段合理。

4. **不要跳階段**：Phase 0 → 1 → 2 → 3 → 4 順序執行，每個 Phase 的產出是下一個 Phase 的前提。
