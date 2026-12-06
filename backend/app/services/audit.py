"""Журнал действий администратора."""
from fastapi import Request
from sqlalchemy.orm import Session
from ..models import AuditLog


def log(db: Session, action: str, *, admin_username: str = "system",
        entity_type: str = "", entity_id: int | None = None,
        raffle_id: int | None = None, details: str = ""):
    db.add(AuditLog(
        admin_username=admin_username,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        raffle_id=raffle_id,
        details=details[:2000],
    ))
    db.commit()
