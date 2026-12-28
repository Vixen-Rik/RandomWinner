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
from ..models import Base, BackupRecord
from .audit import log

REQUIRED_TABLES = {"admins", "raffles", "participants", "tickets",
                   "draws", "draw_winners", "audit_logs", "backup_records"}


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


def _new_backup_name() -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    return f"raffle_backup_{ts}.db"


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
    fname = _new_backup_name()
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
            missing = REQUIRED_TABLES - tables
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


def _inspect_uploaded_database(path: str) -> dict[str, int]:
    """Проверить чужой файл до того, как он попадёт в список копий."""
    conn = sqlite3.connect(path)
    try:
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Файл базы повреждён.")
        objects = conn.execute("SELECT type, name FROM sqlite_master").fetchall()
        if any(kind in ("trigger", "view") for kind, _ in objects):
            raise ValueError("Файл содержит посторонние элементы и не похож на копию этого приложения.")
        tables = {name for kind, name in objects if kind == "table"}
        for table in REQUIRED_TABLES:
            if table not in tables:
                raise ValueError("Это не копия базы этого приложения: не хватает нужных таблиц.")
            # Имена берутся из моделей приложения, а не из загруженного файла.
            actual = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
            if not {column.name for column in Base.metadata.tables[table].columns} <= actual:
                raise ValueError("Копия сделана в другой версии приложения и не подходит.")
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("В копии нарушены связи между участниками и номерками.")
        if not conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0]:
            raise ValueError("В копии отсутствует учётная запись администратора.")
        return {table: conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                for table in ("raffles", "participants", "tickets", "draws")}
    except sqlite3.DatabaseError as error:
        raise ValueError("Файл не является базой данных или повреждён.") from error
    finally:
        conn.close()


def import_backup(db: Session, content: bytes, original_name: str,
                  admin_username: str = "system") -> tuple[BackupRecord, dict[str, int]]:
    """Добавить копию с другого компьютера в список. Рабочая база не меняется."""
    if not content.startswith(b"SQLite format 3\x00"):
        raise ValueError("Выберите файл резервной копии с расширением .db.")
    fname = _new_backup_name()
    dest = os.path.join(settings.BACKUP_DIR, fname)
    tmp = dest + ".uploading"
    try:
        with open(tmp, "wb") as f:
            f.write(content)
        summary = _inspect_uploaded_database(tmp)
        os.replace(tmp, dest)
    finally:
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(tmp + suffix):
                os.remove(tmp + suffix)
    rec = BackupRecord(
        filename=fname,
        size_bytes=os.path.getsize(dest),
        checksum_sha256=sha256_file(dest),
        kind="uploaded",
        note=f"Загружена из файла {original_name[:200]}",
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    log(db, "upload_backup", admin_username=admin_username,
        entity_type="backup", entity_id=rec.id, details=f"{original_name[:200]} → {fname}")
    _prune_old_backups(db, preserve_filename=fname)
    return rec, summary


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
    safety = create_backup(
        db, kind="pre-restore",
        note=f"Автоматическая копия перед восстановлением из {source_filename}",
        admin_username=admin_username,
        preserve_filename=source_filename)
    safety_values = {name: getattr(safety, name) for name in (
        "filename", "created_at", "size_bytes", "checksum_sha256", "kind", "note")}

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
    Base.metadata.create_all(bind=engine)
    with engine.connect() as conn:
        from sqlalchemy import text
        conn.execute(text("PRAGMA journal_mode=WAL"))
        conn.commit()

    # 5. Аудит — уже в восстановленной базе, свежей сессией.
    new_db = SessionLocal()
    try:
        # Запись о страховочной копии осталась в прежней базе. Без переноса
        # её не было бы в списке и вернуться назад через приложение нельзя.
        new_db.add(BackupRecord(**safety_values))
        new_db.commit()
        log(new_db, "restore_backup", admin_username=admin_username,
            entity_type="backup", entity_id=source_record_id,
            details=f"Восстановлена БД из {source_filename}")
    finally:
        new_db.close()
