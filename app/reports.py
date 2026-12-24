from datetime import date

import psycopg

METRICS = """
    COALESCE(SUM(revenue_kop), 0)::bigint AS revenue_kop,
    COALESCE(SUM(cost_kop), 0)::bigint AS cost_kop,
    COALESCE(SUM(expenses_kop), 0)::bigint AS expenses_kop,
    COALESCE(SUM(profit_kop), 0)::bigint AS profit_kop,
    ROUND(100.0 * SUM(profit_kop) / NULLIF(SUM(revenue_kop), 0), 2) AS margin
"""

TOTALS = f"""
SELECT {METRICS}
FROM sale_results
WHERE day BETWEEN %(start)s AND %(end)s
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

SALES = """
SELECT *, ROUND(100.0 * profit_kop / NULLIF(revenue_kop, 0), 2) AS margin
FROM sale_results
WHERE day BETWEEN %(start)s AND %(end)s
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
SELECT a.receipt_id, r.day, a.qty, a.unit_cost_kop, a.qty * a.unit_cost_kop AS cost_kop
FROM fifo_allocations a
JOIN receipts r ON r.id = a.receipt_id
WHERE a.sale_id = %(sale_id)s
ORDER BY r.day, r.id
"""

SALE_EXPENSES = """
SELECT kind, amount_kop
FROM sale_expenses
WHERE sale_id = %(sale_id)s
ORDER BY amount_kop DESC, kind
"""


def _period(start: date, end: date) -> dict[str, date]:
    return {"start": start, "end": end}


def totals(conn: psycopg.Connection, start: date, end: date) -> dict:
    return conn.execute(TOTALS, _period(start, end)).fetchone()


def by_product(conn: psycopg.Connection, start: date, end: date) -> list[dict]:
    return conn.execute(BY_PRODUCT, _period(start, end)).fetchall()


def by_marketplace(conn: psycopg.Connection, start: date, end: date) -> list[dict]:
    return conn.execute(BY_MARKETPLACE, _period(start, end)).fetchall()


def expenses_by_kind(conn: psycopg.Connection, start: date, end: date) -> list[dict]:
    return conn.execute(EXPENSES_BY_KIND, _period(start, end)).fetchall()


def stock(conn: psycopg.Connection, as_of: date) -> list[dict]:
    return conn.execute(STOCK, {"as_of": as_of}).fetchall()


def sales(conn: psycopg.Connection, start: date, end: date) -> list[dict]:
    return conn.execute(SALES, _period(start, end)).fetchall()


def receipts(conn: psycopg.Connection, start: date, end: date) -> list[dict]:
    return conn.execute(RECEIPTS, _period(start, end)).fetchall()


def sale_lots(conn: psycopg.Connection, sale_id: int) -> list[dict]:
    return conn.execute(SALE_LOTS, {"sale_id": sale_id}).fetchall()


def sale_expenses(conn: psycopg.Connection, sale_id: int) -> list[dict]:
    return conn.execute(SALE_EXPENSES, {"sale_id": sale_id}).fetchall()
