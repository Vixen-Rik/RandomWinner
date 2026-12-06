from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import func
from ..database import get_db
from ..models import Raffle, Participant, Ticket, Draw, Admin
from ..services.auth import get_current_admin
from ..services.audit import log
from ..services.utils import fmt_dt

router = APIRouter(prefix="/api/raffles", tags=["raffles"])


class RaffleIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    prize_info: str = Field(default="", max_length=2000)
    extra_info: str = Field(default="", max_length=2000)


def raffle_out(db: Session, r: Raffle, with_counts=True) -> dict:
    d = {
        "id": r.id, "name": r.name, "description": r.description or "",
        "prize_info": r.prize_info or "", "extra_info": r.extra_info or "",
        "status": r.status, "created_at": fmt_dt(r.created_at),
    }
    if with_counts:
        d["participants_count"] = db.query(func.count(Participant.id)).filter(
            Participant.raffle_id == r.id).scalar() or 0
        d["tickets_total"] = db.query(func.count(Ticket.id)).filter(
            Ticket.raffle_id == r.id).scalar() or 0
        d["tickets_active"] = db.query(func.count(Ticket.id)).join(
            Participant, Ticket.participant_id == Participant.id).filter(
                Ticket.raffle_id == r.id,
                Ticket.is_active.is_(True),
                Participant.is_active.is_(True),
            ).scalar() or 0
        d["draws_count"] = db.query(func.count(Draw.id)).filter(
            Draw.raffle_id == r.id).scalar() or 0
    return d


@router.get("")
def list_raffles(status: str = "all", db: Session = Depends(get_db),
                 admin: Admin = Depends(get_current_admin)):
    q = db.query(Raffle)
    if status in ("active", "archived"):
        q = q.filter(Raffle.status == status)
    rows = q.order_by(Raffle.created_at.desc()).all()
    return [raffle_out(db, r) for r in rows]


@router.post("")
def create_raffle(body: RaffleIn, db: Session = Depends(get_db),
                  admin: Admin = Depends(get_current_admin)):
    r = Raffle(name=body.name.strip(), description=body.description.strip(),
               prize_info=body.prize_info.strip(), extra_info=body.extra_info.strip())
    db.add(r)
    db.commit()
    db.refresh(r)
    log(db, "create_raffle", admin_username=admin.username, entity_type="raffle",
        entity_id=r.id, raffle_id=r.id, details=f'Создан розыгрыш «{r.name}»')
    return raffle_out(db, r)


@router.get("/{rid}")
def get_raffle(rid: int, db: Session = Depends(get_db),
               admin: Admin = Depends(get_current_admin)):
    r = db.get(Raffle, rid)
    if not r:
        raise HTTPException(404, "Розыгрыш не найден.")
    return raffle_out(db, r)


@router.put("/{rid}")
def update_raffle(rid: int, body: RaffleIn, db: Session = Depends(get_db),
                  admin: Admin = Depends(get_current_admin)):
    r = db.get(Raffle, rid)
    if not r:
        raise HTTPException(404, "Розыгрыш не найден.")
    old_name = r.name
    r.name = body.name.strip()
    r.description = body.description.strip()
    r.prize_info = body.prize_info.strip()
    r.extra_info = body.extra_info.strip()
    db.commit()
    log(db, "update_raffle", admin_username=admin.username, entity_type="raffle",
        entity_id=r.id, raffle_id=r.id,
        details=f'Изменён розыгрыш: «{old_name}» → «{r.name}»')
    return raffle_out(db, r)


@router.post("/{rid}/archive")
def archive_raffle(rid: int, db: Session = Depends(get_db),
                   admin: Admin = Depends(get_current_admin)):
    r = db.get(Raffle, rid)
    if not r:
        raise HTTPException(404, "Розыгрыш не найден.")
    r.status = "archived"
    db.commit()
    log(db, "archive_raffle", admin_username=admin.username, entity_type="raffle",
        entity_id=r.id, raffle_id=r.id, details=f'Розыгрыш «{r.name}» архивирован')
    return raffle_out(db, r)


@router.post("/{rid}/unarchive")
def unarchive_raffle(rid: int, db: Session = Depends(get_db),
                     admin: Admin = Depends(get_current_admin)):
    r = db.get(Raffle, rid)
    if not r:
        raise HTTPException(404, "Розыгрыш не найден.")
    r.status = "active"
    db.commit()
    log(db, "unarchive_raffle", admin_username=admin.username, entity_type="raffle",
        entity_id=r.id, raffle_id=r.id, details=f'Розыгрыш «{r.name}» восстановлен из архива')
    return raffle_out(db, r)


@router.delete("/{rid}")
def delete_raffle(rid: int, confirm_name: str, db: Session = Depends(get_db),
                  admin: Admin = Depends(get_current_admin)):
    """Полное удаление только по точному подтверждению названием (защита от случайной потери)."""
    r = db.get(Raffle, rid)
    if not r:
        raise HTTPException(404, "Розыгрыш не найден.")
    if confirm_name.strip() != r.name.strip():
        raise HTTPException(400, "Подтверждение не совпадает: введите точное название розыгрыша.")
    # История сохраняётся отдельно: сначала делаем автоматический бэкап
    from ..services.backup import create_backup
    create_backup(db, kind="auto", note=f"Перед удалением розыгрыша «{r.name}»",
                  admin_username=admin.username)
    name = r.name
    db.delete(r)
    db.commit()
    log(db, "delete_raffle", admin_username=admin.username, entity_type="raffle",
        entity_id=rid, details=f'Удалён розыгрыш «{name}» (создана резервная копия)')
    return {"ok": True}


@router.get("/stats/dashboard")
def dashboard(db: Session = Depends(get_db),
              admin: Admin = Depends(get_current_admin)):
    raffles_total = db.query(func.count(Raffle.id)).scalar() or 0
    raffles_active = db.query(func.count(Raffle.id)).filter(
        Raffle.status == "active").scalar() or 0
    participants_total = db.query(func.count(Participant.id)).scalar() or 0
    tickets_total = db.query(func.count(Ticket.id)).scalar() or 0
    tickets_active = db.query(func.count(Ticket.id)).join(
        Participant, Ticket.participant_id == Participant.id).filter(
            Ticket.is_active.is_(True),
            Participant.is_active.is_(True),
        ).scalar() or 0
    recent_draws = (db.query(Draw).order_by(Draw.conducted_at.desc()).limit(8).all())
    out = []
    for d in recent_draws:
        r = db.get(Raffle, d.raffle_id)
        out.append({
            "id": d.id,
            "raffle_id": d.raffle_id,
            "raffle_name": r.name if r else "(удалён)",
            "conducted_at": fmt_dt(d.conducted_at),
            "winners_count": len(d.winners),
            "summary": d.result_summary,
        })
    return {
        "raffles_total": raffles_total,
        "raffles_active": raffles_active,
        "participants_total": participants_total,
        "tickets_total": tickets_total,
        "tickets_active": tickets_active,
        "recent_draws": out,
    }
