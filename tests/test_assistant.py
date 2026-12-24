import asyncio
import json
import os
import sys
from pathlib import Path

import psycopg
import pytest
from mcp import Client, StdioServerParameters

from app.assistant import server as assistant
from app.db import connection
from tests.helpers import PRODUCT_A, PRODUCT_B

ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def use_test_schema(monkeypatch, schema, conn):
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")


def ask(tool, target=assistant.server, **arguments):
    async def run():
        async with Client(target) as client:
            return await client.call_tool(tool, arguments)

    return asyncio.run(run())


def answer(tool, **arguments):
    result = ask(tool, **arguments)
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


def error(tool, **arguments):
    result = ask(tool, **arguments)
    assert result.is_error
    return result.content[0].text


def test_assistant_gets_only_reading_tools():
    async def tools():
        async with Client(assistant.server) as client:
            return (await client.list_tools()).tools

    found = asyncio.run(tools())
    assert {tool.name for tool in found} == {"profit_report", "stock_report", "sales_details"}
    assert all(tool.annotations.read_only_hint for tool in found)


def test_database_refuses_to_write():
    refusal = pytest.raises(psycopg.errors.ReadOnlySqlTransaction)
    with connection.connect_read_only() as conn, refusal:
        conn.execute("DELETE FROM sale_expenses")


def test_profit_report_gives_control_figures_in_rubles():
    report = answer("profit_report")

    assert (report["start"], report["end"]) == ("2026-12-01", "2026-12-07")
    assert report["totals"] == {
        "revenue_rub": 6900, "cost_rub": 4000, "expenses_rub": 1290,
        "profit_rub": 1610, "margin_percent": 23.33,
    }
    assert {row["product"]: row["profit_rub"] for row in report["by_product"]} == {
        "Товар А": 850, "Товар Б": 760,
    }
    assert {row["marketplace"]: row["profit_rub"] for row in report["by_marketplace"]} == {
        "Ozon": 1410, "WB": 200,
    }
    assert report["expenses"][0] == {"kind": "Комиссия", "amount_rub": 690}
    assert report["reconciliation"] == {"ok": True, "problems": []}


def test_profit_report_respects_period():
    report = answer("profit_report", start="2026-12-06", end="2026-12-07")

    assert report["totals"]["profit_rub"] == 960


def test_stock_report_on_date():
    report = answer("stock_report", as_of="2026-12-05")

    assert report["total_rub"] == 5000
    assert [(lot["product"], lot["left_qty"], lot["value_rub"]) for lot in report["lots"]] == [
        ("Товар А", 2, 2000), ("Товар Б", 5, 3000),
    ]


def test_sales_details_show_lots_and_expenses():
    report = answer("sales_details", start="2026-12-01", end="2026-12-31", product_id=PRODUCT_A, marketplace="Ozon")

    [sale] = report["sales"]
    assert report["product"] == "Товар А"
    assert report["totals"]["profit_rub"] == sale["profit_rub"] == 650
    assert [(lot["qty"], lot["unit_cost_rub"]) for lot in sale["lots"]] == [(1, 800), (1, 1000)]
    assert {row["kind"]: row["amount_rub"] for row in sale["expenses"]} == {
        "Комиссия": 300, "Логистика": 100, "Реклама": 150,
    }


def test_marketplace_expenses_are_split_by_kind():
    december = {"start": "2026-12-01", "end": "2026-12-31"}

    ozon, wb = (answer("sales_details", **december, marketplace=name) for name in ("Ozon", "WB"))
    everything = answer("profit_report")
    by_marketplace = {row["marketplace"]: row for row in everything["by_marketplace"]}

    def by_kind(report):
        return {row["kind"]: row["amount_rub"] for row in report["expenses"]}

    assert by_kind(by_marketplace["Ozon"]) == by_kind(ozon) == {"Комиссия": 540, "Логистика": 220, "Реклама": 230}
    assert by_kind(by_marketplace["WB"]) == by_kind(wb) == {"Комиссия": 150, "Логистика": 50, "Реклама": 100}
    assert sum(by_kind(wb).values()) == wb["totals"]["expenses_rub"] > 0
    assert {kind: by_kind(ozon)[kind] + by_kind(wb).get(kind, 0) for kind in by_kind(ozon)} == by_kind(everything)


def test_product_expenses_are_split_by_kind():
    report = answer("profit_report")

    for row in report["by_product"]:
        details = answer("sales_details", start="2026-12-01", end="2026-12-07", product_id=row["product_id"])
        assert row["expenses"] == details["expenses"]
        assert sum(expense["amount_rub"] for expense in row["expenses"]) == row["expenses_rub"]


def test_long_list_is_cut_with_a_note(monkeypatch):
    monkeypatch.setattr(assistant, "SALES_LIMIT", 2)

    report = answer("sales_details", start="2026-12-01", end="2026-12-31")

    assert len(report["sales"]) == 2
    assert report["sales_count"] == 3
    assert report["totals"]["profit_rub"] == 1610
    assert sum(row["amount_rub"] for row in report["expenses"]) == 1290
    assert "первые 2 продаж из 3" in report["note"]


def test_every_report_warns_when_figures_do_not_match(conn):
    conn.execute("DELETE FROM fifo_allocations WHERE sale_id = 3")
    december = {"start": "2026-12-01", "end": "2026-12-31"}

    for tool, arguments in [("profit_report", {}), ("stock_report", {}), ("sales_details", december)]:
        check = answer(tool, **arguments)["reconciliation"]
        assert not check["ok"]
        assert "Товар Б: по документам 3 шт, в партиях 5 шт" in check["problems"]


def test_assistant_gets_clear_errors(monkeypatch):
    december = {"start": "2026-12-01", "end": "2026-12-31"}

    assert "Начало периода позже конца" in error("profit_report", start="2026-12-07", end="2026-12-06")
    assert "product_id 99 нет" in error("sales_details", **december, product_id=99)
    assert "'Ozon' or 'WB'" in error("sales_details", **december, marketplace="Amazon")

    monkeypatch.setattr(connection, "DATABASE_URL", "postgresql://expim:expim@127.0.0.1:1/expim")
    assert "База данных недоступна" in error("profit_report")


def test_server_works_as_separate_process():
    process = StdioServerParameters(
        command=sys.executable, args=["-m", "app.assistant.server"], cwd=ROOT, env=dict(os.environ)
    )

    result = ask("sales_details", process, start="2026-12-07", end="2026-12-07", product_id=PRODUCT_B)

    report = json.loads(result.content[0].text)
    assert report["product"] == "Товар Б"
    assert report["totals"]["profit_rub"] == 760
