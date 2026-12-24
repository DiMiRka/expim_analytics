from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from itertools import chain
from typing import Any, Literal

import psycopg
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from app.db.connection import connect_read_only
from app.formatting import EXPENSE_NAMES
from app.reports import queries
from app.reports.builder import PeriodError, build_details, build_profit, build_summary

SALES_LIMIT = 100
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

server = MCPServer(
    "expim-reports",
    title="EXPIM: прибыль и остатки",
    instructions=(
        "Отчёты компании, которая продаёт на Ozon и Wildberries (WB). Суммы в рублях, даты ГГГГ-ММ-ДД. "
        "Бери готовые цифры из ответов, не пересчитывай прибыль, себестоимость и маржу сам. "
        "В ответе называй период, за который взяты цифры. "
        "Если reconciliation.ok равно false, сначала предупреди, что цифры не сходятся, и перечисли problems. "
        "Записать поступление или продажу через эти инструменты нельзя, это делается на сайте."
    ),
    log_level="WARNING",
)


@server.tool(title="Прибыль за период", annotations=READ_ONLY)
def profit_report(start: date | None = None, end: date | None = None) -> dict[str, Any]:
    """Выручка, себестоимость, расходы, прибыль и маржа: итог, по товарам и по площадкам.

    Расходы по видам (комиссия, логистика, реклама) есть и общие, и у каждого товара и площадки, в поле expenses.
    Без дат отчёт строится по всем операциям.
    """
    with _database() as conn:
        report = build_profit(conn, start, end)
    return {
        "start": report["start"],
        "end": report["end"],
        "totals": _in_rubles(report["totals"]),
        "by_product": [_with_expenses(row, report, "product_id") for row in report["by_product"]],
        "by_marketplace": [_with_expenses(row, report, "marketplace") for row in report["by_marketplace"]],
        "expenses": _expenses(report["expenses"]),
        "reconciliation": _reconciliation(report),
    }


@server.tool(title="Остатки на дату", annotations=READ_ONLY)
def stock_report(as_of: date | None = None) -> dict[str, Any]:
    """Остатки по партиям на конец дня: сколько штук осталось, по какой цене куплены, сколько в них денег.

    Без даты берётся день последней операции.
    """
    with _database() as conn:
        report = build_summary(conn, None, as_of)
    return {
        "as_of": report["end"],
        "total_rub": report["reconciliation"]["stock_kop"] / 100,
        "lots": [_in_rubles(lot) for lot in report["stock"]],
        "reconciliation": _reconciliation(report),
    }


@server.tool(title="Из чего сложилась прибыль", annotations=READ_ONLY)
def sales_details(
    start: date,
    end: date,
    product_id: int | None = None,
    marketplace: Literal["Ozon", "WB"] | None = None,
) -> dict[str, Any]:
    """Продажи за период, при желании по одному товару или площадке. Объясняет, откуда взялась прибыль.

    Расходы по видам (комиссия, логистика, реклама) для товара или площадки, а по каждой продаже ещё и партии,
    из которых списан товар. product_id можно взять из profit_report или stock_report.
    """
    with _database() as conn:
        product = queries.product_name(conn, product_id) if product_id is not None else None
        if product_id is not None and product is None:
            raise ToolError(f"Товара с product_id {product_id} нет")
        summary = build_summary(conn, start, end)
        details = build_details(conn, start, end, product_id=product_id, marketplace=marketplace)
    sales = details["sales"]
    result = {
        "start": start,
        "end": end,
        "product": product,
        "marketplace": marketplace,
        "totals": _in_rubles(details["totals"]),
        "expenses": _expenses(_total_by_kind(chain.from_iterable(details["expenses"].values()))),
        "sales_count": len(sales),
        "sales": [
            {
                **_in_rubles(sale),
                "lots": [_in_rubles(lot) for lot in details["lots"][sale["sale_id"]]],
                "expenses": _expenses(details["expenses"][sale["sale_id"]]),
            }
            for sale in sales[:SALES_LIMIT]
        ],
        "reconciliation": _reconciliation(summary),
    }
    if len(sales) > SALES_LIMIT:
        result["note"] = (
            f"Показаны первые {SALES_LIMIT} продаж из {len(sales)}, итог посчитан по всем. "
            "Чтобы увидеть остальные, сократи период или выбери товар"
        )
    return result


@contextmanager
def _database() -> Iterator[psycopg.Connection]:
    try:
        with connect_read_only() as conn:
            yield conn
    except PeriodError as error:
        raise ToolError(str(error)) from error
    except psycopg.OperationalError as error:
        raise ToolError("База данных недоступна. Запустите проект: docker compose up -d") from error


def _in_rubles(row: dict) -> dict:
    result = {}
    for key, value in row.items():
        if key.endswith("_kop"):
            key = key.removesuffix("_kop") + "_rub"
            value = None if value is None else value / 100
        elif key == "margin":
            key = "margin_percent"
        result[key] = float(value) if isinstance(value, Decimal) else value
    return result


def _with_expenses(row: dict, report: dict, key: str) -> dict:
    own = (expense for expense in report["split_expenses"] if expense[key] == row[key])
    return {**_in_rubles(row), "expenses": _expenses(_total_by_kind(own))}


def _total_by_kind(expenses: Iterable[dict]) -> list[dict]:
    total = Counter()
    for expense in expenses:
        total[expense["kind"]] += expense["amount_kop"]
    largest_first = sorted(total.items(), key=lambda item: (-item[1], item[0]))
    return [{"kind": kind, "amount_kop": amount} for kind, amount in largest_first]


def _expenses(rows: list[dict]) -> list[dict]:
    return [
        {"kind": EXPENSE_NAMES[row["kind"]], "amount_rub": row["amount_kop"] / 100} for row in rows
    ]


def _reconciliation(report: dict) -> dict:
    checks = report["reconciliation"]["checks"]
    return {
        "ok": report["reconciliation"]["ok"],
        "problems": [problem for check in checks for problem in check["problems"]],
    }


if __name__ == "__main__":
    server.run()
