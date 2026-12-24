from datetime import date
from decimal import Decimal, InvalidOperation

MARKETPLACES = ["Ozon", "WB"]
MIN_DAY = date(2020, 1, 1)
MAX_QTY = 1_000_000
MAX_RUB = 100_000_000
MAX_QUESTION = 1000


class FormError(Exception):
    pass


def parse_choice(text: str, choices: list[str], field: str) -> str:
    if text not in choices:
        raise FormError(f"{field}: выберите из списка")
    return text


def parse_day(text: str, field: str) -> date:
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise FormError(f"{field}: укажите дату") from None
    if day < MIN_DAY:
        raise FormError(f"{field}: дата должна быть не раньше {MIN_DAY:%d.%m.%Y}")
    return day


def parse_question(text: str) -> str:
    question = text.strip()
    if not 1 <= len(question) <= MAX_QUESTION:
        raise FormError(f"Напишите вопрос длиной до {MAX_QUESTION} знаков")
    return question


def parse_qty(text: str) -> int:
    try:
        qty = int(text)
    except ValueError:
        raise FormError("Количество: укажите целое число") from None
    if not 1 <= qty <= MAX_QTY:
        raise FormError(f"Количество: укажите число от 1 до {MAX_QTY}")
    return qty


def parse_money(text: str, field: str) -> int:
    """Рубли из формы в копейки"""
    try:
        rub = Decimal(text.replace(",", ".").replace(" ", "").replace("\u00a0", ""))
    except InvalidOperation:
        raise FormError(f"{field}: укажите сумму в рублях") from None
    if not rub.is_finite() or not 0 <= rub <= MAX_RUB:
        raise FormError(f"{field}: укажите сумму от 0 до {MAX_RUB} ₽")
    kop = rub * 100
    if kop != int(kop):
        raise FormError(f"{field}: не больше двух знаков после запятой")
    return int(kop)
