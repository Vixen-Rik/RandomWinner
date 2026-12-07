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
    if not settings.DATABASE_URL.startswith("sqlite:///"):
        raise RuntimeError("Резервное копирование поддерживает только SQLite.")
    return settings.DATABASE_URL.replace("sqlite:///", "", 1)


def _backup_path(filename: str) -> str | None:
    """Resolve only timestamp-based application backup names."""
    prefix = "raffle_backup_"
    suffix = ".db"
    if not filename.startswith(prefix) or not filename.endswith(suffix):
        return None
    timestamp = filename[len(prefix):-len(suffix)]
    parts = timestamp.split("_")
    if (len(parts) != 3 or tuple(map(len, parts)) != (8, 6, 6)
            or not all(part.isdigit() for part in parts)):
        return None
    # The validated timestamp alphabet contains digits and underscores only,
    # so the resulting path cannot escape BACKUP_DIR.
    return os.path.join(settings.BACKUP_DIR, filename)

def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def create_backup(db: Session, kind: str = "manual", note: str = "",
                  admin_username: str = "system",
                  preserve_filename: str | None = None) -> BackupRecord:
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
    _prune_old_backups(db, preserve_filename=preserve_filename)
    return rec


def _prune_old_backups(db: Session, preserve_filename: str | None = None):
    recs = (db.query(BackupRecord)
            .filter(BackupRecord.kind != "pre-restore")
            .order_by(BackupRecord.created_at.desc()).all())
    keep = max(1, int(settings.MAX_BACKUPS_KEEP))
    while len(recs) > keep:
        # A restore target must remain available until it has been copied.
        old = next((item for item in reversed(recs)
                    if item.filename != preserve_filename), None)
        if old is None:
            break
        path = _backup_path(old.filename)
        if path and os.path.exists(path):
            os.remove(path)
        db.delete(old)
        recs.remove(old)
    db.commit()


def verify_backup(record: BackupRecord) -> tuple[bool, str]:
    """Проверка файла, контрольной суммы и структурной целостности."""
    path = _backup_path(record.filename)
    if path is None:
        return False, "Некорректное имя файла резервной копии."
    if not os.path.isfile(path):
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
                        "draws", "draw_winners", "audit_logs", "backup_records"}
            missing = required - tables
            if missing:
                return False, f"В копии отсутствуют таблицы: {', '.join(sorted(missing))}"
            admin_count = conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0]
            if not admin_count:
                return False, "В копии отсутствует учётная запись администратора."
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

    # Сохраняем значения до commit/close: SQLAlchemy может expire-нуть ORM-объект
    # BackupRecord после фиксации транзакции и отсоединить его при закрытии сессии.
    source_filename = record.filename
    source_record_id = record.id
    source_path = _backup_path(source_filename)
    if source_path is None:
        raise ValueError("Восстановление отменено: некорректное имя файла резервной копии.")

    from ..database import engine, SessionLocal

    # 1. Страховочная копия текущего состояния. Не удаляем копию, из которой
    # восстанавливаемся, даже если она попала бы под ротацию старых бэкапов.
    create_backup(db, kind="pre-restore",
                  note=f"Автоматическая копия перед восстановлением из {source_filename}",
                  admin_username=admin_username,
                  preserve_filename=source_filename)

    # 2. Завершить текущую транзакцию и закрыть соединения до подмены файла.
    db.commit()
    db.close()
    engine.dispose()

    # 3. Подмена файла базы + удаление WAL/SHM старого состояния.
    dst = _db_path()
    src = source_path
    if not os.path.isfile(src):
        raise ValueError("Файл резервной копии исчез до начала восстановления.")
    for suffix in ("-wal", "-shm"):
        p = dst + suffix
        if os.path.exists(p):
            os.remove(p)
    tmp = dst + ".restoring"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)

    # 4. Переинициализация новой базы. SQLite PRAGMA для внешних ключей
    # включается обработчиком connect в database.py для каждого соединения.
    from ..models import Base
    Base.metadata.create_all(bind=engine)
    with engine.connect() as conn:
        from sqlalchemy import text
        conn.execute(text("PRAGMA journal_mode=WAL"))
        conn.commit()

    # 5. Аудит — уже в восстановленной базе, свежей сессией.
    new_db = SessionLocal()
    try:
        log(new_db, "restore_backup", admin_username=admin_username,
            entity_type="backup", entity_id=source_record_id,
            details=f"Восстановлена БД из {source_filename}")
    finally:
        new_db.close()
