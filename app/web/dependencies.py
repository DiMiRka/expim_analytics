from collections.abc import Iterator
from typing import Annotated

import psycopg
from fastapi import Depends

from app.db.connection import connect


def get_conn() -> Iterator[psycopg.Connection]:
    with connect() as conn:
        yield conn


Conn = Annotated[psycopg.Connection, Depends(get_conn)]
