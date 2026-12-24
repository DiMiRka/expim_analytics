import json
from decimal import Decimal
from pathlib import Path
from typing import Any

MOCK_API = Path(__file__).with_name("mock_api")


def fetch(marketplace: str, corrected: bool) -> Any:
    """Имитация API: ответ площадки из файла. При реальной интеграции здесь будет HTTP-запрос"""
    suffix = "_corrected" if corrected else ""
    text = (MOCK_API / f"{marketplace.lower()}{suffix}.json").read_text(encoding="utf-8")
    return json.loads(text, parse_float=Decimal)
