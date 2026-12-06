"""Проведение розыгрышей, история результатов, протоколы."""
import io
import csv
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import Raffle, Participant, Ticket, Draw, DrawWinner, Admin
from ..services.auth import get_current_admin
from ..services.draw_engine import conduct_draw
from ..services.utils import mask_phone, fmt_dt, spreadsheet_safe_text

router = APIRouter(prefix="/api", tags=["draws"])


class DrawIn(BaseModel):
    winners_count: int
    unique_winner_per_person: bool = True


def _draw_out(db: Session, d: Draw, masked=True) -> dict:
    r = db.get(Raffle, d.raffle_id)
    return {
        "id": d.id,
        "raffle_id": d.raffle_id,
        "raffle_name": r.name if r else "(удалён)",
        "conducted_at": fmt_dt(d.conducted_at),
        "winners_count_requested": d.winners_count_requested,
        "unique_winner_per_person": d.unique_winner_per_person,
        "participants_count": d.participants_count,
        "tickets_count": d.tickets_count,
        "rng_method": d.rng_method,
        "seed_hash": d.seed_hash,
        "winners": [{
            "place": w.place,
            "ticket_number": w.ticket_number,
            "full_name": w.full_name,
            "phone_masked": mask_phone(w.phone),
            "phone": ("" if masked else w.phone),
        } for w in sorted(d.winners, key=lambda x: x.place)],
    }


@router.post("/raffles/{rid}/draw")
def run_draw(rid: int, body: DrawIn, db: Session = Depends(get_db),
             admin: Admin = Depends(get_current_admin)):
    r = db.get(Raffle, rid)
    if not r:
        raise HTTPException(404, "Розыгрыш не найден.")
    if r.status == "archived":
        raise HTTPException(400, "Нельзя провести розыгрыш в архиве. Сначала восстановите розыгрыш из архива.")
    try:
        d = conduct_draw(db, rid, body.winners_count,
                         body.unique_winner_per_person, admin.username)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _draw_out(db, d)


@router.get("/raffles/{rid}/draws")
def draw_history(rid: int, db: Session = Depends(get_db),
                 admin: Admin = Depends(get_current_admin)):
    if not db.get(Raffle, rid):
        raise HTTPException(404, "Розыгрыш не найден.")
    ds = db.query(Draw).filter(Draw.raffle_id == rid).order_by(Draw.conducted_at.desc()).all()
    return [_draw_out(db, d) for d in ds]


@router.get("/draws/{draw_id}")
def draw_detail(draw_id: int, db: Session = Depends(get_db),
                admin: Admin = Depends(get_current_admin)):
    d = db.get(Draw, draw_id)
    if not d:
        raise HTTPException(404, "Розыгрыш (запуск) не найден.")
    return _draw_out(db, d, masked=False)  # админу — полные данные; маскирование на UI/протоколе


@router.get("/draws/{draw_id}/protocol")
def draw_protocol(draw_id: int, db: Session = Depends(get_db),
                  admin: Admin = Depends(get_current_admin)):
    """Скачиваемый текстовый протокол проведения розыгрыша."""
    d = db.get(Draw, draw_id)
    if not d:
        raise HTTPException(404, "Розыгрыш (запуск) не найден.")
    r = db.get(Raffle, d.raffle_id)
    lines = [
        "ПРОТОКОЛ ПРОВЕДЕНИЯ РОЗЫГРЫША",
        "=" * 50,
        f"Организатор: Aroma Shopping",
        f"Розыгрыш: {r.name if r else '(удалён)'}",
        f"Дата и время проведения: {fmt_dt(d.conducted_at)}",
        f"Запрошено победителей: {d.winners_count_requested}",
        f"Ограничение «одна победа на участника»: {'да' if d.unique_winner_per_person else 'нет'}",
        f"Участников на момент запуска: {d.participants_count}",
        f"Активных номерков на момент запуска: {d.tickets_count}",
        f"Механизм выбора: {d.rng_method}",
        f"Отпечаток случайности (audit hash): {d.seed_hash}",
        "-" * 50,
        "РЕЗУЛЬТАТЫ:",
    ]
    for w in sorted(d.winners, key=lambda x: x.place):
        lines.append(f"{w.place} место | Номерок: {w.ticket_number} | {w.full_name} | {mask_phone(w.phone)}")
    lines += ["-" * 50,
              "Документ сформирован автоматически. Телефоны маскированы.",
              f"Подпись комиссии: ______________________"]
    text = "\n".join(lines)
    buf = io.BytesIO(text.encode("utf-8-sig"))
    return StreamingResponse(buf, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition":
                                      f"attachment; filename=protocol_draw_{draw_id}.txt"})


@router.get("/draws/{draw_id}/results.csv")
def draw_results_csv(draw_id: int, db: Session = Depends(get_db),
                     admin: Admin = Depends(get_current_admin)):
    d = db.get(Draw, draw_id)
    if not d:
        raise HTTPException(404, "Розыгрыш (запуск) не найден.")
    text_buffer = io.StringIO()
    writer = csv.writer(text_buffer, delimiter=";")
    writer.writerow(["Место", "Номерок", "ФИО", "Телефон (маскир.)"])
    for w in sorted(d.winners, key=lambda x: x.place):
        writer.writerow([spreadsheet_safe_text(v) for v in (
            w.place, w.ticket_number, w.full_name, mask_phone(w.phone)
        )])
    buf = io.BytesIO(text_buffer.getvalue().encode("utf-8-sig"))
    return StreamingResponse(buf, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition":
                                      f"attachment; filename=results_draw_{draw_id}.csv"})
