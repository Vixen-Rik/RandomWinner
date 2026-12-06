"""Полезные функции: нормализация телефонов, маскирование, валидация."""
import re


def normalize_phone(phone: str) -> str:
    """Оставляет только цифры; ведущий 8 заменяется на 7 (единый формат РФ)."""
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("8") and len(digits) == 11:
        digits = "7" + digits[1:]
    return digits


def mask_phone(phone: str) -> str:
    """+7 900 ***-**-45 — маскирование для публичного отображения."""
    d = normalize_phone(phone)
    if len(d) < 4:
        return "***"
    last2 = d[-2:]
    if len(d) >= 11:
        return f"+{d[0]} {d[1:4]} ***-**-{last2}"
    return "*" * (len(d) - 2) + d[-2:]


def validate_ticket_number(num: str) -> str:
    num = (num or "").strip()
    if not num:
        raise ValueError("Номерок не может быть пустым.")
    if len(num) > 32:
        raise ValueError("Номерок слишком длинный (макс. 32 символа).")
    if not re.fullmatch(r"[0-9A-Za-z\-А-Яа-яЁё_. ]+", num):
        raise ValueError("Недопустимые символы в номерке.")
    return num


def ticket_sort_key(num: str):
    """Сортировка номерков: сначала числовые по значению, затем текстовые."""
    core = re.sub(r"\D", "", num)
    if core:
        return (0, int(core), num)
    return (1, 0, num)


def fmt_dt(dt) -> str:
    if dt is None:
        return ""
    # SQLite хранит naive datetime (UTC)
    return dt.strftime("%Y-%m-%d %H:%M:%S") if hasattr(dt, "strftime") else str(dt)


def spreadsheet_safe_text(value) -> str:
    """Return text safe to open in spreadsheet software.

    Prefix formula-triggering user text with an apostrophe to prevent CSV/XLSX
    formula injection. Values are exported as text, preserving phone numbers
    and ticket identifiers (including leading zeroes).
    """
    text = "" if value is None else str(value)
    probe = text.lstrip(" \\t\\r\\n")
    if probe.startswith(("=", "+", "-", "@", "\\t", "\\r", "\\n")):
        return "'" + text
    return text
