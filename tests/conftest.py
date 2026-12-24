from uuid import uuid4

import pytest

from app.db import connect, create_schema
from app.seed import seed


@pytest.fixture
def schema():
    name = f"test_{uuid4().hex}"
    with connect() as admin:
        admin.execute(f"CREATE SCHEMA {name}")
        yield name
        admin.execute(f"DROP SCHEMA {name} CASCADE")


@pytest.fixture
def conn(schema):
    with connect(options=f"-c search_path={schema}") as conn:
        create_schema(conn)
        seed(conn)
        yield conn


@pytest.fixture
def second_conn(schema, conn):
    with connect(options=f"-c search_path={schema}") as second:
        yield second
