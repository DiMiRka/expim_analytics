import re

from app.inventory.operations import add_sale
from app.reports import queries
from tests.helpers import MONTH, PRODUCT_A, dec, metrics, stock


def test_control_figures(conn):
    assert [(s["marketplace"], s["product"], *metrics(s)) for s in queries.sales(conn, *MONTH)] == [
        ("Ozon", "Товар А", 3000, 1800, 550, 650, 21.67),
        ("WB", "Товар А", 1500, 1000, 300, 200, 13.33),
        ("Ozon", "Товар Б", 2400, 1200, 440, 760, 31.67),
    ]
    assert metrics(queries.totals(conn, *MONTH)) == (6900, 4000, 1290, 1610, 23.33)
    assert {r["product"]: metrics(r) for r in queries.by_product(conn, *MONTH)} == {
        "Товар А": (4500, 2800, 850, 850, 18.89),
        "Товар Б": (2400, 1200, 440, 760, 31.67),
    }
    assert {r["marketplace"]: metrics(r) for r in queries.by_marketplace(conn, *MONTH)} == {
        "Ozon": (5400, 3000, 990, 1410, 26.11),
        "WB": (1500, 1000, 300, 200, 13.33),
    }
    assert [(r["kind"], r["amount_kop"] / 100) for r in queries.expenses_by_kind(conn, *MONTH)] == [
        ("commission", 690),
        ("ads", 330),
        ("logistics", 270),
    ]
    assert stock(conn, dec(31)) == [("Товар А", 1, 1000), ("Товар Б", 3, 1800)]
    assert sum(r["amount_kop"] for r in queries.receipts(conn, *MONTH)) == 6800_00


def test_period_does_not_cut_fifo_history(conn):
    period = dec(6), dec(7)

    wb = queries.sales(conn, *period)[0]

    assert (wb["marketplace"], wb["cost_kop"]) == ("WB", 1000_00)
    assert metrics(queries.totals(conn, *period)) == (3900, 2200, 740, 960, 24.62)
    assert [r["amount_kop"] for r in queries.expenses_by_kind(conn, *period)] == [390_00, 180_00, 170_00]


def test_stock_is_shown_as_of_period_end(conn):
    assert stock(conn, dec(2)) == [("Товар А", 1, 800)]
    assert stock(conn, dec(5)) == [("Товар А", 2, 2000), ("Товар Б", 5, 3000)]


def test_sale_details(conn):
    assert [(r["day"], r["qty"], r["cost_kop"]) for r in queries.sale_lots(conn, [1])] == [
        (dec(1), 1, 800_00),
        (dec(3), 1, 1000_00),
    ]
    assert [(r["kind"], r["amount_kop"]) for r in queries.sale_expenses(conn, [1])] == [
        ("commission", 300_00),
        ("ads", 150_00),
        ("logistics", 100_00),
    ]


def test_empty_period_has_no_margin(conn):
    assert metrics(queries.totals(conn, dec(20), dec(21))) == (0, 0, 0, 0, None)


def test_sale_at_zero_price_has_no_margin(conn):
    add_sale(conn, PRODUCT_A, "WB", dec(20), 1, 0)
    day = dec(20), dec(20)

    assert metrics(queries.totals(conn, *day)) == (0, 1000, 0, -1000, None)
    assert metrics(queries.sales(conn, *day)[0]) == (0, 1000, 0, -1000, None)


def test_report_counts_each_sum_once(conn):
    period = {"start": MONTH[0], "end": MONTH[1]}
    rows = conn.execute("EXPLAIN " + queries.BY_PRODUCT, period)
    plan = "\n".join(row["QUERY PLAN"] for row in rows)

    assert len(re.findall(r"on fifo_allocations\b", plan)) == 1
    assert len(re.findall(r"on sale_expenses\b", plan)) == 1
