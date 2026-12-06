from fastapi import APIRouter, Depends, Header, HTTPException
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
    new_password: str = Field(min_length=12, max_length=72)


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    admin = db.query(Admin).filter(Admin.username == body.username.strip()).first()
    # одинаковый ответ для неизвестного пользователя / неверного пароля
    if not admin or not verify_password(body.password, admin.password_hash):
        raise HTTPException(status_code=401, detail="Неверный логин или пароль.")
    token = create_session(db, admin)
    log(db, "login", admin_username=admin.username, details="Успешный вход")
    # Старые установки с паролем, ранее заданным как DEFAULT_ADMIN_PASSWORD,
    # продолжают получать сигнал о необходимости смены, если значение задано.
    using_default = bool(settings.DEFAULT_ADMIN_PASSWORD) and verify_password(
        settings.DEFAULT_ADMIN_PASSWORD, admin.password_hash
    )
    return {"token": token, "username": admin.username,
            "must_change_password": using_default}


@router.post("/logout")
def logout(
    x_session_token: str = Header(default="", alias="X-Session-Token"),
    db: Session = Depends(get_db),
    admin: Admin = Depends(get_current_admin),
):
    session = db.get(SessionModel, x_session_token)
    if session and session.admin_id == admin.id:
        db.delete(session)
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
    if len(body.new_password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=422,
            detail="Новый пароль не должен превышать 72 байта в кодировке UTF-8.",
        )

    admin.password_hash = hash_password(body.new_password)
    # Смена пароля отзывает все активные сессии, включая текущую.
    db.query(SessionModel).filter(SessionModel.admin_id == admin.id).delete(
        synchronize_session=False
    )
    db.commit()
    log(db, "change_password", admin_username=admin.username,
        details="Пароль администратора изменён; все сессии отозваны")
    return {"ok": True, "sessions_revoked": True}
