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
    max_request_bytes: int = 8 * 1024 * 1024  # whole request body; documents are capped separately at 5 MB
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
    # Abuse protection
    login_max_attempts: int = 5
    login_lockout_minutes: int = 15
    otp_max_sends_per_hour: int = 5
    bcrypt_rounds: int = 12
    max_zip_uncompressed_bytes: int = 50 * 1024 * 1024


settings = Settings()

DEFAULT_SECRET = "change-me-in-production"
DEFAULT_ADMIN_PASSWORD = "Admin@12345"


def production_config_problems(cfg: Settings = settings) -> list[str]:
    """Unsafe settings that must never reach a production deployment."""
    if cfg.environment != "production":
        return []
    problems = []
    if cfg.secret_key == DEFAULT_SECRET or cfg.secret_key.startswith("change-me") or len(cfg.secret_key) < 32:
        problems.append("SECRET_KEY must be a random value of at least 32 characters")
    if cfg.admin_password == DEFAULT_ADMIN_PASSWORD:
        problems.append("ADMIN_PASSWORD must not be the default")
    if any("localhost" in o or "127.0.0.1" in o for o in cfg.cors_origins.split(",")):
        problems.append("CORS_ORIGINS must list the real frontend origin, not localhost")
    if cfg.smtp_host and not cfg.smtp_starttls and cfg.smtp_port != 465:
        problems.append("SMTP_STARTTLS must be true when SMTP_HOST is set (or use port 465)")
    return problems
