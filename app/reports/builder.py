from collections import defaultdict
from datetime import date

import psycopg

from app.db.connection import snapshot
from app.reports import queries
from app.reports.reconciliation import reconcile


class PeriodError(Exception):
    pass


def build_report(conn: psycopg.Connection, start: date | None, end: date | None) -> dict:
    with snapshot(conn):
        summary = _summary(conn, start, end)
        period = summary["start"], summary["end"]
        return {
            **summary,
            "sales": queries.sales(conn, *period),
            "receipts": queries.receipts(conn, *period),
            "sync_runs": queries.sync_runs(conn),
        }


def build_summary(conn: psycopg.Connection, start: date | None, end: date | None) -> dict:
    with snapshot(conn):
        return _summary(conn, start, end)


def build_profit(conn: psycopg.Connection, start: date | None, end: date | None) -> dict:
    with snapshot(conn):
        summary = _summary(conn, start, end)
        expenses = queries.expenses_by_product_and_marketplace(conn, summary["start"], summary["end"])
        return {**summary, "split_expenses": expenses}


def build_details(conn: psycopg.Connection, start: date, end: date, **filters) -> dict:
    with snapshot(conn):
        sales = queries.sales(conn, start, end, **filters)
        ids = [sale["sale_id"] for sale in sales]
        return {
            "start": start,
            "end": end,
            "totals": queries.totals(conn, start, end, **filters),
            "sales": sales,
            "lots": _group_by_sale(queries.sale_lots(conn, ids)),
            "expenses": _group_by_sale(queries.sale_expenses(conn, ids)),
        }


def _summary(conn: psycopg.Connection, start: date | None, end: date | None) -> dict:
    start, end = _resolve_period(conn, start, end)
    stock = queries.stock(conn, end)
    return {
        "start": start,
        "end": end,
        "totals": queries.totals(conn, start, end),
        "by_product": queries.by_product(conn, start, end),
        "by_marketplace": queries.by_marketplace(conn, start, end),
        "expenses": queries.expenses_by_kind(conn, start, end),
        "stock": stock,
        "reconciliation": reconcile(conn, end, stock),
    }


def _resolve_period(
    conn: psycopg.Connection, start: date | None, end: date | None
) -> tuple[date, date]:
    """Без дат показывает все операции, с одной датой достраивает вторую границу"""
    first, last = queries.operations_period(conn)
    first, last = first or date.today(), last or date.today()
    if start:
        first = start
        last = max(first, last)
    if end:
        last = end
        if not start:
            first = min(first, last)
    if first > last:
        raise PeriodError("Начало периода позже конца")
    return first, last


def _group_by_sale(rows: list[dict]) -> dict[int, list[dict]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["sale_id"]].append(row)
    return grouped
