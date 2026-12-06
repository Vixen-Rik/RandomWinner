"""Резервное копирование и восстановление БД (SQLite).

- Ручное создание бэкапа, автоматическое по расписанию.
- Контрольная сумма SHA-256 + проверка целостности (PRAGMA integrity_check)
  перед восстановлением.
- Перед восстановлением автоматически создаётся pre-restore копия текущей БД.
"""
import hashlib
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy.orm import Session
from ..config import settings
from ..models import BackupRecord
from .audit import log


def _db_path() -> str:
    return settings.DATABASE_URL.replace("sqlite:///", "")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def create_backup(db: Session, kind: str = "manual", note: str = "",
                  admin_username: str = "system") -> BackupRecord:
    """Консистентная копия через sqlite3.backup API (без блокировок на WAL)."""
    src = _db_path()
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    fname = f"raffle_backup_{ts}.db"
    dest = os.path.join(settings.BACKUP_DIR, fname)
    sconn = sqlite3.connect(src)
    dconn = sqlite3.connect(dest)
    try:
        sconn.backup(dconn)
    finally:
        dconn.close()
        sconn.close()
    checksum = sha256_file(dest)
    rec = BackupRecord(
        filename=fname,
        size_bytes=os.path.getsize(dest),
        checksum_sha256=checksum,
        kind=kind,
        note=note,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    log(db, "create_backup", admin_username=admin_username,
        entity_type="backup", entity_id=rec.id, details=f"{fname} ({kind})")
    _prune_old_backups(db)
    return rec


def _prune_old_backups(db: Session):
    recs = (db.query(BackupRecord)
            .filter(BackupRecord.kind != "pre-restore")
            .order_by(BackupRecord.created_at.desc()).all())
    for old in recs[settings.MAX_BACKUPS_KEEP:]:
        p = os.path.join(settings.BACKUP_DIR, old.filename)
        if os.path.exists(p):
            os.remove(p)
        db.delete(old)
    db.commit()


def verify_backup(record: BackupRecord) -> tuple[bool, str]:
    """Проверка файла, контрольной суммы и структурной целостности."""
    path = os.path.join(settings.BACKUP_DIR, record.filename)
    if not os.path.exists(path):
        return False, "Файл резервной копии не найден."
    if sha256_file(path) != record.checksum_sha256:
        return False, "Контрольная сумма SHA-256 не совпадает — файл повреждён."
    try:
        conn = sqlite3.connect(path)
        try:
            res = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if res != "ok":
                return False, f"Проверка целостности SQLite завершилась ошибкой: {res}"
            # Минимальная проверка схемы
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"admins", "raffles", "participants", "tickets",
                        "draws", "draw_winners", "audit_logs"}
            missing = required - tables
            if missing:
                return False, f"В копии отсутствуют таблицы: {', '.join(sorted(missing))}"
        finally:
            conn.close()
    except sqlite3.DatabaseError as e:
        return False, f"Ошибка чтения базы: {e}"
    return True, "Резервная копия проверена: контрольная сумма и структура в порядке."


def restore_backup(db: Session, record: BackupRecord, admin_username: str = "system"):
    """Атомарное восстановление БД из резервной копии.

    Порядок критичен: сначала завершаем текущую транзакцию и закрываем
    сессию (иначе SQLite-соединение сессии будет читать старый файл и
    держать WAL), затем освобожаем весь пул соединений, подменяем файл,
    и только потом пишем аудит-запись в УЖЕ ВОССТАНОВЛЕННУЮ базу.
    Раньше лог писали в старую сессию после замены файла — запись
    терялась, а кэш SQLAlchemy возвращал состояние до восстановления,
    пока сервер не перезапускали.
    """
    ok, msg = verify_backup(record)
    if not ok:
        raise ValueError(f"Восстановление отменено: {msg}")
    from sqlalchemy.orm import sessionmaker
    from ..database import engine, SessionLocal

    # 1. Страховочная копия текущего состояния (в старой базе).
    create_backup(db, kind="pre-restore",
                  note=f"Автоматическая копия перед восстановлением из {record.filename}",
                  admin_username=admin_username)

    # 2. Завершить все транзакции и закрыть соединения ДО подмены файла.
    db.commit()
    db.close()
    engine.dispose()

    # 3. Подмена файла базы + удаление WAL/SHM старого состояния.
    dst = _db_path()
    src = os.path.join(settings.BACKUP_DIR, record.filename)
    for suffix in ("-wal", "-shm"):
        p = dst + suffix
        if os.path.exists(p):
            os.remove(p)
    tmp = dst + ".restoring"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)

    # 4. Переинициализация новой базы (WAL, FK, таблицы при необходимости).
    from .auth import pwd_context  # noqa: F401  (гарантия доступности bcrypt)
    from ..models import Base, Admin
    Base.metadata.create_all(bind=engine)
    with engine.connect() as conn:
        from sqlalchemy import text
        conn.execute(text("PRAGMA journal_mode=WAL"))
        conn.execute(text("PRAGMA foreign_keys=ON"))
        conn.commit()
    # Если в копии не оказалось администратора — создаём дефолтного.
    check = SessionLocal()
    try:
        if not check.query(Admin).first():
            check.add(Admin(username=settings.DEFAULT_ADMIN_USERNAME,
                            password_hash=pwd_context.hash(
                                settings.DEFAULT_ADMIN_PASSWORD[:72])))
            check.commit()
    finally:
        check.close()

    # 5. Аудит — уже в восстановленной базе, свежей сессией.
    new_db = sessionmaker(bind=engine)()
    try:
        log(new_db, "restore_backup", admin_username=admin_username,
            entity_type="backup", entity_id=record.id,
            details=f"Восстановлена БД из {record.filename}")
    finally:
        new_db.close()
