import pytest

from app.integrations.sync import sync_sales
from app.inventory.operations import add_receipt
from app.reports import queries
from app.reports.reconciliation import reconcile
from tests.helpers import MONTH, PRODUCT_A, dec


def check(conn, as_of=MONTH[1]):
    result = reconcile(conn, as_of, queries.stock(conn, as_of))
    money, units, fifo = [bool(item["problems"]) for item in result["checks"]]
    return result, {"money": money, "units": units, "fifo": fifo}


@pytest.mark.parametrize(("day", "sold", "stock"), [(31, 4000, 2800), (5, 1800, 5000)])
def test_control_figures_match(conn, day, sold, stock):
    result, _ = check(conn, dec(day))

    assert result["ok"]
    assert (result["purchased_kop"], result["sold_kop"], result["stock_kop"]) == (
        6800_00, sold * 100, stock * 100,
    )


def test_matches_after_load_and_backdated_changes(conn):
    sync_sales(conn)
    sync_sales(conn, corrected=True)
    add_receipt(conn, PRODUCT_A, dec(2), 2, 900_00)

    assert check(conn)[0]["ok"]


def test_sale_without_lots_is_found_although_money_matches(conn):
    conn.execute("DELETE FROM fifo_allocations WHERE sale_id = 3")

    result, failed = check(conn)

    assert failed == {"money": False, "units": True, "fifo": True}
    assert result["checks"][1]["problems"] == ["Товар Б: по документам 3 шт, в партиях 5 шт"]


def test_skipped_recalculation_is_found_although_totals_match(conn):
    conn.execute(
        "INSERT INTO receipts (product_id, day, qty, unit_cost_kop) VALUES (%s, %s, 2, 90000)",
        (PRODUCT_A, dec(2)),
    )

    result, failed = check(conn)

    assert failed == {"money": False, "units": False, "fifo": True}
    assert len(result["checks"][2]["problems"]) == 2


def test_wrong_lot_price_is_found(conn):
    conn.execute("UPDATE fifo_allocations SET unit_cost_kop = 1 WHERE sale_id = 2")

    assert check(conn)[1] == {"money": True, "units": False, "fifo": True}
