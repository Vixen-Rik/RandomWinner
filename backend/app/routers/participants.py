"""Управление участниками и номерками. Ключевая логика проверки дубликатов."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.exc import IntegrityError
from ..database import get_db
from ..models import Raffle, Participant, Ticket, Admin
from ..services.auth import get_current_admin
from ..services.audit import log
from ..services.utils import normalize_phone, validate_ticket_number, fmt_dt, ticket_sort_key

router = APIRouter(prefix="/api/raffles/{rid}/participants", tags=["participants"])


class ParticipantIn(BaseModel):
    ticket_number: str = Field(min_length=1, max_length=32)
    full_name: str = Field(min_length=2, max_length=200)
    phone: str = Field(min_length=5, max_length=32)
    comment: str = Field(default="", max_length=2000)
    # Подтверждение администратора: телефон уже есть в розыгрыше,
    # но человек имеет право купить несколько номерков
    allow_duplicate_phone: bool = False


class ParticipantUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    comment: str | None = Field(default=None, max_length=2000)
    allow_duplicate_phone: bool = False


def _participant_brief(p: Participant) -> dict:
    return {
        "id": p.id,
        "full_name": p.full_name,
        "phone": p.phone,
        "tickets": sorted([t.number for t in p.tickets], key=ticket_sort_key),
        "registered_at": fmt_dt(p.registered_at),
    }


def _check_raffle(db: Session, rid: int) -> Raffle:
    r = db.get(Raffle, rid)
    if not r:
        raise HTTPException(404, "Розыгрыш не найден.")
    return r


@router.post("")
def add_participant(rid: int, body: ParticipantIn, db: Session = Depends(get_db),
                    admin: Admin = Depends(get_current_admin)):
    """Добавление участника с новым номерком (или ещё одного номерка существующему)."""
    raffle = _check_raffle(db, rid)
    try:
        number = validate_ticket_number(body.ticket_number)
    except ValueError as e:
        raise HTTPException(422, str(e))
    full_name = body.full_name.strip()
    phone = body.phone.strip()
    pn = normalize_phone(phone)
    if len(pn) < 5:
        raise HTTPException(422, "Некорректный номер телефона.")

    # --- Сценарий 1: повторный номерок → полный запрет ---
    existing_ticket = db.query(Ticket).filter(
        Ticket.raffle_id == rid, Ticket.number == number).first()
    if existing_ticket:
        p = existing_ticket.participant
        raise HTTPException(409, detail={
            "code": "DUPLICATE_TICKET",
            "message": f"Внимание! Номерок {number} уже зарегистрирован в этом розыгрыше. Проверьте информацию об участнике.",
            "existing": {
                "ticket_number": number,
                "ticket_active": existing_ticket.is_active,
                "participant": _participant_brief(p),
            },
        })

    # --- Сценарий 2: повторный телефон → предупреждение + подтверждение ---
    dup_people = db.query(Participant).filter(
        Participant.raffle_id == rid,
        Participant.phone_normalized == pn).all()
    if dup_people and not body.allow_duplicate_phone:
        raise HTTPException(409, detail={
            "code": "DUPLICATE_PHONE",
            "message": "Внимание! Этот телефон уже зарегистрирован в данном розыгрыше. Если участник приобретает ещё один номерок, подтвердите добавление.",
            "matches": [_participant_brief(p) for p in dup_people],
        })

    # Переиспользуем карточку участника при подтверждённом дубле телефона
    participant = dup_people[0] if dup_people else None
    try:
        if participant is None:
            participant = Participant(
                raffle_id=rid, full_name=full_name, phone=phone,
                phone_normalized=pn, comment=body.comment.strip())
            db.add(participant)
            db.flush()
        ticket = Ticket(raffle_id=rid, participant_id=participant.id, number=number)
        db.add(ticket)
        db.commit()
    except IntegrityError:
        # Страховка на уровне БД (UNIQUE raffle_id+number) при гонке потоков
        db.rollback()
        raise HTTPException(409, detail={
            "code": "DUPLICATE_TICKET",
            "message": f"Внимание! Номерок {number} уже зарегистрирован в этом розыгрыше (проверка на уровне базы данных).",
        })
    db.refresh(participant)
    log(db, "add_participant", admin_username=admin.username, entity_type="participant",
        entity_id=participant.id, raffle_id=rid,
        details=f'Номерок {number}: {full_name}, {phone}'
                + (' (повторный телефон, подтверждено)' if len(dup_people) else ''))
    return {
        "participant": _participant_brief(participant),
        "ticket": {"id": ticket.id, "number": number, "is_active": True},
        "was_existing_participant": bool(dup_people),
    }


@router.get("")
def list_participants(rid: int, search: str = Query(default="", max_length=200),
                      sort: str = Query(default="ticket_asc", max_length=20),
                      page: int = Query(default=1, ge=1),
                      per_page: int = Query(default=50, ge=1, le=200),
                      db: Session = Depends(get_db),
                      admin: Admin = Depends(get_current_admin)):
    """Список участников (по одному вхождению на участника) с поиском/сортировкой/пагинацией."""
    _check_raffle(db, rid)
    allowed_sorts = {"ticket_asc", "ticket_desc", "date_asc", "date_desc", "name_asc"}
    if sort not in allowed_sorts:
        raise HTTPException(422, "Недопустимый параметр сортировки.")
    # Load tickets in one additional query instead of one query per participant.
    parts = (db.query(Participant)
             .options(selectinload(Participant.tickets))
             .filter(Participant.raffle_id == rid).all())
    s = search.strip().lower()
    rows = []
    for p in parts:
        tickets_sorted = sorted(p.tickets, key=lambda t: ticket_sort_key(t.number))
        nums = [t.number for t in tickets_sorted]
        row = {
            "id": p.id,
            "full_name": p.full_name,
            "phone": p.phone,
            "comment": p.comment or "",
            "registered_at": fmt_dt(p.registered_at),
            "is_active": p.is_active,
            "tickets": [{"id": t.id, "number": t.number, "is_active": t.is_active,
                         "created_at": fmt_dt(t.created_at)} for t in tickets_sorted],
            "ticket_numbers": nums,
            "primary_ticket": nums[0] if nums else "",
            "active_count": sum(1 for t in p.tickets if t.is_active) if p.is_active else 0,
        }
        if s:
            hay = " ".join([p.full_name.lower(), p.phone, p.phone_normalized] +
                           [n.lower() for n in nums])
            if s not in hay:
                continue
        rows.append(row)

    def key_ticket_asc(r): return ticket_sort_key(r["primary_ticket"] or "")
    if sort == "ticket_asc":
        rows.sort(key=key_ticket_asc)
    elif sort == "ticket_desc":
        rows.sort(key=key_ticket_asc, reverse=True)
    elif sort == "date_asc":
        rows.sort(key=lambda r: r["registered_at"])
    elif sort == "date_desc":
        rows.sort(key=lambda r: r["registered_at"], reverse=True)
    elif sort == "name_asc":
        rows.sort(key=lambda r: r["full_name"].lower())

    total = len(rows)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(1, page), pages)
    start = (page - 1) * per_page
    stats = {
        "participants_total": len(parts),
        "tickets_total": sum(len(p.tickets) for p in parts),
        "tickets_active": sum(sum(1 for t in p.tickets if t.is_active) for p in parts if p.is_active),
        "tickets_cancelled": sum(sum(1 for t in p.tickets if not t.is_active) for p in parts),
    }
    return {"rows": rows[start:start + per_page], "total": total, "page": page,
            "pages": pages, "per_page": per_page, "stats": stats}


@router.get("/{pid}")
def get_participant(rid: int, pid: int, db: Session = Depends(get_db),
                    admin: Admin = Depends(get_current_admin)):
    p = db.get(Participant, pid)
    if not p or p.raffle_id != rid:
        raise HTTPException(404, "Участник не найден.")
    wins = []
    from ..models import Draw, DrawWinner
    wids = [w.id for w in db.query(DrawWinner).join(Draw).filter(
        Draw.raffle_id == rid, DrawWinner.participant_id == pid).all()]
    for w in db.query(DrawWinner).filter(DrawWinner.id.in_(wids)).all():
        d = db.get(Draw, w.draw_id)
        wins.append({"draw_id": w.draw_id, "place": w.place,
                     "ticket_number": w.ticket_number,
                     "conducted_at": fmt_dt(d.conducted_at) if d else ""})
    return {
        **_participant_brief(p),
        "comment": p.comment or "",
        "is_active": p.is_active,
        "tickets": [{"id": t.id, "number": t.number, "is_active": t.is_active,
                     "created_at": fmt_dt(t.created_at)}
                    for t in sorted(p.tickets, key=lambda t: ticket_sort_key(t.number))],
        "wins": wins,
    }


class TicketCancelIn(BaseModel):
    cancel: bool


@router.patch("/{pid}/tickets/{tid}")
def update_ticket(rid: int, pid: int, tid: int, body: TicketCancelIn,
                  db: Session = Depends(get_db),
                  admin: Admin = Depends(get_current_admin)):
    """Отмена / возврат в строй номерка. История проведённых розыгрышей не затрагивается."""
    t = db.get(Ticket, tid)
    if not t or t.participant_id != pid or t.raffle_id != rid:
        raise HTTPException(404, "Номерок не найден.")
    t.is_active = body.cancel is False
    db.commit()
    log(db, "cancel_ticket" if body.cancel else "restore_ticket",
        admin_username=admin.username, entity_type="ticket", entity_id=t.id,
        raffle_id=rid,
        details=f'Номерок {t.number} ({"отменён" if body.cancel else "восстановлен"})')
    return {"ok": True, "is_active": t.is_active}


@router.put("/{pid}")
def edit_participant(rid: int, pid: int, body: ParticipantUpdate,
                     db: Session = Depends(get_db),
                     admin: Admin = Depends(get_current_admin)):
    p = db.get(Participant, pid)
    if not p or p.raffle_id != rid:
        raise HTTPException(404, "Участник не найден.")
    if body.phone is not None and body.phone.strip():
        pn = normalize_phone(body.phone)
        if len(pn) < 5:
            raise HTTPException(422, "Некорректный номер телефона.")
        clash = db.query(Participant).filter(
            Participant.raffle_id == rid,
            Participant.phone_normalized == pn,
            Participant.id != pid).all()
        if clash and not body.allow_duplicate_phone:
            raise HTTPException(409, detail={
                "code": "DUPLICATE_PHONE",
                "message": "Такой телефон уже есть у другого участника этого розыгрыша. Подтвердите изменение или исправьте номер.",
                "matches": [_participant_brief(x) for x in clash],
            })
        p.phone = body.phone.strip()
        p.phone_normalized = pn
    if body.full_name is not None and len(body.full_name.strip()) >= 2:
        p.full_name = body.full_name.strip()
    if body.comment is not None:
        p.comment = body.comment.strip()
    db.commit()
    log(db, "edit_participant", admin_username=admin.username,
        entity_type="participant", entity_id=p.id, raffle_id=rid,
        details=f'Изменён участник: {p.full_name}, {p.phone}')
    return _participant_brief(p)


@router.patch("/{pid}/active")
def set_participant_active(rid: int, pid: int, active: bool,
                           db: Session = Depends(get_db),
                           admin: Admin = Depends(get_current_admin)):
    """Снять/вернуть участника (все его номерки перестают/начинают участвовать)."""
    p = db.get(Participant, pid)
    if not p or p.raffle_id != rid:
        raise HTTPException(404, "Участник не найден.")
    p.is_active = active
    db.commit()
    log(db, "deactivate_participant" if not active else "activate_participant",
        admin_username=admin.username, entity_type="participant", entity_id=p.id,
        raffle_id=rid, details=f'{p.full_name}: {"снят с участия" if not active else "вернут в участие"}')
    return {"ok": True, "is_active": p.is_active}


@router.delete("/{pid}")
def delete_participant(rid: int, pid: int, db: Session = Depends(get_db),
                       admin: Admin = Depends(get_current_admin)):
    """Полное удаление участника запрещено, если по нему были результаты; иначе — отмена."""
    p = db.get(Participant, pid)
    if not p or p.raffle_id != rid:
        raise HTTPException(404, "Участник не найден.")
    from ..models import DrawWinner
    had_wins = db.query(DrawWinner).filter(DrawWinner.participant_id == pid).first()
    if had_wins:
        raise HTTPException(400, "Нельзя удалить участника, побеждавшего в розыгрыше — это исказит историю. Используйте снятие с участия.")
    name = p.full_name
    db.delete(p)  # каскадно удалятся его номерки
    db.commit()
    log(db, "delete_participant", admin_username=admin.username,
        entity_type="participant", entity_id=pid, raffle_id=rid,
        details=f'Удалён участник {name} без побед')
    return {"ok": True}
