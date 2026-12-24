from datetime import date

import psycopg

METRICS = """
    COALESCE(SUM(revenue_kop), 0)::bigint AS revenue_kop,
    COALESCE(SUM(cost_kop), 0)::bigint AS cost_kop,
    COALESCE(SUM(expenses_kop), 0)::bigint AS expenses_kop,
    COALESCE(SUM(profit_kop), 0)::bigint AS profit_kop,
    ROUND(100.0 * SUM(profit_kop) / NULLIF(SUM(revenue_kop), 0), 2) AS margin
"""

SALES_FILTER = """
    day BETWEEN %(start)s AND %(end)s
    AND (%(product_id)s::bigint IS NULL OR product_id = %(product_id)s)
    AND (%(marketplace)s::text IS NULL OR marketplace = %(marketplace)s)
    AND (%(sale_id)s::bigint IS NULL OR sale_id = %(sale_id)s)
"""

TOTALS = f"""
SELECT {METRICS}
FROM sale_results
WHERE {SALES_FILTER}
"""

BY_PRODUCT = f"""
SELECT product_id, product, SUM(qty) AS qty, {METRICS}
FROM sale_results
WHERE day BETWEEN %(start)s AND %(end)s
GROUP BY product_id, product
ORDER BY profit_kop DESC, product
"""

BY_MARKETPLACE = f"""
SELECT marketplace, SUM(qty) AS qty, {METRICS}
FROM sale_results
WHERE day BETWEEN %(start)s AND %(end)s
GROUP BY marketplace
ORDER BY profit_kop DESC, marketplace
"""

EXPENSES_BY_KIND = """
SELECT e.kind, SUM(e.amount_kop)::bigint AS amount_kop
FROM sale_expenses e
JOIN sales s ON s.id = e.sale_id
WHERE s.day BETWEEN %(start)s AND %(end)s
GROUP BY e.kind
ORDER BY amount_kop DESC, e.kind
"""

EXPENSES_BY_PRODUCT_AND_MARKETPLACE = """
SELECT s.product_id, s.marketplace, e.kind, SUM(e.amount_kop)::bigint AS amount_kop
FROM sale_expenses e
JOIN sales s ON s.id = e.sale_id
WHERE s.day BETWEEN %(start)s AND %(end)s
GROUP BY s.product_id, s.marketplace, e.kind
"""

STOCK = """
WITH lots AS (
    SELECT
        r.id AS receipt_id,
        r.product_id,
        p.name AS product,
        r.day,
        r.qty AS received_qty,
        r.unit_cost_kop,
        r.qty - COALESCE((
            SELECT SUM(a.qty)
            FROM fifo_allocations a
            JOIN sales s ON s.id = a.sale_id
            WHERE a.receipt_id = r.id AND s.day <= %(as_of)s
        ), 0) AS left_qty
    FROM receipts r
    JOIN products p ON p.id = r.product_id
    WHERE r.day <= %(as_of)s
)
SELECT *, left_qty * unit_cost_kop AS value_kop
FROM lots
WHERE left_qty > 0
ORDER BY product, day, receipt_id
"""

SALES = f"""
SELECT *, ROUND(100.0 * profit_kop / NULLIF(revenue_kop, 0), 2) AS margin
FROM sale_results
WHERE {SALES_FILTER}
ORDER BY day, sale_id
"""

RECEIPTS = """
SELECT r.id AS receipt_id, r.day, r.product_id, p.name AS product,
       r.qty, r.unit_cost_kop, r.qty * r.unit_cost_kop AS amount_kop
FROM receipts r
JOIN products p ON p.id = r.product_id
WHERE r.day BETWEEN %(start)s AND %(end)s
ORDER BY r.day, r.id
"""

SALE_LOTS = """
SELECT a.sale_id, a.receipt_id, r.day, a.qty, a.unit_cost_kop, a.qty * a.unit_cost_kop AS cost_kop
FROM fifo_allocations a
JOIN receipts r ON r.id = a.receipt_id
WHERE a.sale_id = ANY(%(sale_ids)s)
ORDER BY a.sale_id, r.day, r.id
"""

SALE_EXPENSES = """
SELECT sale_id, kind, amount_kop
FROM sale_expenses
WHERE sale_id = ANY(%(sale_ids)s)
ORDER BY sale_id, amount_kop DESC, kind
"""

OPERATIONS_PERIOD = """
SELECT MIN(day) AS first, MAX(day) AS last
FROM (SELECT day FROM receipts UNION ALL SELECT day FROM sales) AS operation
"""

PRODUCT_NAME = """
SELECT name
FROM products
WHERE id = %(product_id)s
"""

SYNC_RUNS = """
SELECT *
FROM sync_runs
ORDER BY id DESC
LIMIT 10
"""


def _period(start: date, end: date) -> dict[str, date]:
    return {"start": start, "end": end}


def _sales_filter(
    start: date,
    end: date,
    product_id: int | None = None,
    marketplace: str | None = None,
    sale_id: int | None = None,
) -> dict:
    return {
        **_period(start, end),
        "product_id": product_id,
        "marketplace": marketplace,
        "sale_id": sale_id,
    }


def totals(conn: psycopg.Connection, start: date, end: date, **filters) -> dict:
    return conn.execute(TOTALS, _sales_filter(start, end, **filters)).fetchone()


def by_product(conn: psycopg.Connection, start: date, end: date) -> list[dict]:
    return conn.execute(BY_PRODUCT, _period(start, end)).fetchall()


def by_marketplace(conn: psycopg.Connection, start: date, end: date) -> list[dict]:
    return conn.execute(BY_MARKETPLACE, _period(start, end)).fetchall()


def expenses_by_kind(conn: psycopg.Connection, start: date, end: date) -> list[dict]:
    return conn.execute(EXPENSES_BY_KIND, _period(start, end)).fetchall()


def expenses_by_product_and_marketplace(conn: psycopg.Connection, start: date, end: date) -> list[dict]:
    return conn.execute(EXPENSES_BY_PRODUCT_AND_MARKETPLACE, _period(start, end)).fetchall()


def stock(conn: psycopg.Connection, as_of: date) -> list[dict]:
    return conn.execute(STOCK, {"as_of": as_of}).fetchall()


def sales(conn: psycopg.Connection, start: date, end: date, **filters) -> list[dict]:
    return conn.execute(SALES, _sales_filter(start, end, **filters)).fetchall()


def receipts(conn: psycopg.Connection, start: date, end: date) -> list[dict]:
    return conn.execute(RECEIPTS, _period(start, end)).fetchall()


def sale_lots(conn: psycopg.Connection, sale_ids: list[int]) -> list[dict]:
    return conn.execute(SALE_LOTS, {"sale_ids": sale_ids}).fetchall()


def sale_expenses(conn: psycopg.Connection, sale_ids: list[int]) -> list[dict]:
    return conn.execute(SALE_EXPENSES, {"sale_ids": sale_ids}).fetchall()


def sync_runs(conn: psycopg.Connection) -> list[dict]:
    return conn.execute(SYNC_RUNS).fetchall()


def product_name(conn: psycopg.Connection, product_id: int) -> str | None:
    row = conn.execute(PRODUCT_NAME, {"product_id": product_id}).fetchone()
    return row and row["name"]


def operations_period(conn: psycopg.Connection) -> tuple[date | None, date | None]:
    row = conn.execute(OPERATIONS_PERIOD).fetchone()
    return row["first"], row["last"]
