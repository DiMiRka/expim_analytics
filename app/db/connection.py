import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://expim:expim@127.0.0.1:55432/expim")
SCHEMA = Path(__file__).with_name("schema.sql")


def connect(**options) -> psycopg.Connection:
    """autocommit нужен, чтобы conn.transaction() была настоящей транзакцией, а не точкой сохранения"""
    return psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row, **options)


def connect_read_only() -> psycopg.Connection:
    """Любая попытка записи через это соединение завершится ошибкой PostgreSQL"""
    conn = connect()
    conn.execute("SET default_transaction_read_only = on")
    return conn


def create_schema(conn: psycopg.Connection) -> None:
    with conn.transaction():
        conn.execute(SCHEMA.read_text(encoding="utf-8"))


@contextmanager
def snapshot(conn: psycopg.Connection) -> Iterator[None]:
    """Все запросы внутри видят одно состояние базы, иначе итог и таблицы могут разойтись"""
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield
