import psycopg


def list_products(conn: psycopg.Connection) -> list[dict]:
    return conn.execute("SELECT id, name FROM products ORDER BY name").fetchall()
