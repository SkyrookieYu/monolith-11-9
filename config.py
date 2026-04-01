import os


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-prod")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///monolith.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # 通知設定（全域共用）
    SMTP_HOST = "smtp.example.com"
    SMTP_PORT = 587
    SMS_API_KEY = "fake-sms-key"
    NOTIFICATION_FROM_EMAIL = "noreply@shop.example.com"
