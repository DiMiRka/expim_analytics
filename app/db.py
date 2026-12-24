import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://expim:expim@127.0.0.1:55432/expim")
SCHEMA = Path(__file__).with_name("schema.sql")


def connect(**options) -> psycopg.Connection:
    """autocommit нужен, чтобы conn.transaction() была настоящей транзакцией, а не точкой сохранения"""
    return psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row, **options)


def create_schema(conn: psycopg.Connection) -> None:
    with conn.transaction():
        conn.execute(SCHEMA.read_text(encoding="utf-8"))
