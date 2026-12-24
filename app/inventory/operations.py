from datetime import date
from typing import Literal

import psycopg

from app.inventory.fifo import NotEnoughStock, Receipt, Sale, allocate

ImportStatus = Literal["created", "updated", "unchanged"]

STORED_SALE = """
SELECT s.id, s.product_id, s.day, s.qty, s.unit_price_kop,
       SUM(e.amount_kop) FILTER (WHERE e.kind = 'commission')::bigint AS commission,
       SUM(e.amount_kop) FILTER (WHERE e.kind = 'logistics')::bigint AS logistics,
       SUM(e.amount_kop) FILTER (WHERE e.kind = 'ads')::bigint AS ads
FROM sales s
JOIN sale_expenses e ON e.sale_id = s.id
WHERE s.marketplace = %s AND s.external_id = %s
GROUP BY s.id
"""


class OperationRejected(Exception):
    pass


def add_receipt(
    conn: psycopg.Connection, product_id: int, day: date, qty: int, unit_cost_kop: int
) -> int:
    with conn.transaction():
        _lock_product(conn, product_id)
        receipt_id = conn.execute(
            "INSERT INTO receipts (product_id, day, qty, unit_cost_kop)"
            " VALUES (%s, %s, %s, %s) RETURNING id",
            (product_id, day, qty, unit_cost_kop),
        ).fetchone()["id"]
        recalc_fifo(conn, product_id)
    return receipt_id


def add_sale(
    conn: psycopg.Connection,
    product_id: int,
    marketplace: str,
    day: date,
    qty: int,
    unit_price_kop: int,
    commission_kop: int = 0,
    logistics_kop: int = 0,
    ads_kop: int = 0,
    external_id: str | None = None,
) -> int:
    try:
        with conn.transaction():
            _lock_product(conn, product_id)
            sale_id = conn.execute(
                "INSERT INTO sales"
                " (product_id, marketplace, day, qty, unit_price_kop, external_id)"
                " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (product_id, marketplace, day, qty, unit_price_kop, external_id),
            ).fetchone()["id"]
            conn.cursor().executemany(
                "INSERT INTO sale_expenses (sale_id, kind, amount_kop) VALUES (%s, %s, %s)",
                [
                    (sale_id, "commission", commission_kop),
                    (sale_id, "logistics", logistics_kop),
                    (sale_id, "ads", ads_kop),
                ],
            )
            recalc_fifo(conn, product_id)
    except NotEnoughStock as error:
        raise _rejected("Продажа не записана", sale_id, error) from error
    return sale_id


def import_sale(
    conn: psycopg.Connection,
    external_id: str,
    product_id: int,
    marketplace: str,
    day: date,
    qty: int,
    unit_price_kop: int,
    commission_kop: int,
    logistics_kop: int,
    ads_kop: int,
) -> tuple[ImportStatus, dict[str, tuple]]:
    """Записывает продажу с площадки по её номеру, повтор не создаёт дубль.
    Возвращает статус и изменившиеся поля: старое и новое значение"""
    incoming = {
        "product_id": product_id,
        "day": day,
        "qty": qty,
        "unit_price_kop": unit_price_kop,
        "commission": commission_kop,
        "logistics": logistics_kop,
        "ads": ads_kop,
    }
    with conn.transaction():
        _lock_product(conn, product_id)
        stored = conn.execute(STORED_SALE, (marketplace, external_id)).fetchone()
        if stored is None:
            add_sale(
                conn, product_id, marketplace, day, qty, unit_price_kop,
                commission_kop, logistics_kop, ads_kop, external_id,
            )
            return "created", {}

        sale_id = stored.pop("id")
        changes = {
            field: (stored[field], value)
            for field, value in incoming.items()
            if stored[field] != value
        }
        if not changes:
            return "unchanged", {}
        if "product_id" in changes:
            raise OperationRejected("У записанной продажи другой товар, нужна ручная проверка")

        conn.execute(
            "UPDATE sales SET day = %s, qty = %s, unit_price_kop = %s WHERE id = %s",
            (day, qty, unit_price_kop, sale_id),
        )
        conn.cursor().executemany(
            "UPDATE sale_expenses SET amount_kop = %s WHERE sale_id = %s AND kind = %s",
            [(incoming[kind], sale_id, kind) for kind in ("commission", "logistics", "ads")],
        )
        try:
            recalc_fifo(conn, product_id)
        except NotEnoughStock as error:
            raise _rejected("Изменение не записано", sale_id, error) from error
    return "updated", changes


def _rejected(action: str, sale_id: int, error: NotEnoughStock) -> OperationRejected:
    if error.sale.id == sale_id:
        return OperationRejected(f"{action}. {error}")
    return OperationRejected(f"{action}: не хватит товара на более позднюю продажу. {error}")


def _lock_product(conn: psycopg.Connection, product_id: int) -> None:
    """Операции по одному товару идут по очереди. Вызывать до INSERT, иначе возможен deadlock"""
    conn.execute("SELECT 1 FROM products WHERE id = %s FOR UPDATE", (product_id,))


def recalc_fifo(conn: psycopg.Connection, product_id: int) -> None:
    """Пересчитывает партии по всей истории товара. Вызывать внутри транзакции"""
    receipts = [
        Receipt(row["id"], row["day"], row["qty"], row["unit_cost_kop"])
        for row in conn.execute("SELECT * FROM receipts WHERE product_id = %s", (product_id,))
    ]
    sales = [
        Sale(row["id"], row["day"], row["qty"])
        for row in conn.execute("SELECT * FROM sales WHERE product_id = %s", (product_id,))
    ]
    allocations = allocate(receipts, sales)

    conn.execute(
        "DELETE FROM fifo_allocations WHERE sale_id IN (SELECT id FROM sales WHERE product_id = %s)",
        (product_id,),
    )
    conn.cursor().executemany(
        "INSERT INTO fifo_allocations (sale_id, receipt_id, qty, unit_cost_kop)"
        " VALUES (%s, %s, %s, %s)",
        [(a.sale_id, a.receipt_id, a.qty, a.unit_cost_kop) for a in allocations],
    )
