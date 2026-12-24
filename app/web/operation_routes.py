import json
from datetime import date
from typing import Annotated

import psycopg
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from app.inventory.operations import OperationRejected, add_receipt, add_sale
from app.inventory.products import list_products
from app.web import formatting
from app.web.dependencies import Conn
from app.web.forms import (
    MARKETPLACES,
    FormError,
    parse_choice,
    parse_day,
    parse_money,
    parse_qty,
)
from app.web.templating import templates

router = APIRouter(default_response_class=HTMLResponse)

Text = Annotated[str, Form()]


@router.post("/receipts")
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


@router.post("/sales")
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
        "product_id": product_id,
        "marketplace": marketplace,
        "day": day,
        "qty": qty,
        "unit_price": unit_price,
        "commission": commission,
        "logistics": logistics,
        "ads": ads,
    }
    try:
        add_sale(
            conn,
            _parse_product(conn, product_id),
            parse_choice(marketplace, MARKETPLACES, "Площадка"),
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


def _parse_product(conn: psycopg.Connection, text: str) -> int:
    ids = [str(product["id"]) for product in list_products(conn)]
    return int(parse_choice(text, ids, "Товар"))


def _form(
    request: Request,
    conn: psycopg.Connection,
    template: str,
    values: dict,
    error: Exception | None = None,
    headers: dict | None = None,
):
    context = {
        "products": list_products(conn),
        "today": date.today().isoformat(),
        "values": values,
        "error": error,
    }
    return templates.TemplateResponse(
        request, template, context, status_code=422 if error else 200, headers=headers
    )


def _saved(
    request: Request,
    conn: psycopg.Connection,
    template: str,
    message: str,
    day: str,
    start: str,
    end: str,
):
    message += f" ({formatting.day(date.fromisoformat(day))}), показатели пересчитаны."
    if (start and day < start) or (end and day > end):
        message += " Дата вне выбранного периода, поэтому в списке операций её нет."
    headers = {"HX-Trigger": json.dumps({"operation-saved": message})}
    return _form(request, conn, template, {}, headers=headers)
