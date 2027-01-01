import os
from urllib.parse import urlparse
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _parse_database_url():
    db_url = (os.getenv("DATABASE_URL") or os.getenv("MYSQL_URL") or "").strip()
    if not db_url:
        return {}
    parsed = urlparse(db_url)
    return {
        "host": parsed.hostname or "127.0.0.1",
        "port": parsed.port or 3306,
        "user": parsed.username or "root",
        "password": parsed.password or "",
        "db": parsed.path.lstrip("/") or "eyis27",
    }


_url_cfg = _parse_database_url()


class Config:
    SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "ice26-vhnsn-it-symposium-secret-key")
    MAX_SINGLE_FILE_BYTES = 15 * 1024 * 1024  # 15 MB per file
    MAX_CONTENT_LENGTH = 32 * 1024 * 1024  # 32 MB max total request payload

    UPLOAD_ROOT = os.getenv("UPLOAD_ROOT") or os.path.join(BASE_DIR, "uploads")
    BACKUP_FOLDER = os.getenv("BACKUP_FOLDER") or os.path.join(BASE_DIR, "backups")
    AUTO_BACKUP_INTERVAL_SECONDS = int(os.getenv("AUTO_BACKUP_INTERVAL_SECONDS", "43200"))  # 12 hours
    BACKUP_RETENTION_SECONDS = int(os.getenv("BACKUP_RETENTION_SECONDS", "86400"))  # 1 day (24 hours)
    RECEIPT_UPLOAD_FOLDER = os.path.join(UPLOAD_ROOT, "receipts")
    PPT_UPLOAD_FOLDER = os.path.join(UPLOAD_ROOT, "ppts")
    QR_UPLOAD_FOLDER = os.path.join(UPLOAD_ROOT, "qr")
    MUSIC_UPLOAD_FOLDER = os.path.join(UPLOAD_ROOT, "music")
    SIGNATURE_UPLOAD_FOLDER = os.path.join(UPLOAD_ROOT, "signatures")
    PAYMENT_QR_PATH = os.path.join(QR_UPLOAD_FOLDER, "payment_qr.png")
    HOD_SIGNATURE_PATH = os.path.join(SIGNATURE_UPLOAD_FOLDER, "hod_signature.png")
    PRINCIPAL_SIGNATURE_PATH = os.path.join(SIGNATURE_UPLOAD_FOLDER, "principal_signature.png")

    ALLOWED_PPT_EXTENSIONS = {"ppt", "pptx"}
    ALLOWED_RECEIPT_EXTENSIONS = {"png", "jpg", "jpeg", "pdf"}
    ALLOWED_QR_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
    ALLOWED_SIGNATURE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
    ALLOWED_AUDIO_EXTENSIONS = {"mp3", "wav", "ogg", "m4a", "aac", "webm"}

    ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "eyis27")
    ADMIN_SECRET_CODE = os.getenv("ADMIN_SECRET_CODE", "itdepteyis")
    OWNER_ADMIN_NAME = os.getenv("OWNER_ADMIN_NAME", "Sundar").strip().strip("\"'") or "Sundar"
    OWNER_DEVICE_TOKEN = os.getenv("OWNER_DEVICE_TOKEN", "").strip().strip("\"'")

    MYSQL_HOST = _url_cfg.get("host") or os.getenv("MYSQL_HOST") or os.getenv("MYSQLHOST") or "127.0.0.1"
    MYSQL_PORT = int(_url_cfg.get("port") or os.getenv("MYSQL_PORT") or os.getenv("MYSQLPORT") or "3306")
    MYSQL_USER = _url_cfg.get("user") or os.getenv("MYSQL_USER") or os.getenv("MYSQLUSER") or "root"
    MYSQL_PASSWORD = (
        _url_cfg["password"]
        if "password" in _url_cfg
        else (os.getenv("MYSQL_PASSWORD") if os.getenv("MYSQL_PASSWORD") is not None else os.getenv("MYSQLPASSWORD", ""))
    )
    MYSQL_DB = _url_cfg.get("db") or os.getenv("MYSQL_DB") or os.getenv("MYSQLDATABASE") or "eyis27"
    MYSQL_SSL_CA = os.getenv("MYSQL_SSL_CA", "").strip()
    MYSQL_USE_SSL = os.getenv("MYSQL_USE_SSL", "false").lower() == "true"
    MYSQL_SSL_DISABLED = os.getenv("MYSQL_SSL_DISABLED", "false").lower() == "true"

    SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "true").lower() == "true"
    SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM_NAME = os.getenv(
        "SMTP_FROM_NAME",
        "EYIS-2k'27 - Department of Information Technology, Virudhunagar Hindu Nadars' Senthikumara Nadar College",
    )

    MAIL_TRANSPORT = os.getenv("MAIL_TRANSPORT", "smtp").strip().lower()
    MAIL_API_KEY = (
        os.getenv("MAIL_API_KEY")
        or os.getenv("BREVO_API_KEY")
        or os.getenv("RESEND_API_KEY")
        or ""
    ).strip()
    MAIL_WEBHOOK_URL = os.getenv("MAIL_WEBHOOK_URL", "").strip()
    MAIL_WEBHOOK_SECRET = os.getenv("MAIL_WEBHOOK_SECRET", "").strip()

    FEE_PER_PARTICIPANT = 236
    STARTING_LOT_NUMBER = 20
