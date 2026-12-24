import re
from collections.abc import Iterator
from typing import Any

FIGURE = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,](\d+))?[ \u00a0\u202f]*(₽|руб|%)"
)


def missing_figures(answer: str, reports: list[dict[str, Any]]) -> list[str]:
    """Суммы и проценты из ответа, которых нет в отчётах. Округление до меньшего числа знаков допустимо"""
    known = [number for report in reports for number in _numbers(report)]
    missing = []
    for match in FIGURE.finditer(answer):
        whole, fraction, _ = match.groups()
        value = float(re.sub(r"\D", "", whole) + "." + (fraction or "0"))
        half = 0.5 / 10 ** len(fraction or "")
        if not any(abs(number - value) <= half + 1e-9 for number in known):
            missing.append(match.group().strip())
    return list(dict.fromkeys(missing))


def _numbers(value: Any) -> Iterator[float]:
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _numbers(item)
    elif isinstance(value, int | float) and not isinstance(value, bool):
        yield abs(value)
