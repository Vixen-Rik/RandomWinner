from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.database import engine as app_engine
from app.models import Admin, Base, Participant, Raffle, Ticket
from app.services.auth import hash_password, verify_password, uses_default_password
from app.services.backup import _backup_path
from app.services.draw_engine import conduct_draw
from app.services.utils import spreadsheet_safe_text
from app.config import settings


def test_bcrypt_rejects_inputs_over_72_utf8_bytes():
    password = "secure-password-2026"
    password_hash = hash_password(password)

    assert verify_password(password, password_hash)
    assert not verify_password(password + "x" * 100, password_hash)
    with pytest.raises(ValueError):
        hash_password("я" * 40)


def test_legacy_default_admin_password_is_detected():
    admin = Admin(username="admin", password_hash=hash_password("admin123"))
    assert uses_default_password(admin)


def test_configured_initial_admin_password_is_detected(monkeypatch):
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_PASSWORD", "configured-secure-admin-password")
    admin = Admin(
        username="admin",
        password_hash=hash_password("configured-secure-admin-password"),
    )
    assert uses_default_password(admin)


def test_sqlite_foreign_keys_are_enabled_on_each_connection():
    if app_engine.dialect.name != "sqlite":
        pytest.skip("This PRAGMA applies only to SQLite.")

    for _ in range(2):
        with app_engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1


@pytest.mark.parametrize("value", ["=1+1", "+SUM(A1:A2)", "-1+2", "@cmd", "  =1+1", "\t=1+1"])
def test_spreadsheet_formula_prefixes_are_neutralized(value):
    safe = spreadsheet_safe_text(value)
    assert safe.startswith("'")
    assert safe[1:] == value


def test_plain_spreadsheet_values_are_preserved():
    assert spreadsheet_safe_text("Иван Иванов") == "Иван Иванов"
    assert spreadsheet_safe_text("000123") == "000123"


def test_backup_filename_validation_rejects_path_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "BACKUP_DIR", str(tmp_path))

    assert _backup_path("raffle_backup_20261206_123456_123456.db") == str(
        tmp_path / "raffle_backup_20261206_123456_123456.db"
    )
    assert _backup_path("../raffle_backup_20261206_123456_123456.db") is None
    assert _backup_path("other.db") is None


@pytest.fixture
def draw_session():
    test_engine = create_engine("sqlite:///:memory:")

    @event.listens_for(test_engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(test_engine)
    with Session(test_engine) as session:
        yield session
    test_engine.dispose()


def test_draw_selects_distinct_people_when_unique_winner_rule_enabled(draw_session):
    raffle = Raffle(name="Тестовый розыгрыш")
    draw_session.add(raffle)
    draw_session.flush()

    first = Participant(
        raffle_id=raffle.id, full_name="Участник 1", phone="+79990000001",
        phone_normalized="79990000001",
    )
    second = Participant(
        raffle_id=raffle.id, full_name="Участник 2", phone="+79990000002",
        phone_normalized="79990000002",
    )
    no_active_ticket = Participant(
        raffle_id=raffle.id, full_name="Без активного номерка", phone="+79990000003",
        phone_normalized="79990000003",
    )
    draw_session.add_all([first, second, no_active_ticket])
    draw_session.flush()
    draw_session.add_all([
        Ticket(raffle_id=raffle.id, participant_id=first.id, number="001"),
        Ticket(raffle_id=raffle.id, participant_id=first.id, number="002"),
        Ticket(raffle_id=raffle.id, participant_id=second.id, number="003"),
        Ticket(raffle_id=raffle.id, participant_id=no_active_ticket.id, number="004", is_active=False),
    ])
    draw_session.commit()

    draw = conduct_draw(
        draw_session, raffle.id, winners_count=2,
        unique_winner_per_person=True, admin_username="tester",
    )

    assert len(draw.winners) == 2
    assert len({winner.participant_id for winner in draw.winners}) == 2
    assert draw.tickets_count == 3
    assert draw.participants_count == 2


def test_draw_rejects_more_unique_winners_than_people(draw_session):
    raffle = Raffle(name="Тестовый розыгрыш")
    draw_session.add(raffle)
    draw_session.flush()
    participant = Participant(
        raffle_id=raffle.id, full_name="Один участник", phone="+79990000001",
        phone_normalized="79990000001",
    )
    draw_session.add(participant)
    draw_session.flush()
    draw_session.add(Ticket(raffle_id=raffle.id, participant_id=participant.id, number="001"))
    draw_session.commit()

    with pytest.raises(ValueError, match="Недостаточно участников"):
        conduct_draw(
            draw_session, raffle.id, winners_count=2,
            unique_winner_per_person=True, admin_username="tester",
        )
