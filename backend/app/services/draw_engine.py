"""Механизм проведения розыгрыша.

Требования:
- Криптографически стойкая случайность (secrets.SystemRandom), НЕ Math.random().
- Fisher-Yates (полное перемешивание) для равных шансов каждого номерка.
- Один номерок не может выиграть дважды в рамках запуска (уникальность выборки).
- Опция «один победитель — одна победа»: после победы участника его остальные
  номерки исключаются из текущего запуска.
- Отменённые номерки (is_active=False) и участники, снятые с участия, не участвуют.
- Результаты сохраняются в транзакции; история не перезаписывается.
"""
import hashlib
import secrets
from sqlalchemy.orm import Session
from ..models import Ticket, Participant, Draw, DrawWinner
from .audit import log


def conduct_draw(db: Session, raffle_id: int, winners_count: int,
                 unique_winner_per_person: bool, admin_username: str) -> Draw:
    """Проводит розыгрыш. Возвращает сохранённый объект Draw.
    Бросает ValueError с русскоязычным сообщением при некорректных входных данных."""
    if winners_count < 1:
        raise ValueError("Количество победителей должно быть не меньше 1.")
    if winners_count > 1000:
        raise ValueError("Слишком большое количество победителей (макс. 1000).")

    # Кандидаты: активные номерки активных участников
    tickets = (
        db.query(Ticket)
        .join(Participant, Ticket.participant_id == Participant.id)
        .filter(
            Ticket.raffle_id == raffle_id,
            Ticket.is_active.is_(True),
            Participant.is_active.is_(True),
        )
        .all()
    )
    participants_total = (
        db.query(Participant)
        .filter(Participant.raffle_id == raffle_id, Participant.is_active.is_(True))
        .count()
    )
    if not tickets:
        raise ValueError("В розыгрыше нет ни одного активного номерка. Добавьте участников или проверьте, что номерки не отменены.")

    unique_people = len({t.participant_id for t in tickets})
    max_possible = unique_people if unique_winner_per_person else len(tickets)
    if winners_count > max_possible:
        raise ValueError(
            f"Недостаточно участников: запрошено {winners_count} победителей, "
            f"но доступно только {max_possible} "
            + ("уникальных участников (включено ограничение «одна победа на человека»)."
               if unique_winner_per_person else "активных номерков.")
        )

    # --- Криптостойкое перемешивание (Fisher-Yates через secrets) ---
    rng = secrets.SystemRandom()
    ids = [t.id for t in tickets]
    snapshot = "|".join(str(i) for i in ids)
    seed_hash = hashlib.sha256((snapshot + secrets.token_hex(32)).encode()).hexdigest()[:32]

    # Перемешивание
    arr = list(ids)
    for i in range(len(arr) - 1, 0, -1):
        j = rng.randint(0, i)
        arr[i], arr[j] = arr[j], arr[i]

    by_id = {t.id: t for t in tickets}
    chosen: list[Ticket] = []
    used_participants: set[int] = set()
    for tid in arr:
        t = by_id[tid]
        if unique_winner_per_person and t.participant_id in used_participants:
            continue
        chosen.append(t)
        used_participants.add(t.participant_id)
        if len(chosen) == winners_count:
            break

    if len(chosen) < winners_count:
        raise ValueError(f"Не удалось выбрать {winners_count} победителей: недостаточно доступных номерков.")

    # --- Сохранение в транзакции ---
    try:
        draw = Draw(
            raffle_id=raffle_id,
            winners_count_requested=winners_count,
            unique_winner_per_person=unique_winner_per_person,
            participants_count=participants_total,
            tickets_count=len(tickets),
            seed_hash=seed_hash,
        )
        db.add(draw)
        db.flush()
        names = []
        for place, t in enumerate(chosen, start=1):
            p = t.participant
            db.add(DrawWinner(
                draw_id=draw.id,
                ticket_id=t.id,
                participant_id=p.id,
                place=place,
                ticket_number=t.number,
                full_name=p.full_name,
                phone=p.phone,
            ))
            names.append(f"{place}. №{t.number} — {p.full_name}")
        draw.result_summary = "; ".join(names)
        db.commit()
    except Exception:
        db.rollback()
        raise

    log(db, "conduct_draw", admin_username=admin_username,
        entity_type="draw", entity_id=draw.id, raffle_id=raffle_id,
        details=f"Победителей: {len(chosen)} из {len(tickets)} номерков; "
                f"ограничение одной победы: {unique_winner_per_person}; hash={seed_hash}")
    return draw
