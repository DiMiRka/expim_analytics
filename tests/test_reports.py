from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date
from uuid import uuid4

import psycopg
import pytest

from app import reports
from app.db import connect, create_schema
from app.operations import OperationRejected, add_receipt, add_sale
from app.seed import seed

A = 1


def dec(day):
    return date(2026, 12, day)


MONTH = dec(1), dec(31)


@pytest.fixture
def schema():
    name = f"test_{uuid4().hex}"
    with connect() as admin:
        admin.execute(f"CREATE SCHEMA {name}")
        yield name
        admin.execute(f"DROP SCHEMA {name} CASCADE")


@pytest.fixture
def conn(schema):
    with connect(options=f"-c search_path={schema}") as conn:
        create_schema(conn)
        seed(conn)
        yield conn


@pytest.fixture
def second_conn(schema, conn):
    with connect(options=f"-c search_path={schema}") as second:
        yield second


def metrics(row):
    margin = row["margin"]
    return (
        row["revenue_kop"] / 100,
        row["cost_kop"] / 100,
        row["expenses_kop"] / 100,
        row["profit_kop"] / 100,
        margin if margin is None else float(margin),
    )


def all_rows(conn):
    tables = ["products", "receipts", "sales", "sale_expenses", "fifo_allocations"]
    return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in tables}


def stock(conn, as_of):
    return [
        (row["product"], row["left_qty"], row["value_kop"] / 100)
        for row in reports.stock(conn, as_of)
    ]


def test_control_figures(conn):
    assert [(s["marketplace"], s["product"], *metrics(s)) for s in reports.sales(conn, *MONTH)] == [
        ("Ozon", "Товар А", 3000, 1800, 550, 650, 21.67),
        ("WB", "Товар А", 1500, 1000, 300, 200, 13.33),
        ("Ozon", "Товар Б", 2400, 1200, 440, 760, 31.67),
    ]
    assert metrics(reports.totals(conn, *MONTH)) == (6900, 4000, 1290, 1610, 23.33)
    assert {r["product"]: metrics(r) for r in reports.by_product(conn, *MONTH)} == {
        "Товар А": (4500, 2800, 850, 850, 18.89),
        "Товар Б": (2400, 1200, 440, 760, 31.67),
    }
    assert {r["marketplace"]: metrics(r) for r in reports.by_marketplace(conn, *MONTH)} == {
        "Ozon": (5400, 3000, 990, 1410, 26.11),
        "WB": (1500, 1000, 300, 200, 13.33),
    }
    assert [(r["kind"], r["amount_kop"] / 100) for r in reports.expenses_by_kind(conn, *MONTH)] == [
        ("commission", 690),
        ("ads", 330),
        ("logistics", 270),
    ]
    assert stock(conn, dec(31)) == [("Товар А", 1, 1000), ("Товар Б", 3, 1800)]
    assert sum(r["amount_kop"] for r in reports.receipts(conn, *MONTH)) == 6800_00


def test_period_does_not_cut_fifo_history(conn):
    period = dec(6), dec(7)

    wb = reports.sales(conn, *period)[0]

    assert (wb["marketplace"], wb["cost_kop"]) == ("WB", 1000_00)
    assert metrics(reports.totals(conn, *period)) == (3900, 2200, 740, 960, 24.62)
    assert [r["amount_kop"] for r in reports.expenses_by_kind(conn, *period)] == [390_00, 180_00, 170_00]


def test_stock_is_shown_as_of_period_end(conn):
    assert stock(conn, dec(2)) == [("Товар А", 1, 800)]
    assert stock(conn, dec(5)) == [("Товар А", 2, 2000), ("Товар Б", 5, 3000)]


def test_sale_details(conn):
    assert [(r["day"], r["qty"], r["cost_kop"]) for r in reports.sale_lots(conn, 1)] == [
        (dec(1), 1, 800_00),
        (dec(3), 1, 1000_00),
    ]
    assert [(r["kind"], r["amount_kop"]) for r in reports.sale_expenses(conn, 1)] == [
        ("commission", 300_00),
        ("ads", 150_00),
        ("logistics", 100_00),
    ]


def test_new_sale_updates_report(conn):
    add_sale(conn, A, "WB", dec(8), 1, 2000_00, commission_kop=200_00, logistics_kop=50_00, ads_kop=0)

    assert metrics(reports.totals(conn, *MONTH)) == (8900, 5000, 1540, 2360, 26.52)
    assert stock(conn, dec(31)) == [("Товар Б", 3, 1800)]


def test_backdated_receipt_changes_profit(conn):
    add_receipt(conn, A, dec(2), 2, 900_00)

    assert metrics(reports.totals(conn, *MONTH)) == (6900, 3800, 1290, 1810, 26.23)
    assert stock(conn, dec(31)) == [("Товар А", 3, 3000), ("Товар Б", 3, 1800)]


@pytest.mark.parametrize(
    ("day", "message"),
    [
        (8, "На 08.12.2026 доступно 1 шт, для продажи нужно 2 шт"),
        (4, "более позднюю продажу. На 06.12.2026 доступно 0 шт"),
    ],
)
def test_sale_over_stock_writes_nothing(conn, day, message):
    before = all_rows(conn)

    with pytest.raises(OperationRejected, match=message):
        add_sale(conn, A, "WB", dec(day), 2, 1500_00, commission_kop=100_00)

    assert all_rows(conn) == before


def test_empty_period_has_no_margin(conn):
    assert metrics(reports.totals(conn, dec(20), dec(21))) == (0, 0, 0, 0, None)


def test_sale_at_zero_price_has_no_margin(conn):
    add_sale(conn, A, "WB", dec(20), 1, 0)
    day = dec(20), dec(20)

    assert metrics(reports.totals(conn, *day)) == (0, 1000, 0, -1000, None)
    assert metrics(reports.sales(conn, *day)[0]) == (0, 1000, 0, -1000, None)


def test_parallel_sales_cannot_take_the_same_stock(conn, second_conn):
    with ThreadPoolExecutor() as pool:
        with conn.transaction():
            add_sale(conn, A, "Ozon", dec(8), 1, 1500_00)
            other = pool.submit(add_sale, second_conn, A, "WB", dec(8), 1, 1500_00)
            wait([other], timeout=0.5)
            assert not other.done()

        with pytest.raises(OperationRejected, match="доступно 0 шт"):
            other.result(timeout=5)


@pytest.mark.parametrize(
    "row",
    [(99, dec(5), 1, 100_00), (A, dec(5), 0, 100_00), (A, dec(5), 1, -1)],
    ids=["unknown product", "zero qty", "negative cost"],
)
def test_database_rejects_bad_receipt(conn, row):
    with pytest.raises(psycopg.IntegrityError):
        conn.execute(
            "INSERT INTO receipts (product_id, day, qty, unit_cost_kop) VALUES (%s, %s, %s, %s)", row
        )
