import json
from collections import defaultdict
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import formatting, reports
from app.db import connect, create_schema, snapshot
from app.forms import FormError, parse_day, parse_money, parse_qty
from app.operations import OperationRejected, add_receipt, add_sale
from app.seed import seed

BASE = Path(__file__).parent
MARKETPLACES = ["Ozon", "WB"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    with connect() as conn:
        create_schema(conn)
        seed(conn)
    yield


app = FastAPI(title="EXPIM", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

templates = Jinja2Templates(directory=BASE / "templates")
templates.env.filters.update(
    money=formatting.money, percent=formatting.percent, day=formatting.day
)
templates.env.globals.update(expense_names=formatting.EXPENSE_NAMES, marketplaces=MARKETPLACES)


def get_conn() -> Iterator[psycopg.Connection]:
    with connect() as conn:
        yield conn


Conn = Annotated[psycopg.Connection, Depends(get_conn)]
Text = Annotated[str, Form()]


@app.get("/", response_class=HTMLResponse)
def index(request: Request, conn: Conn, start: str = "", end: str = ""):
    context = {"start": start, "end": end, "today": date.today().isoformat(), "values": {}}
    status = 200
    with snapshot(conn):
        context["products"] = reports.products(conn)
        try:
            context["report"] = _build_report(conn, *_resolve_period(conn, start, end))
        except FormError as error:
            context["period_error"] = str(error)
            status = 422
    return templates.TemplateResponse(request, "index.html", context, status_code=status)


@app.get("/details", response_class=HTMLResponse)
def details(
    request: Request,
    conn: Conn,
    start: date,
    end: date,
    product_id: int | None = None,
    marketplace: str | None = None,
    sale_id: int | None = None,
):
    filters = {"product_id": product_id, "marketplace": marketplace, "sale_id": sale_id}
    with snapshot(conn):
        totals = reports.totals(conn, start, end, **filters)
        sales = reports.sales(conn, start, end, **filters)
        ids = [sale["sale_id"] for sale in sales]
        lots = _group_by_sale(reports.sale_lots(conn, ids))
        expenses = _group_by_sale(reports.sale_expenses(conn, ids))

    title = "Все продажи"
    if sales and sale_id:
        title = f"Продажа от {formatting.day(sales[0]['day'])}"
    elif sales and product_id:
        title = sales[0]["product"]
    elif marketplace:
        title = marketplace
    context = {
        "title": title, "start": start, "end": end, "single": sale_id is not None,
        "totals": totals, "sales": sales, "lots": lots, "expenses": expenses,
    }
    return templates.TemplateResponse(request, "_details.html", context)


@app.post("/receipts", response_class=HTMLResponse)
def create_receipt(
    request: Request,
    conn: Conn,
    product_id: Text = "",
    day: Text = "",
    qty: Text = "",
    unit_cost: Text = "",
    start: Text = "",
    end: Text = "",
):
    values = {"product_id": product_id, "day": day, "qty": qty, "unit_cost": unit_cost}
    try:
        add_receipt(
            conn,
            _parse_product(conn, product_id),
            parse_day(day, "Дата"),
            parse_qty(qty),
            parse_money(unit_cost, "Цена закупки"),
        )
    except FormError as error:
        return _form(request, conn, "_receipt_form.html", values, error)
    return _saved(request, conn, "_receipt_form.html", "Поступление записано", day, start, end)


@app.post("/sales", response_class=HTMLResponse)
def create_sale(
    request: Request,
    conn: Conn,
    product_id: Text = "",
    marketplace: Text = "",
    day: Text = "",
    qty: Text = "",
    unit_price: Text = "",
    commission: Text = "",
    logistics: Text = "",
    ads: Text = "",
    start: Text = "",
    end: Text = "",
):
    values = {
        "product_id": product_id, "marketplace": marketplace, "day": day, "qty": qty,
        "unit_price": unit_price, "commission": commission, "logistics": logistics, "ads": ads,
    }
    try:
        if marketplace not in MARKETPLACES:
            raise FormError("Площадка: выберите из списка")
        add_sale(
            conn,
            _parse_product(conn, product_id),
            marketplace,
            parse_day(day, "Дата"),
            parse_qty(qty),
            parse_money(unit_price, "Цена за единицу"),
            parse_money(commission, "Комиссия"),
            parse_money(logistics, "Логистика"),
            parse_money(ads, "Реклама"),
        )
    except (FormError, OperationRejected) as error:
        return _form(request, conn, "_sale_form.html", values, error)
    return _saved(request, conn, "_sale_form.html", "Продажа записана", day, start, end)


def _resolve_period(conn: psycopg.Connection, start: str, end: str) -> tuple[date, date]:
    first, last = reports.operations_period(conn)
    first, last = first or date.today(), last or date.today()
    if start:
        first = parse_day(start, "Начало периода")
        last = max(first, last)
    if end:
        last = parse_day(end, "Конец периода")
        if not start:
            first = min(first, last)
    if first > last:
        raise FormError("Начало периода позже конца")
    return first, last


def _build_report(conn: psycopg.Connection, start: date, end: date) -> dict:
    stock = reports.stock(conn, end)
    return {
        "start": start,
        "end": end,
        "totals": reports.totals(conn, start, end),
        "by_product": reports.by_product(conn, start, end),
        "by_marketplace": reports.by_marketplace(conn, start, end),
        "expenses": reports.expenses_by_kind(conn, start, end),
        "stock": stock,
        "stock_kop": sum(lot["value_kop"] for lot in stock),
        "sales": reports.sales(conn, start, end),
        "receipts": reports.receipts(conn, start, end),
    }


def _group_by_sale(rows: list[dict]) -> dict[int, list[dict]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["sale_id"]].append(row)
    return grouped


def _parse_product(conn: psycopg.Connection, text: str) -> int:
    for product in reports.products(conn):
        if str(product["id"]) == text:
            return product["id"]
    raise FormError("Товар: выберите из списка")


def _form(request, conn, template, values, error=None, headers=None):
    context = {
        "products": reports.products(conn),
        "today": date.today().isoformat(),
        "values": values,
        "error": error,
    }
    return templates.TemplateResponse(
        request, template, context, status_code=422 if error else 200, headers=headers
    )


def _saved(request, conn, template, name, day, start, end):
    message = f"{name} ({formatting.day(date.fromisoformat(day))}), показатели пересчитаны."
    if (start and day < start) or (end and day > end):
        message += " Дата вне выбранного периода, поэтому в списке операций её нет."
    headers = {"HX-Trigger": json.dumps({"operation-saved": message})}
    return _form(request, conn, template, {}, headers=headers)
