"""Аутентификация администратора: bcrypt-хэши, серверные сессионные токены."""
import secrets as pysecrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Header
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Admin, Session as SessionModel
from ..config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(p: str) -> str:
    # bcrypt ограничивает пароль 72 байтами, а не 72 символами.
    if len(p.encode("utf-8")) > 72:
        raise ValueError("Пароль не должен превышать 72 байта в кодировке UTF-8.")
    return pwd_context.hash(p)


def verify_password(p: str, hashed: str) -> bool:
    try:
        # Match the same byte-length rule used when hashing. Do not silently
        # accept arbitrary suffixes after bcrypt's 72-byte input limit.
        if len(p.encode("utf-8")) > 72:
            return False
        return pwd_context.verify(p, hashed)
    except (ValueError, UnicodeEncodeError):
        return False


def create_session(db: Session, admin: Admin) -> str:
    token = pysecrets.token_hex(32)
    db.add(SessionModel(
        token=token,
        admin_id=admin.id,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.SESSION_HOURS),
    ))
    # Чистим просроченные
    db.query(SessionModel).filter(
        SessionModel.expires_at < datetime.now(timezone.utc)).delete()
    db.commit()
    return token


def get_current_admin(x_session_token: str = Header(default=""),
                      db: Session = Depends(get_db)) -> Admin:
    if not x_session_token:
        raise HTTPException(status_code=401, detail="Требуется авторизация.")
    s = db.get(SessionModel, x_session_token)
    if not s or s.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Сессия истекла, войдите заново.")
    admin = db.get(Admin, s.admin_id)
    if not admin:
        raise HTTPException(status_code=401, detail="Администратор не найден.")
    return admin
