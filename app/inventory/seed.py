from datetime import date

import psycopg

from app.inventory.operations import add_receipt, add_sale

PRODUCTS = ["Товар А", "Товар Б"]

MARKETPLACE_PRODUCTS = [
    ("Ozon", "1482003911", "Товар А"),
    ("Ozon", "1482003954", "Товар Б"),
    ("WB", "21548871", "Товар А"),
    ("WB", "21548902", "Товар Б"),
]

RECEIPTS = [
    ("Товар А", date(2026, 12, 1), 1, 800_00),
    ("Товар А", date(2026, 12, 3), 3, 1000_00),
    ("Товар Б", date(2026, 12, 4), 5, 600_00),
]

SALES = [
    ("Товар А", "Ozon", date(2026, 12, 5), 2, 1500_00, 300_00, 100_00, 150_00, "39215400-0001/1482003911"),
    ("Товар А", "WB", date(2026, 12, 6), 1, 1500_00, 150_00, 50_00, 100_00, "srid-7001"),
    ("Товар Б", "Ozon", date(2026, 12, 7), 2, 1200_00, 240_00, 120_00, 80_00, "39215400-0002/1482003954"),
]


def seed(conn: psycopg.Connection) -> None:
    if conn.execute("SELECT 1 FROM products LIMIT 1").fetchone():
        return
    with conn.transaction():
        ids = {
            name: conn.execute(
                "INSERT INTO products (name) VALUES (%s) RETURNING id", (name,)
            ).fetchone()["id"]
            for name in PRODUCTS
        }
        conn.cursor().executemany(
            "INSERT INTO marketplace_products (marketplace, external_id, product_id)"
            " VALUES (%s, %s, %s)",
            [(name, external_id, ids[product]) for name, external_id, product in MARKETPLACE_PRODUCTS],
        )
        for product, *receipt in RECEIPTS:
            add_receipt(conn, ids[product], *receipt)
        for product, *sale in SALES:
            add_sale(conn, ids[product], *sale)
