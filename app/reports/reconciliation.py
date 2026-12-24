from datetime import date

import psycopg

from app import formatting

MONEY = """
SELECT
    (SELECT COALESCE(SUM(qty * unit_cost_kop), 0)
     FROM receipts WHERE day <= %(as_of)s)::bigint AS purchased_kop,
    (SELECT COALESCE(SUM(a.qty * a.unit_cost_kop), 0)
     FROM fifo_allocations a
     JOIN sales s ON s.id = a.sale_id
     WHERE s.day <= %(as_of)s)::bigint AS sold_kop
"""

UNITS = """
SELECT
    p.id AS product_id,
    p.name AS product,
    (SELECT COALESCE(SUM(qty), 0) FROM receipts WHERE product_id = p.id AND day <= %(as_of)s)
    - (SELECT COALESCE(SUM(qty), 0) FROM sales WHERE product_id = p.id AND day <= %(as_of)s)
        AS expected_qty
FROM products p
ORDER BY p.name
"""

# Каждая партия и каждая продажа занимают отрезок в общей нумерации штук товара.
# Пересечение отрезков показывает, сколько продажа должна взять из партии.
FIFO_MISMATCHES = """
WITH lots AS (
    SELECT id, product_id, unit_cost_kop,
           SUM(qty) OVER history - qty AS first_unit,
           SUM(qty) OVER history AS last_unit
    FROM receipts
    WINDOW history AS (PARTITION BY product_id ORDER BY day, id)
),
sold AS (
    SELECT id, product_id,
           SUM(qty) OVER history - qty AS first_unit,
           SUM(qty) OVER history AS last_unit
    FROM sales
    WINDOW history AS (PARTITION BY product_id ORDER BY day, id)
),
expected AS (
    SELECT sold.id AS sale_id,
           lots.id AS receipt_id,
           LEAST(sold.last_unit, lots.last_unit)
               - GREATEST(sold.first_unit, lots.first_unit) AS qty,
           lots.unit_cost_kop
    FROM sold
    JOIN lots ON lots.product_id = sold.product_id
             AND lots.first_unit < sold.last_unit
             AND lots.last_unit > sold.first_unit
),
mismatches AS (
    SELECT DISTINCT sale_id
    FROM expected
    FULL JOIN fifo_allocations saved USING (sale_id, receipt_id)
    WHERE expected.qty IS DISTINCT FROM saved.qty
       OR expected.unit_cost_kop IS DISTINCT FROM saved.unit_cost_kop
)
SELECT s.day, s.marketplace, p.name AS product
FROM mismatches
JOIN sales s ON s.id = mismatches.sale_id
JOIN products p ON p.id = s.product_id
ORDER BY s.day, s.id
"""


def reconcile(conn: psycopg.Connection, as_of: date, stock: list[dict]) -> dict:
    """Сверяет остатки, показанные в отчёте, с документами и с повторным расчётом FIFO"""
    money = conn.execute(MONEY, {"as_of": as_of}).fetchone()
    stock_kop = sum(lot["value_kop"] for lot in stock)
    checks = [
        {
            "name": "Деньги: закуплено = себестоимость проданного + остатки",
            "problems": _money_problems(**money, stock_kop=stock_kop),
        },
        {
            "name": "Штуки: поступления − продажи = остатки по партиям",
            "problems": _unit_problems(conn, as_of, stock),
        },
        {
            "name": "FIFO: сохранённые партии совпадают с повторным расчётом",
            "problems": _fifo_problems(conn),
        },
    ]
    return {
        **money,
        "stock_kop": stock_kop,
        "checks": checks,
        "ok": not any(check["problems"] for check in checks),
    }


def _money_problems(purchased_kop: int, sold_kop: int, stock_kop: int) -> list[str]:
    difference = purchased_kop - sold_kop - stock_kop
    return [f"Расхождение {formatting.money(difference)}"] if difference else []


def _unit_problems(conn: psycopg.Connection, as_of: date, stock: list[dict]) -> list[str]:
    problems = []
    for row in conn.execute(UNITS, {"as_of": as_of}):
        in_lots = sum(lot["left_qty"] for lot in stock if lot["product_id"] == row["product_id"])
        if row["expected_qty"] != in_lots:
            problems.append(
                f"{row['product']}: по документам {row['expected_qty']} шт, в партиях {in_lots} шт"
            )
    return problems


def _fifo_problems(conn: psycopg.Connection) -> list[str]:
    return [
        f"Продажа {formatting.day(row['day'])}, {row['marketplace']}, {row['product']}:"
        " неверные партии, себестоимость может быть ошибочной"
        for row in conn.execute(FIFO_MISMATCHES)
    ]
