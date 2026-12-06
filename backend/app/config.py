"""Конфигурация приложения Aroma Shopping Raffle."""
from pathlib import Path
from pydantic_settings import BaseSettings

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # /workspace


class Settings(BaseSettings):
    APP_NAME: str = "Aroma Shopping — Розыгрыши"
    SECRET_KEY: str = "change-me-in-production-9f8a7b6c5d4e3f2a1b0c"
    DATABASE_URL: str = f"sqlite:///{BASE_DIR / 'data' / 'raffle.db'}"
    BACKUP_DIR: str = str(BASE_DIR / "data" / "backups")
    SESSION_HOURS: int = 12
    # Автоматическое резервное копирование (минуты); 0 = выключено
    AUTO_BACKUP_INTERVAL_MINUTES: int = 60
    MAX_BACKUPS_KEEP: int = 48
    DEFAULT_ADMIN_USERNAME: str = "admin"
    DEFAULT_ADMIN_PASSWORD: str = "admin123"


settings = Settings()
Path(settings.BACKUP_DIR).mkdir(parents=True, exist_ok=True)
Path(settings.DATABASE_URL.replace("sqlite:///", "")).parent.mkdir(parents=True, exist_ok=True)
