"""Экспорт/импорт участников (CSV и Excel). Импорт с предпросмотром дубликатов."""
import io
import csv
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import Raffle, Participant, Ticket, Admin
from ..services.auth import get_current_admin
from ..services.audit import log
from ..services.utils import normalize_phone, fmt_dt, validate_ticket_number, spreadsheet_safe_text

MAX_IMPORT_SIZE_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 50_000

router = APIRouter(prefix="/api/raffles/{rid}", tags=["io"])


@router.get("/export/participants.csv")
def export_csv(rid: int, db: Session = Depends(get_db),
               admin: Admin = Depends(get_current_admin)):
    if not db.get(Raffle, rid):
        raise HTTPException(404, "Розыгрыш не найден.")
    parts = db.query(Participant).filter(Participant.raffle_id == rid).all()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Номерок", "ФИО", "Телефон", "Дата регистрации", "Статус", "Комментарий"])
    for p in parts:
        for t in p.tickets:
            w.writerow([spreadsheet_safe_text(v) for v in (
                t.number, p.full_name, p.phone, fmt_dt(p.registered_at),
                "активен" if (t.is_active and p.is_active) else "отменён",
                p.comment or "",
            )])
    data = buf.getvalue().encode("utf-8-sig")
    return StreamingResponse(io.BytesIO(data), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f"attachment; filename=participants_{rid}.csv"})


@router.get("/export/participants.xlsx")
def export_xlsx(rid: int, db: Session = Depends(get_db),
                admin: Admin = Depends(get_current_admin)):
    if not db.get(Raffle, rid):
        raise HTTPException(404, "Розыгрыш не найден.")
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Участники"
    ws.append(["Номерок", "ФИО", "Телефон", "Дата регистрации", "Статус", "Комментарий"])
    parts = db.query(Participant).filter(Participant.raffle_id == rid).all()
    for p in parts:
        for t in p.tickets:
            ws.append([spreadsheet_safe_text(v) for v in (
                t.number, p.full_name, p.phone, fmt_dt(p.registered_at),
                "активен" if (t.is_active and p.is_active) else "отменён",
                p.comment or "",
            )])
            # Treat every exported field as text to preserve identifiers/phones.
            for cell in ws[ws.max_row]:
                cell.number_format = "@"
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return StreamingResponse(out,
                             media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f"attachment; filename=participants_{rid}.xlsx"})


def _parse_upload(content: bytes, filename: str) -> list[list[str]]:
    """Возвращает строки [номерок, фио, телефон, комментарий] без заголовка."""
    name = (filename or "").lower()
    rows: list[list[str]] = []
    if name.endswith(".xlsx"):
        from openpyxl import load_workbook
        try:
            wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except Exception as exc:
            raise ValueError("Файл Excel повреждён или имеет неподдерживаемый формат.") from exc
        try:
            ws = wb.active
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= MAX_IMPORT_ROWS:
                    raise ValueError(f"В файле слишком много строк (максимум {MAX_IMPORT_ROWS}).")
                vals = [("" if c is None else str(c)).strip() for c in row[:4]]
                if i == 0 and vals and vals[0].lower() in ("номерок", "ticket", "№"):
                    continue
                if any(vals):
                    rows.append(vals + [""] * (4 - len(vals)))
        finally:
            wb.close()
    elif name.endswith(".csv"):
        decoded = None
        for enc in ("utf-8-sig", "cp1251", "utf-8"):
            try:
                decoded = content.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if decoded is None:
            raise ValueError("Не удалось определить кодировку CSV-файла (поддерживаются UTF-8, CP1251).")
        sample = decoded[:4096]
        delim = ";" if sample.count(";") >= sample.count(",") else ","
        reader = csv.reader(io.StringIO(decoded), delimiter=delim)
        for i, row in enumerate(reader):
            if i > MAX_IMPORT_ROWS:
                raise ValueError(f"В файле слишком много строк (максимум {MAX_IMPORT_ROWS}).")
            vals = [(c or "").strip() for c in row[:4]]
            if i == 0 and vals and vals[0].lower() in ("номерок", "ticket", "№"):
                continue
            if any(vals):
                rows.append(vals + [""] * (4 - len(vals)))
    else:
        raise ValueError("Поддерживаются только файлы CSV и XLSX.")
    return rows


async def _read_import_file(file: UploadFile) -> bytes:
    """Read at most the configured upload limit plus one byte."""
    try:
        content = await file.read(MAX_IMPORT_SIZE_BYTES + 1)
    finally:
        await file.close()
    if len(content) > MAX_IMPORT_SIZE_BYTES:
        raise HTTPException(413, "Файл слишком большой (макс. 10 МБ).")
    return content


