from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app import formatting
from app.inventory.products import list_products
from app.reports.builder import PeriodError, build_details, build_report
from app.web.dependencies import Assistant, Conn
from app.web.forms import FormError, parse_day
from app.web.templating import templates

router = APIRouter(default_response_class=HTMLResponse)


@router.get("/")
def index(request: Request, conn: Conn, assistant: Assistant, start: str = "", end: str = ""):
    context = {
        "start": start,
        "end": end,
        "products": list_products(conn),
        "today": date.today().isoformat(),
        "values": {},
        "assistant": assistant,
    }
    status = 200
    try:
        context["report"] = build_report(
            conn,
            parse_day(start, "Начало периода") if start else None,
            parse_day(end, "Конец периода") if end else None,
        )
    except (FormError, PeriodError) as error:
        context["period_error"] = str(error)
        status = 422
    return templates.TemplateResponse(request, "index.html", context, status_code=status)


@router.get("/details")
def details(
    request: Request,
    conn: Conn,
    start: date,
    end: date,
    product_id: int | None = None,
    marketplace: str | None = None,
    sale_id: int | None = None,
):
    context = build_details(
        conn, start, end, product_id=product_id, marketplace=marketplace, sale_id=sale_id
    )
    context["single"] = sale_id is not None
    context["title"] = _title(context["sales"], product_id, marketplace, sale_id)
    return templates.TemplateResponse(request, "_details.html", context)


def _title(
    sales: list[dict], product_id: int | None, marketplace: str | None, sale_id: int | None
) -> str:
    if sales and sale_id:
        return f"Продажа от {formatting.day(sales[0]['day'])}"
    if sales and product_id:
        return sales[0]["product"]
    return marketplace or "Все продажи"
