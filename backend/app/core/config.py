from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+psycopg://localhost/placement_portal"
    secret_key: str = "change-me-in-production"
    access_token_expire_minutes: int = 60
    cors_origins: str = "http://localhost:5173"
    upload_dir: Path = BASE_DIR / "uploads"
    max_logo_bytes: int = 2 * 1024 * 1024
    max_document_bytes: int = 5 * 1024 * 1024
    max_certificates: int = 10
    otp_expire_minutes: int = 5
    otp_max_attempts: int = 5
    # Email notifications are optional: with no SMTP host configured they are logged and skipped.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "Placement Portal <no-reply@college.edu>"
    smtp_starttls: bool = True
    reminder_hours: int = 24
    admin_email: str = "admin@college.edu"
    admin_password: str = "Admin@12345"


settings = Settings()
