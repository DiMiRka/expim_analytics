from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

MOSCOW = ZoneInfo("Europe/Moscow")

EXPENSE_NAMES = {"commission": "Комиссия", "logistics": "Логистика", "ads": "Реклама"}


def money(kop: int | None) -> str:
    if kop is None:
        return "—"
    rub, rest = divmod(abs(kop), 100)
    text = f"{rub:,}".replace(",", "\u00a0")
    if rest:
        text += f",{rest:02d}"
    return f"{'−' if kop < 0 else ''}{text}\u00a0₽"


def percent(value: Decimal | None) -> str:
    if value is None:
        return "—"
    return f"{value:.2f}%".replace(".", ",").replace("-", "−")


def day(value: date) -> str:
    return f"{value:%d.%m.%Y}"


def moment(value: datetime) -> str:
    return f"{value.astimezone(MOSCOW):%d.%m.%Y %H:%M}"
