from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from app.assistant import chat
from app.assistant.models.base import ModelError
from app.web.dependencies import Assistant
from app.web.forms import FormError, parse_day, parse_question
from app.web.templating import templates

HISTORY_LIMIT = 5

router = APIRouter(default_response_class=HTMLResponse)


@router.post("/assistant")
async def ask(
    request: Request,
    assistant: Assistant,
    asked: Annotated[list[str], Form(default_factory=list)],
    answered: Annotated[list[str], Form(default_factory=list)],
    question: Annotated[str, Form()] = "",
    start: Annotated[str, Form()] = "",
    end: Annotated[str, Form()] = "",
):
    context = {"question": question}
    try:
        if assistant.model is None:
            raise ModelError(assistant.problem or "Ассистент не подключён: нет ключа в .env")
        context["answer"] = await chat.ask(
            assistant.model,
            parse_question(question),
            list(zip(asked, answered, strict=False))[-HISTORY_LIMIT:],
            parse_day(start, "Начало периода") if start else None,
            parse_day(end, "Конец периода") if end else None,
        )
    except (FormError, ModelError) as error:
        context["error"] = str(error)
    return templates.TemplateResponse(request, "_assistant_turn.html", context)
