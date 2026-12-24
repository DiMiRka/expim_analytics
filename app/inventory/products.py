import psycopg


def list_products(conn: psycopg.Connection) -> list[dict]:
    return conn.execute("SELECT id, name FROM products ORDER BY name").fetchall()


def marketplace_product_ids(conn: psycopg.Connection) -> dict[tuple[str, str], int]:
    rows = conn.execute("SELECT marketplace, external_id, product_id FROM marketplace_products")
    return {(row["marketplace"], row["external_id"]): row["product_id"] for row in rows}
