"""Модели базы данных (SQLAlchemy). Нормализованная схема."""
from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, Text, Boolean, DateTime, ForeignKey,
    UniqueConstraint, Index, event,
)
from sqlalchemy.orm import relationship, declarative_base

Base = declarative_base()


def utcnow():
    return datetime.now(timezone.utc)


class Admin(Base):
    __tablename__ = "admins"
    id = Column(Integer, primary_key=True)
    username = Column(String(64), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=utcnow)


class Session(Base):
    """Серверные сессии администратора (токены)."""
    __tablename__ = "sessions"
    token = Column(String(64), primary_key=True)
    admin_id = Column(Integer, ForeignKey("admins.id"), nullable=False)
    created_at = Column(DateTime, default=utcnow)
    expires_at = Column(DateTime, nullable=False)


class Raffle(Base):
    __tablename__ = "raffles"
    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, default="")
    prize_info = Column(Text, default="")            # призовой фонд / призы
    status = Column(String(16), default="active")     # active | archived
    created_at = Column(DateTime, default=utcnow)
    extra_info = Column(Text, default="")

    participants = relationship("Participant", back_populates="raffle",
                                cascade="all, delete-orphan")
    tickets = relationship("Ticket", back_populates="raffle",
                           cascade="all, delete-orphan")
    draws = relationship("Draw", back_populates="raffle",
                         cascade="all, delete-orphan")


class Participant(Base):
    __tablename__ = "participants"
    id = Column(Integer, primary_key=True)
    raffle_id = Column(Integer, ForeignKey("raffles.id", ondelete="CASCADE"),
                       nullable=False)
    full_name = Column(String(200), nullable=False)
    phone = Column(String(32), nullable=False)          # как ввёл пользователь
    phone_normalized = Column(String(32), nullable=False, index=True)  # только цифры
    comment = Column(Text, default="")
    registered_at = Column(DateTime, default=utcnow)
    is_active = Column(Boolean, default=True)           # снят с участия?

    raffle = relationship("Raffle", back_populates="participants")
    tickets = relationship("Ticket", back_populates="participant",
                           cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_participant_raffle_phone", "raffle_id", "phone_normalized"),
    )


class Ticket(Base):
    __tablename__ = "tickets"
    id = Column(Integer, primary_key=True)
    raffle_id = Column(Integer, ForeignKey("raffles.id", ondelete="CASCADE"),
                       nullable=False)
    participant_id = Column(Integer, ForeignKey("participants.id", ondelete="CASCADE"),
                            nullable=False)
    number = Column(String(32), nullable=False)   # номерок присваивает админ
    is_active = Column(Boolean, default=True)     # отменённые не участвуют
    created_at = Column(DateTime, default=utcnow)

    raffle = relationship("Raffle", back_populates="tickets")
    participant = relationship("Participant", back_populates="tickets")

    __table_args__ = (
        # Уникальность номерка в рамках розыгрыша — на уровне БД
        UniqueConstraint("raffle_id", "number", name="uq_ticket_raffle_number"),
    )


class Draw(Base):
    """Один запуск розыгрыша (история не перезаписывается)."""
    __tablename__ = "draws"
    id = Column(Integer, primary_key=True)
    raffle_id = Column(Integer, ForeignKey("raffles.id", ondelete="CASCADE"),
                       nullable=False)
    conducted_at = Column(DateTime, default=utcnow)
    winners_count_requested = Column(Integer, nullable=False)
    unique_winner_per_person = Column(Boolean, default=True)  # одна победа на человека
    participants_count = Column(Integer, default=0)   # участников на момент запуска
    tickets_count = Column(Integer, default=0)        # активных номерков на момент запуска
    rng_method = Column(String(64), default="secrets.SystemRandom + Fisher-Yates")
    seed_hash = Column(String(64), default="")        # отпечаток случайности (для аудита)
    result_summary = Column(Text, default="")         # человекочитаемое резюме

    raffle = relationship("Raffle", back_populates="draws")
    winners = relationship("DrawWinner", back_populates="draw",
                           cascade="all, delete-orphan", order_by="DrawWinner.place")


class DrawWinner(Base):
    __tablename__ = "draw_winners"
    id = Column(Integer, primary_key=True)
    draw_id = Column(Integer, ForeignKey("draws.id", ondelete="CASCADE"), nullable=False)
    ticket_id = Column(Integer, ForeignKey("tickets.id"), nullable=False)
    participant_id = Column(Integer, ForeignKey("participants.id"), nullable=False)
    place = Column(Integer, nullable=False)             # 1, 2, 3...
    ticket_number = Column(String(32), nullable=False)  # снапшот на момент розыгрыша
    full_name = Column(String(200), nullable=False)     # снапшот
    phone = Column(String(32), default="")              # снапшот (маскируется при выдаче)
    won_at = Column(DateTime, default=utcnow)

    draw = relationship("Draw", back_populates="winners")
    __table_args__ = (
        UniqueConstraint("draw_id", "ticket_id", name="uq_draw_ticket"),
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow)
    admin_username = Column(String(64), default="system")
    action = Column(String(64), nullable=False)   # create_raffle, add_participant, ...
    entity_type = Column(String(32), default="")
    entity_id = Column(Integer, nullable=True)
    raffle_id = Column(Integer, nullable=True)
    details = Column(Text, default="")

    __table_args__ = (Index("ix_audit_created", "created_at"),)


class BackupRecord(Base):
    __tablename__ = "backup_records"
    id = Column(Integer, primary_key=True)
    filename = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=utcnow)
    size_bytes = Column(Integer, default=0)
    checksum_sha256 = Column(String(64), default="")
    kind = Column(String(16), default="manual")   # manual | auto | pre-restore
    note = Column(Text, default="")
