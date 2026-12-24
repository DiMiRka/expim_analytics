from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest

from app.integrations import sync
from app.integrations.adapters import parse_ozon
from app.integrations.client import fetch
from app.inventory.operations import OperationRejected, add_receipt, import_sale
from app.reports import queries
from tests.helpers import MONTH, PRODUCT_A, PRODUCT_B, dec, metrics, stock


def counts(runs):
    return {
        r["marketplace"]: (r["created"], r["updated"], r["unchanged"], r["rejected"]) for r in runs
    }


def sales_and_lots(conn):
    return queries.sales(conn, *MONTH), queries.sale_lots(conn, list(range(1, 50)))


def test_first_load_adds_only_new_sales(conn):
    runs = sync.sync_sales(conn)

    assert counts(runs) == {"Ozon": (1, 0, 2, 1), "WB": (1, 0, 1, 0)}
    assert metrics(queries.totals(conn, *MONTH)) == (9700, 5600, 1810, 2290, 23.61)
    assert "На 10.12.2026 доступно 0 шт, для продажи нужно 2 шт" in runs[0]["messages"][0]


def test_repeated_load_changes_nothing(conn):
    sync.sync_sales(conn)
    before = sales_and_lots(conn)

    runs = sync.sync_sales(conn)

    assert counts(runs) == {"Ozon": (0, 0, 3, 1), "WB": (0, 0, 2, 0)}
    assert sales_and_lots(conn) == before


def test_backdated_correction_recalculates_past_sales(conn):
    sync.sync_sales(conn)

    runs = sync.sync_sales(conn, corrected=True)

    assert counts(runs) == {"Ozon": (0, 1, 2, 1), "WB": (0, 1, 1, 0)}
    assert metrics(queries.totals(conn, *MONTH)) == (8200, 4600, 1730, 1870, 22.8)
    assert stock(conn, dec(31)) == [("Товар А", 1, 1000), ("Товар Б", 2, 1200)]
    assert "количество 2 шт → 1 шт, комиссия 300\u00a0₽ → 150\u00a0₽" in runs[0]["messages"][0]
    assert "логистика 50\u00a0₽ → 120\u00a0₽" in runs[1]["messages"][0]


def test_rejected_sale_is_loaded_after_receipt(conn):
    sync.sync_sales(conn)
    add_receipt(conn, PRODUCT_A, dec(9), 2, 1100_00)

    runs = sync.sync_sales(conn)

    assert counts(runs)["Ozon"] == (1, 0, 3, 0)


def test_unknown_product_does_not_stop_the_load(conn):
    conn.execute("DELETE FROM marketplace_products WHERE external_id = '1482003954'")

    runs = sync.sync_sales(conn)

    assert counts(runs) == {"Ozon": (0, 0, 1, 3), "WB": (1, 0, 1, 0)}
    assert "товар 1482003954 не сопоставлен" in runs[0]["messages"][0]


def test_unavailable_marketplace_does_not_stop_the_other(conn, monkeypatch):
    def broken_ozon(marketplace, corrected):
        if marketplace == "Ozon":
            raise TimeoutError
        return fetch(marketplace, corrected)

    monkeypatch.setattr(sync, "fetch", broken_ozon)

    runs = sync.sync_sales(conn)

    assert [r["status"] for r in runs] == ["failed", "done"]
    assert counts(runs)["WB"] == (1, 0, 1, 0)


def test_parallel_loads_do_not_create_duplicates(conn, second_conn):
    with ThreadPoolExecutor() as pool:
        first, second = pool.map(sync.sync_sales, [conn, second_conn])

    created = [counts(runs)[name][0] for runs in (first, second) for name in ("Ozon", "WB")]
    rejected = [counts(runs)[name][3] for runs in (first, second) for name in ("Ozon", "WB")]
    assert (sum(created), rejected) == (2, [1, 0, 1, 0])
    assert len(queries.sales(conn, *MONTH)) == 5


def test_correction_without_stock_keeps_old_sale(conn):
    before = sales_and_lots(conn)

    with pytest.raises(OperationRejected, match="Изменение не записано"):
        import_sale(conn, "srid-7001", PRODUCT_A, "WB", dec(6), 9, 1500_00, 150_00, 50_00, 100_00)

    assert sales_and_lots(conn) == before


def test_product_of_saved_sale_cannot_change_silently(conn):
    with pytest.raises(OperationRejected, match="другой товар"):
        import_sale(conn, "srid-7001", PRODUCT_B, "WB", dec(6), 1, 1500_00, 150_00, 50_00, 100_00)


def test_ozon_time_is_converted_to_moscow_date():
    sales = {sale.external_id: sale for sale in parse_ozon(fetch("Ozon", corrected=False))}

    assert sales["39215400-0003/1482003954"].day == date(2026, 12, 9)
