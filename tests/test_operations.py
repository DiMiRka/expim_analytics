from concurrent.futures import ThreadPoolExecutor, wait

import psycopg
import pytest

from app.inventory.operations import OperationRejected, add_receipt, add_sale
from app.reports import queries
from tests.helpers import MONTH, PRODUCT_A, dec, metrics, stock


def all_rows(conn):
    tables = ["products", "receipts", "sales", "sale_expenses", "fifo_allocations"]
    return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in tables}


def test_new_sale_updates_report(conn):
    add_sale(conn, PRODUCT_A, "WB", dec(8), 1, 2000_00, commission_kop=200_00, logistics_kop=50_00)

    assert metrics(queries.totals(conn, *MONTH)) == (8900, 5000, 1540, 2360, 26.52)
    assert stock(conn, dec(31)) == [("Товар Б", 3, 1800)]


def test_backdated_receipt_changes_profit(conn):
    add_receipt(conn, PRODUCT_A, dec(2), 2, 900_00)

    assert metrics(queries.totals(conn, *MONTH)) == (6900, 3800, 1290, 1810, 26.23)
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
        add_sale(conn, PRODUCT_A, "WB", dec(day), 2, 1500_00, commission_kop=100_00)

    assert all_rows(conn) == before


def test_parallel_sales_cannot_take_the_same_stock(conn, second_conn):
    with ThreadPoolExecutor() as pool:
        with conn.transaction():
            add_sale(conn, PRODUCT_A, "Ozon", dec(8), 1, 1500_00)
            other = pool.submit(add_sale, second_conn, PRODUCT_A, "WB", dec(8), 1, 1500_00)
            wait([other], timeout=0.5)
            assert not other.done()

        with pytest.raises(OperationRejected, match="доступно 0 шт"):
            other.result(timeout=5)


@pytest.mark.parametrize(
    "row",
    [(99, dec(5), 1, 100_00), (PRODUCT_A, dec(5), 0, 100_00), (PRODUCT_A, dec(5), 1, -1)],
    ids=["unknown product", "zero qty", "negative cost"],
)
def test_database_rejects_bad_receipt(conn, row):
    with pytest.raises(psycopg.IntegrityError):
        conn.execute(
            "INSERT INTO receipts (product_id, day, qty, unit_cost_kop) VALUES (%s, %s, %s, %s)", row
        )
