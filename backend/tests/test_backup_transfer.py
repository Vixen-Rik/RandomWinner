"""Скачивание, загрузка и восстановление резервных копий на временной базе."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import database
from app.config import settings
from app.models import Admin, BackupRecord, Base, Participant, Raffle, Ticket
from app.routers import system
from app.services import backup as backup_service


def _fill(path: Path, people: int) -> None:
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        db.add(Admin(username="admin", password_hash="test-hash"))
        raffle = Raffle(name="Розыгрыш")
        db.add(raffle)
        db.flush()
        for i in range(people):
            person = Participant(raffle_id=raffle.id, full_name=f"Участник {i}",
                                 phone=str(i), phone_normalized=str(i))
            db.add(person)
            db.flush()
            db.add(Ticket(raffle_id=raffle.id, participant_id=person.id, number=str(i)))
        db.commit()
    engine.dispose()


@pytest.fixture
def live(tmp_path, monkeypatch):
    """Рабочая база с одним участником, полностью отделённая от настоящей."""
    db_file = tmp_path / "raffle.db"
    backups = tmp_path / "backups"
    backups.mkdir()
    _fill(db_file, 1)
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setattr(settings, "BACKUP_DIR", str(backups))
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", factory)
    with factory() as db:
        yield db, factory, backups
    engine.dispose()


@pytest.fixture
def other_mac(tmp_path) -> bytes:
    path = tmp_path / "other.db"
    _fill(path, 3)
    return path.read_bytes()


def test_settings_page_returns_values():
    result = system.get_settings(admin=None)
    assert result["app_name"] == settings.APP_NAME
    assert result["session_hours"] == settings.SESSION_HOURS


def test_download_returns_backup_file(live):
    db, _, backups = live
    rec = backup_service.create_backup(db)
    response = system.download(rec.id, db=db, admin=None)
    assert Path(response.path) == backups / rec.filename


def test_download_of_missing_file_is_404(live):
    db, _, backups = live
    rec = backup_service.create_backup(db)
    (backups / rec.filename).unlink()
    with pytest.raises(HTTPException) as error:
        system.download(rec.id, db=db, admin=None)
    assert error.value.status_code == 404


def test_uploaded_copy_is_saved_without_touching_live_data(live, other_mac):
    db, _, backups = live
    rec, summary = backup_service.import_backup(db, other_mac, "raffle.db")
    assert rec.kind == "uploaded"
    assert (backups / rec.filename).read_bytes() == other_mac
    assert (summary["raffles"], summary["participants"], summary["tickets"]) == (1, 3, 3)
    assert db.query(Participant).count() == 1


def test_uploaded_copy_can_be_restored_and_previous_data_stays_listed(live, other_mac):
    db, factory, backups = live
    rec, _ = backup_service.import_backup(db, other_mac, "raffle.db")
    backup_service.restore_backup(db, rec)
    with factory() as restored:
        assert restored.query(Participant).count() == 3
        safety = restored.query(BackupRecord).filter_by(kind="pre-restore").one()
        ok, message = backup_service.verify_backup(safety)
        assert ok, message
        with sqlite3.connect(backups / safety.filename) as old:
            assert old.execute("SELECT COUNT(*) FROM participants").fetchone()[0] == 1


def _sql_file(tmp_path, *statements) -> bytes:
    path = tmp_path / "bad.db"
    _fill(path, 1)
    connection = sqlite3.connect(path)
    for statement in statements:
        connection.execute(statement)
    connection.commit()
    connection.close()
    return path.read_bytes()


@pytest.mark.parametrize("statements", [
    ("DELETE FROM admins",),
    ("DROP TABLE tickets",),
    ("ALTER TABLE participants DROP COLUMN comment",),
    ("CREATE TRIGGER t AFTER INSERT ON tickets BEGIN DELETE FROM tickets; END",),
    ("UPDATE tickets SET participant_id = 999",),
])
def test_unsuitable_databases_are_rejected(live, tmp_path, statements):
    db, _, backups = live
    with pytest.raises(ValueError):
        backup_service.import_backup(db, _sql_file(tmp_path, *statements), "bad.db")
    assert list(backups.iterdir()) == []
    assert db.query(BackupRecord).count() == 0


@pytest.mark.parametrize("content", [b"", b"not a database", b"SQLite format 3\x00" + b"x" * 5000])
def test_non_database_files_are_rejected(live, content):
    db, _, backups = live
    with pytest.raises(ValueError):
        backup_service.import_backup(db, content, "photo.db")
    assert list(backups.iterdir()) == []
