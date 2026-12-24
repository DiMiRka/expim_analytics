from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from typing import Annotated

import psycopg
from fastapi import Depends

from app.assistant.models import load_model
from app.assistant.models.base import ChatModel, ModelError
from app.db.connection import connect


def get_conn() -> Iterator[psycopg.Connection]:
    with connect() as conn:
        yield conn


@dataclass(frozen=True)
class AssistantState:
    model: ChatModel | None = None
    problem: str = ""


@cache
def get_assistant() -> AssistantState:
    """Ошибка в .env не должна ронять страницу с отчётом"""
    try:
        return AssistantState(load_model())
    except ModelError as error:
        return AssistantState(problem=str(error))


Conn = Annotated[psycopg.Connection, Depends(get_conn)]
Assistant = Annotated[AssistantState, Depends(get_assistant)]
