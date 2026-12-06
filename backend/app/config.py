"""Конфигурация приложения Aroma Shopping Raffle."""
from pathlib import Path
from pydantic_settings import BaseSettings

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # /workspace


class Settings(BaseSettings):
    APP_NAME: str = "Aroma Shopping — Розыгрыши"
    DATABASE_URL: str = f"sqlite:///{BASE_DIR / 'data' / 'raffle.db'}"
    BACKUP_DIR: str = str(BASE_DIR / "data" / "backups")
    SESSION_HOURS: int = 12
    # Автоматическое резервное копирование (минуты); 0 = выключено
    AUTO_BACKUP_INTERVAL_MINUTES: int = 60
    MAX_BACKUPS_KEEP: int = 48
    DEFAULT_ADMIN_USERNAME: str = "admin"
    # Обязателен только при первом запуске пустой базы. Задаётся через окружение.
    # Не используем слабый пароль по умолчанию.
    DEFAULT_ADMIN_PASSWORD: str = ""


settings = Settings()
Path(settings.BACKUP_DIR).mkdir(parents=True, exist_ok=True)
Path(settings.DATABASE_URL.replace("sqlite:///", "")).parent.mkdir(parents=True, exist_ok=True)
