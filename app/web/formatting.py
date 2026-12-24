from datetime import date
from decimal import Decimal

EXPENSE_NAMES = {"commission": "Комиссия", "logistics": "Логистика", "ads": "Реклама"}


def money(kop: int) -> str:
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
