import json
import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.web.dependencies import get_conn

SALE = {
    "product_id": "1", "marketplace": "WB", "day": "2026-12-08", "qty": "1",
    "unit_price": "2000.50", "commission": "200", "logistics": "50", "ads": "0",
}


@pytest.fixture
def client(conn):
    app.dependency_overrides[get_conn] = lambda: conn
    yield TestClient(app)
    app.dependency_overrides.clear()


def text(response):
    plain = re.sub(r"<[^>]+>", " ", response.text).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", plain)


def test_page_shows_control_figures(client):
    page = text(client.get("/"))

    assert "За период 01.12.2026 – 07.12.2026" in page
    assert "Выручка 6 900 ₽ Себестоимость 4 000 ₽ Расходы 1 290 ₽ Прибыль 1 610 ₽" in page
    assert "23,33%" in page
    assert "Всего в остатках 2 800 ₽" in page


def test_period_filter(client):
    page = text(client.get("/", params={"start": "2026-12-06", "end": "2026-12-07"}))

    assert "Выручка 3 900 ₽ Себестоимость 2 200 ₽ Расходы 740 ₽ Прибыль 960 ₽" in page


def test_wrong_period_is_explained(client):
    response = client.get("/", params={"start": "2026-12-07", "end": "2026-12-01"})

    assert response.status_code == 422
    assert "Начало периода позже конца" in text(response)


def test_details_show_lots_and_expenses(client):
    period = {"start": "2026-12-01", "end": "2026-12-07"}

    sale = text(client.get("/details", params={**period, "sale_id": 1}))
    product = text(client.get("/details", params={**period, "product_id": 1}))
    marketplace = text(client.get("/details", params={**period, "marketplace": "Ozon"}))

    assert "3 000 ₽ − 1 800 ₽ − 550 ₽ = 650 ₽" in sale
    assert "1 шт × 800 ₽, партия от 01.12.2026 800 ₽" in sale
    assert "1 шт × 1 000 ₽, партия от 03.12.2026 1 000 ₽" in sale
    assert "Комиссия 300 ₽ Реклама 150 ₽ Логистика 100 ₽" in sale
    assert "4 500 ₽ − 2 800 ₽ − 850 ₽ = 850 ₽" in product
    assert "5 400 ₽ − 3 000 ₽ − 990 ₽ = 1 410 ₽" in marketplace


def test_new_sale_recalculates_page(client):
    response = client.post("/sales", data=SALE)

    assert response.status_code == 200
    assert "записана" in json.loads(response.headers["HX-Trigger"])["operation-saved"]
    page = text(client.get("/"))
    assert "Выручка 8 900,50 ₽ Себестоимость 5 000 ₽ Расходы 1 540 ₽ Прибыль 2 360,50 ₽" in page
    day = {"start": "2026-12-08", "end": "2026-12-08"}
    assert "Комиссия 200 ₽ Логистика 50 ₽ Реклама 0 ₽" in text(client.get("/details", params=day))


def test_operation_outside_period_is_reported(client):
    response = client.post(
        "/receipts",
        data={"product_id": "1", "day": "2026-12-10", "qty": "1", "unit_cost": "900",
              "start": "2026-12-01", "end": "2026-12-07"},
    )

    assert "вне выбранного периода" in json.loads(response.headers["HX-Trigger"])["operation-saved"]


def test_page_warns_when_figures_do_not_match(client, conn):
    page = text(client.get("/", params={"start": "2026-12-06", "end": "2026-12-07"}))
    assert "✓ Цифры сходятся: закуплено 6 800 ₽, себестоимость проданного 4 000 ₽, остатки 2 800 ₽" in page
    assert "Не принимайте решений" not in page

    conn.execute("DELETE FROM fifo_allocations WHERE sale_id = 3")

    page = text(client.get("/"))
    details = text(client.get("/details", params={"start": "2026-12-07", "end": "2026-12-07"}))
    assert "✗ Цифры не сходятся" in page
    assert "Не принимайте решений" in page
    assert "2 400 ₽ — 440 ₽ — —" in page
    assert "Прибыль —" in details


def test_sync_shows_result_and_journal(client):
    assert "Загрузок ещё не было" in text(client.get("/"))

    response = client.post("/sync", data={"corrected": "false"})

    assert response.headers["HX-Trigger"] == "report-changed"
    assert "Продажа не записана. На 10.12.2026 доступно 0 шт" in text(response)
    page = text(client.get("/"))
    assert "Прибыль 2 290 ₽" in page
    assert "39215400-0004/1482003911 от 10.12.2026" in page


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"qty": "2"}, "На 08.12.2026 доступно 1 шт, для продажи нужно 2 шт"),
        ({"qty": "0"}, "Количество: укажите число от 1"),
        ({"qty": "1.5"}, "Количество: укажите целое число"),
        ({"day": ""}, "Дата: укажите дату"),
        ({"unit_price": "-1"}, "Цена за единицу: укажите сумму от 0"),
        ({"ads": ""}, "Реклама: укажите сумму в рублях"),
        ({"product_id": "99"}, "Товар: выберите из списка"),
        ({"marketplace": "Amazon"}, "Площадка: выберите из списка"),
    ],
)
def test_bad_sale_is_explained_and_not_saved(client, conn, change, message):
    response = client.post("/sales", data=SALE | change)

    assert response.status_code == 422
    assert message in text(response)
    assert 'value="2026-12-08"' in response.text or "day" in change
    assert conn.execute("SELECT count(*) AS n FROM sales").fetchone()["n"] == 3
