"""Слой доступа к данным: движок, сессии, инициализация."""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from .config import settings
from .models import Base, Admin

IS_SQLITE = settings.DATABASE_URL.startswith("sqlite")
connect_args = {"check_same_thread": False} if IS_SQLITE else {}
engine = create_engine(settings.DATABASE_URL, connect_args=connect_args)

if IS_SQLITE:
    @event.listens_for(engine, "connect")
    def _enable_sqlite_pragmas(dbapi_connection, _connection_record):
        """SQLite PRAGMA действует на конкретное соединение, а не на весь пул."""
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def init_db():
    """Создание таблиц и безопасная первичная настройка администратора."""
    from passlib.context import CryptContext

    Base.metadata.create_all(bind=engine)
    if IS_SQLITE:
        # WAL — режим базы; foreign_keys включается отдельно для каждого соединения.
        with engine.connect() as conn:
            from sqlalchemy import text
            conn.execute(text("PRAGMA journal_mode=WAL"))
            conn.commit()

    db = SessionLocal()
    try:
        if not db.query(Admin).first():
            password = settings.DEFAULT_ADMIN_PASSWORD
            if not password or len(password.encode("utf-8")) < 12:
                raise RuntimeError(
                    "База данных не содержит администратора. Для первого запуска "
                    "задайте переменную DEFAULT_ADMIN_PASSWORD длиной не менее "
                    "12 байт и перезапустите приложение."
                )
            if len(password.encode("utf-8")) > 72:
                raise RuntimeError(
                    "DEFAULT_ADMIN_PASSWORD превышает лимит bcrypt в 72 байта."
                )
            pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
            db.add(Admin(
                username=settings.DEFAULT_ADMIN_USERNAME,
                password_hash=pwd.hash(password),
            ))
            db.commit()
    finally:
        db.close()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
