"""Резервные копии, журнал действий, настройки."""
import os

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from ..config import settings
from ..database import get_db
from ..models import Admin, AuditLog, BackupRecord
from ..services.auth import get_current_admin
from ..services.backup import (
    create_backup, import_backup, verify_backup, restore_backup, _backup_path,
)

MAX_BACKUP_UPLOAD_BYTES = 100 * 1024 * 1024

router = APIRouter(prefix="/api", tags=["system"])


class BackupIn(BaseModel):
    note: str = ""


@router.get("/backups")
def list_backups(db: Session = Depends(get_db), admin: Admin = Depends(get_current_admin)):
    recs = db.query(BackupRecord).order_by(BackupRecord.created_at.desc()).all()
    return [{
        "id": r.id, "filename": r.filename, "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        "size_bytes": r.size_bytes, "checksum_sha256": r.checksum_sha256,
        "kind": r.kind, "note": r.note or "",
    } for r in recs]


@router.post("/backups")
def make_backup(body: BackupIn, db: Session = Depends(get_db),
                admin: Admin = Depends(get_current_admin)):
    rec = create_backup(db, kind="manual", note=body.note, admin_username=admin.username)
    return {"id": rec.id, "filename": rec.filename}


@router.post("/backups/upload")
def upload_backup(file: UploadFile = File(...), db: Session = Depends(get_db),
                  admin: Admin = Depends(get_current_admin)):
    """Принять копию с другого компьютера. Восстановление — отдельным шагом."""
    content = file.file.read(MAX_BACKUP_UPLOAD_BYTES + 1)
    if len(content) > MAX_BACKUP_UPLOAD_BYTES:
        raise HTTPException(413, "Файл слишком большой (макс. 100 МБ).")
    try:
        rec, summary = import_backup(db, content, file.filename or "копия",
                                     admin_username=admin.username)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": rec.id, "filename": rec.filename, **summary}


@router.post("/backups/{bid}/verify")
def verify(bid: int, db: Session = Depends(get_db),
           admin: Admin = Depends(get_current_admin)):
    rec = db.get(BackupRecord, bid)
    if not rec:
        raise HTTPException(404, "Резервная копия не найдена.")
    ok, msg = verify_backup(rec)
    return {"ok": ok, "message": msg}


@router.post("/backups/{bid}/restore")
def restore(bid: int, confirm_name: str, db: Session = Depends(get_db),
            admin: Admin = Depends(get_current_admin)):
    """Восстановление только по точному подтверждению именем файла копии."""
    rec = db.get(BackupRecord, bid)
    if not rec:
        raise HTTPException(404, "Резервная копия не найдена.")
    if confirm_name.strip() != rec.filename.strip():
        raise HTTPException(400, "Подтверждение не совпадает: введите точное имя файла копии.")
    username = admin.username  # сохраняем до закрытия сессии внутри restore
    try:
        restore_backup(db, rec, admin_username=username)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "message": "Данные восстановлены из резервной копии. Все страницы будут обновлены."}


@router.get("/backups/{bid}/download")
def download(bid: int, db: Session = Depends(get_db),
             admin: Admin = Depends(get_current_admin)):
    rec = db.get(BackupRecord, bid)
    if not rec:
        raise HTTPException(404, "Резервная копия не найдена.")
    path = _backup_path(rec.filename)
    if path is None or not os.path.isfile(path):
        raise HTTPException(404, "Файл копии отсутствует или имеет некорректное имя.")
    return FileResponse(path, filename=rec.filename)


@router.get("/audit")
def audit_log(limit: int = 200, action: str = "", db: Session = Depends(get_db),
              admin: Admin = Depends(get_current_admin)):
    limit = min(max(1, limit), 1000)
    q = db.query(AuditLog)
    if action:
        q = q.filter(AuditLog.action == action)
    rows = q.order_by(AuditLog.created_at.desc()).limit(limit).all()
    return [{
        "id": r.id, "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        "admin_username": r.admin_username, "action": r.action,
        "entity_type": r.entity_type, "entity_id": r.entity_id,
        "raffle_id": r.raffle_id, "details": r.details,
    } for r in rows]


@router.get("/settings")
def get_settings(admin: Admin = Depends(get_current_admin)):
    return {
        "app_name": settings.APP_NAME,
        "database_url": settings.DATABASE_URL,
        "backup_dir": settings.BACKUP_DIR,
        "auto_backup_interval_minutes": settings.AUTO_BACKUP_INTERVAL_MINUTES,
        "max_backups_keep": settings.MAX_BACKUPS_KEEP,
        "session_hours": settings.SESSION_HOURS,
    }
