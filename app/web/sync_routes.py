from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from app.integrations.sync import sync_sales
from app.web.dependencies import Conn
from app.web.templating import templates

router = APIRouter(default_response_class=HTMLResponse)


@router.post("/sync")
def sync(request: Request, conn: Conn, corrected: Annotated[bool, Form()] = False):
    context = {"runs": sync_sales(conn, corrected), "corrected": corrected}
    return templates.TemplateResponse(
        request, "_sync_form.html", context, headers={"HX-Trigger": "report-changed"}
    )
