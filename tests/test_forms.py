import pytest

from app.web.forms import FormError, parse_money


@pytest.mark.parametrize(
    ("rub", "kop"), [("1500", 150_000), ("0.1", 10), ("1 500,50", 150_050), ("0", 0)]
)
def test_money_is_parsed_to_kopecks(rub, kop):
    assert parse_money(rub, "Цена") == kop


@pytest.mark.parametrize("rub", ["", "abc", "1.005", "NaN", "Infinity", "-1", "1e20"])
def test_wrong_money_is_rejected(rub):
    with pytest.raises(FormError):
        parse_money(rub, "Цена")
