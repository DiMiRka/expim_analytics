from datetime import date

import psycopg

from app.inventory.fifo import NotEnoughStock, Receipt, Sale, allocate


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
) -> int:
    try:
        with conn.transaction():
            _lock_product(conn, product_id)
            sale_id = conn.execute(
                "INSERT INTO sales (product_id, marketplace, day, qty, unit_price_kop)"
                " VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (product_id, marketplace, day, qty, unit_price_kop),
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
        if error.sale.id == sale_id:
            raise OperationRejected(f"Продажа не записана. {error}") from error
        raise OperationRejected(
            f"Продажа не записана: из-за неё не хватит товара на более позднюю продажу. {error}"
        ) from error
    return sale_id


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