def _preview_import(db: Session, rid: int, rows: list[list[str]]) -> dict:
    existing_tickets = {t.number for t in db.query(Ticket).filter(Ticket.raffle_id == rid).all()}
    existing_phones = {}
    for p in db.query(Participant).filter(Participant.raffle_id == rid).all():
        existing_phones.setdefault(p.phone_normalized, []).append(p)
    seen_in_file: dict[str, int] = {}
    items = []
    ok_count = dup_ticket = dup_phone = invalid = 0
    for idx, (num, fname, phone, comment) in enumerate(rows, start=1):
        status = "ok"
        messages = []
        try:
            num = validate_ticket_number(num)
        except ValueError as e:
            invalid += 1
            items.append({"row": idx, "ticket": num, "name": fname, "phone": phone,
                          "status": "invalid", "messages": [str(e)]})
            continue
        pn = normalize_phone(phone)
        if len(pn) < 5:
            invalid += 1
            items.append({"row": idx, "ticket": num, "name": fname, "phone": phone,
                          "status": "invalid", "messages": ["Некорректный телефон."]})
            continue
        if not fname or len(fname) < 2:
            invalid += 1
            items.append({"row": idx, "ticket": num, "name": fname, "phone": phone,
                          "status": "invalid", "messages": ["Укажите ФИО (минимум 2 символа)."]})
            continue
        if num in seen_in_file:
            dup_ticket += 1
            items.append({"row": idx, "ticket": num, "name": fname, "phone": phone,
                          "status": "duplicate_ticket",
                          "messages": [f"Дубликат номерка внутри файла (строка {seen_in_file[num]})."]})
            continue
        if num in existing_tickets:
            dup_ticket += 1
            items.append({"row": idx, "ticket": num, "name": fname, "phone": phone,
                          "status": "duplicate_ticket",
                          "messages": [f"Номерок {num} уже зарегистрирован в розыгрыше."]})
            continue
        if pn in existing_phones:
            dup_phone += 1
            who = existing_phones[pn][0]
            tickets = ", ".join(t.number for t in who.tickets)
            items.append({"row": idx, "ticket": num, "name": fname, "phone": phone,
                          "status": "duplicate_phone",
                          "messages": [f"Телефон уже есть: {who.full_name} (номерки: {tickets}). Будет добавлен ещё один номерок этому участнику."]})
            seen_in_file[num] = idx
            continue
        seen_in_file[num] = idx
        ok_count += 1
        items.append({"row": idx, "ticket": num, "name": fname, "phone": phone,
                      "status": "ok", "messages": []})
    return {"items": items, "total": len(rows), "ok": ok_count,
            "duplicate_ticket": dup_ticket, "duplicate_phone": dup_phone,
            "invalid": invalid}


@router.post("/import/preview")
async def import_preview(rid: int, file: UploadFile = File(...),
                         db: Session = Depends(get_db),
                         admin: Admin = Depends(get_current_admin)):
    if not db.get(Raffle, rid):
        raise HTTPException(404, "Розыгрыш не найден.")
    content = await _read_import_file(file)
    try:
        rows = _parse_upload(content, file.filename or "")
    except ValueError as e:
        raise HTTPException(422, str(e))
    if not rows:
        raise HTTPException(422, "Файл пуст или не содержит данных. Ожидаются колонки: Номерок;ФИО;Телефон;Комментарий")
    return _preview_import(db, rid, rows)


@router.post("/import/apply")
async def import_apply(rid: int, file: UploadFile = File(...),
                       skip_duplicates: bool = True,
                       db: Session = Depends(get_db),
                       admin: Admin = Depends(get_current_admin)):
    """Применяет импорт. Дубликатные номерки пропускаются; повторные телефоны
    трактуются как «ещё один номерок тому же участнику»."""
    if not db.get(Raffle, rid):
        raise HTTPException(404, "Розыгрыш не найден.")
    content = await _read_import_file(file)
    try:
        rows = _parse_upload(content, file.filename or "")
    except ValueError as e:
        raise HTTPException(422, str(e))
    if not rows:
        raise HTTPException(422, "Файл пуст или не содержит данных.")
    preview = _preview_import(db, rid, rows)
    by_status = {i["row"]: i for i in preview["items"]}

    existing_tickets = {t.number for t in db.query(Ticket).filter(Ticket.raffle_id == rid).all()}
    phones_map: dict[str, Participant] = {}
    for p in db.query(Participant).filter(Participant.raffle_id == rid).all():
        phones_map.setdefault(p.phone_normalized, p)

    added = skipped = 0
    errors = []
    try:
        for idx, (num, fname, phone, comment) in enumerate(rows, start=1):
            item = by_status.get(idx, {})
            st = item.get("status", "invalid")
            if st == "duplicate_ticket" and skip_duplicates:
                skipped += 1
                continue
            if st == "invalid":
                skipped += 1
                errors.append(f"Строка {idx}: {'; '.join(item.get('messages', ['ошибка']))}")
                continue
            try:
                num = validate_ticket_number(num)
            except ValueError:
                skipped += 1
                continue
            pn = normalize_phone(phone)
            if num in existing_tickets:
                skipped += 1
                continue
            p = phones_map.get(pn)
            if p is None:
                p = Participant(raffle_id=rid, full_name=fname, phone=phone,
                                phone_normalized=pn, comment=(comment or ""))
                db.add(p)
                db.flush()
                phones_map[pn] = p
            db.add(Ticket(raffle_id=rid, participant_id=p.id, number=num))
            existing_tickets.add(num)
            added += 1
        db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(500, f"Импорт отменён, база не изменена: {e}")
    log(db, "import_participants", admin_username=admin.username,
        entity_type="raffle", entity_id=rid, raffle_id=rid,
        details=f"Импортировано {file.filename}: добавлено {added}, пропущено {skipped}")
    return {"added": added, "skipped": skipped, "errors": errors[:50],
            "preview_summary": {k: preview[k] for k in ("total", "ok", "duplicate_ticket", "duplicate_phone", "invalid")}}
