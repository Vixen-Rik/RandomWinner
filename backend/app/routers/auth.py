from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from ..database import get_db
from ..config import settings
from ..models import Admin, Session as SessionModel
from ..services.auth import verify_password, create_session, get_current_admin, hash_password
from ..services.audit import log

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=128)


class ChangePasswordIn(BaseModel):
    old_password: str = Field(max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    admin = db.query(Admin).filter(Admin.username == body.username.strip()).first()
    # одинаковый ответ для неизвестного пользователя / неверного пароля
    if not admin or not verify_password(body.password, admin.password_hash):
        raise HTTPException(status_code=401, detail="Неверный логин или пароль.")
    token = create_session(db, admin)
    log(db, "login", admin_username=admin.username, details="Успешный вход")
    # Безопасность: сигнализируем, что используется пароль по умолчанию —
    # UI обязан настоятельно требовать его смены до начала работы.
    using_default = verify_password(settings.DEFAULT_ADMIN_PASSWORD,
                                    admin.password_hash)
    return {"token": token, "username": admin.username,
            "must_change_password": using_default}


@router.post("/logout")
def logout(x_session_token: str = "", db: Session = Depends(get_db),
           admin: Admin = Depends(get_current_admin)):
    s = db.get(SessionModel, x_session_token)
    if s:
        db.delete(s)
        db.commit()
    return {"ok": True}


@router.get("/me")
def me(admin: Admin = Depends(get_current_admin)):
    return {"username": admin.username}


@router.post("/change-password")
def change_password(body: ChangePasswordIn, db: Session = Depends(get_db),
                    admin: Admin = Depends(get_current_admin)):
    if not verify_password(body.old_password, admin.password_hash):
        raise HTTPException(status_code=400, detail="Текущий пароль указан неверно.")
    admin.password_hash = hash_password(body.new_password)
    # Разо всех остальных сессий, кроме текущей запроса сделать нельзя — оставим все,
    # но в проде лучше инвалидировать; логируем факт смены.
    db.commit()
    log(db, "change_password", admin_username=admin.username,
        details="Пароль администратора изменён")
    return {"ok": True}
