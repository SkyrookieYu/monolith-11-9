# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 專案概述

這是一個**單體應用拆解教學專案**，示範如何將一個高度耦合的 Flask 電商後端（Auth、Orders、Notifications 三塊業務邏輯混在一起）逐步拆解成三個獨立模組。專案同時保留了原始的耦合版本（根目錄的 `models.py` 和 `services.py`）與拆解後的模組化版本（`src/` 目錄下）。

目前程式碼處於**遷移中期**——三個模組已拆入 `src/auth/`、`src/orders/`、`src/notifications/`，`app.py` 已改為組裝拆解後的模組，但根目錄的舊 `models.py` 和 `services.py` 仍保留作為對照。

## 常用指令

```bash
# 安裝依賴
pip install -r requirements.txt

# 啟動開發伺服器
python app.py                    # 預設 http://localhost:5000

# 填入測試資料（會 drop_all 重建）
python seed.py

# 執行全部測試
python -m pytest tests/ -v

# 執行單一測試檔案
python -m pytest tests/test_auth.py -v

# 執行單一測試類別
python -m pytest tests/test_auth.py::Test註冊使用者 -v

# 執行單一測試函式
python -m pytest tests/test_auth.py::Test註冊使用者::test_註冊成功 -v
```

注意：測試類別和函式名稱使用中文，命令列需要在支援 UTF-8 的終端執行。

## 架構與解耦機制

### 模組間通訊方式

模組之間**不直接 import 對方的程式碼**，而是透過兩種機制溝通：

1. **Event Bus（`events.py`）**— 處理「A 做完某事後觸發 B」的副作用（fire-and-forget）。同步執行，與 request 共用同一個 DB transaction。
   - `publish(event_name, **payload)` 發佈事件
   - `subscribe(event_name, callback)` 訂閱事件
   - 訂閱關係在 `app.py` 的 `create_app()` 中註冊

2. **Service Interface 注入** — 處理「A 需要 B 的資料才能繼續」的查詢。各模組透過 `init_auth_service(service)` / `init_orders_service(service)` 接收其他模組的服務引用，注入關係在 `app.py` 中完成。

### 事件契約

| 事件名稱 | 發佈者 | 訂閱者 | Payload |
|----------|--------|--------|---------|
| `user.registered` | auth | notifications | `user_id, username, email` |
| `user.password_reset` | auth | notifications | `user_id, email, reset_token` |
| `order.created` | orders | notifications | `order_id, user_id, total_amount` |
| `order.status_changed` | orders | notifications | `order_id, user_id, old_status, new_status` |
| `order.cancelled` | orders | notifications | `order_id, user_id, username, total_amount, admin_ids` |
| `order.shipped` | orders | notifications | `order_id, user_id, tracking_number` |
| `order.vip_reached` | orders | notifications | `order_id, user_id` |

### 依賴方向

```
app.py（組裝層）
  ├── auth       ← 無外部依賴
  ├── orders     ← 注入 auth service
  └── notifications ← 注入 auth service + orders service
```

- **auth** 是最基礎的模組，不依賴任何其他模組
- **orders** 透過注入的 `_auth_service` 查詢使用者狀態和權限
- **notifications** 透過注入的 `_auth_service` 和 `_orders_service` 查詢資料，並透過事件處理函式（`on_*` 系列）回應其他模組的事件

### 共用基礎設施

- `database.py` — 單一 `db = SQLAlchemy()` 實例，三個模組共用
- `events.py` — 同步事件匯流排，測試中用 `clear()` 清除訂閱
- `config.py` — Flask 與通知相關設定

### 跨模組資料隔離

- 各模組的 models 只從 `database.py` import `db`，不從其他模組 import model
- 跨模組的 `user_id`、`order_id` 欄位**不使用 ForeignKey**，保持模組獨立性
- 通知偏好從 `User` 表拆出成獨立的 `NotificationPreference` 表，歸 notifications 模組管理
- `Notification` model 有 `delivery_address` 欄位，建立時就存入收件地址，發送時不需再查 User

### 聚合路由

涉及多模組資料的路由放在組裝層處理：
- `GET /api/auth/profile` — 在 `auth/routes.py` 中透過注入的服務組合 auth + orders + notifications 資料
- `GET /api/admin/overview` — 在 `app.py` 中直接呼叫三個模組的服務

## 測試架構

- `tests/conftest.py` 提供共用 fixtures：`app`（in-memory SQLite）、`client`、`db`、`admin_user`、`alice`、`bob`、`carol`、`sample_items`
- fixture 建立使用者時會觸發事件（例如 `alice` fixture 會觸發 `user.registered` → 建立歡迎通知 + NotificationPreference）
- `events.clear()` 在 `app` fixture teardown 時呼叫，避免跨測試的事件訂閱汙染
- 測試直接使用中文命名（類別名和函式名）

## 遷移計畫

完整的遷移計畫在 `docs/migration-plan.md`，分為 Phase 0~4。目前 Phase 0（基礎建設）至 Phase 3（抽取 Orders 模組）已完成。Phase 4（最終清理：移除舊 models.py/services.py、DB migration）尚未執行。

## API 端點

- `POST /api/auth/register` — 註冊
- `POST /api/auth/login` — 登入
- `POST /api/auth/logout` — 登出
- `POST /api/auth/reset-password` — 重設密碼
- `GET /api/auth/profile` — 使用者儀表板（聚合路由）
- `PUT /api/auth/profile` — 更新個人資料
- `POST /api/orders` — 建立訂單
- `GET /api/orders/<id>` — 訂單詳情
- `POST /api/orders/<id>/cancel` — 取消訂單
- `POST /api/orders/<id>/process` — 管理員確認訂單
- `POST /api/orders/<id>/ship` — 管理員出貨
- `GET /api/notifications/` — 通知列表
- `POST /api/notifications/<id>/read` — 標記已讀
- `GET /api/notifications/preferences` — 取得通知偏好
- `PUT /api/notifications/preferences` — 更新通知偏好
- `POST /api/notifications/send-promotion` — 發送促銷通知（管理員）
- `POST /api/notifications/send-pending` — 批次發送未寄出通知（管理員）
- `GET /api/notifications/stats` — 通知統計（管理員）
- `GET /api/admin/overview` — 管理員總覽（聚合路由）
