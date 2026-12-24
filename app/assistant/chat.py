import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import date

from mcp import Client

from app import formatting
from app.assistant.figures import missing_figures
from app.assistant.models.base import (
    AssistantMessage,
    ChatModel,
    Message,
    ModelError,
    Tool,
    ToolCall,
    ToolResult,
    UserMessage,
)
from app.assistant.server import server

logger = logging.getLogger(__name__)

MAX_STEPS = 6
ANSWER_SECONDS = 60

RULES = """{reports}

Ты отвечаешь руководителю на странице с отчётом. Сегодня {today}. На странице открыт период: {period}.
Если период в вопросе не назван, бери открытый на странице.
Каждую цифру бери из отчётов и читай их заново для каждого вопроса, даже если цифра уже была в переписке.
Если в отчётах нет данных для ответа, так и скажи, не предполагай.
На вопросы не о данных компании отвечай, что умеешь отвечать только по отчётам.
Пиши по-русски, коротко, обычным текстом без Markdown и таблиц. Суммы пиши так: 1 610 ₽, даты так: 07.12.2026."""


@dataclass(frozen=True)
class Answer:
    text: str
    sources: list[str]
    missing_figures: list[str]


async def ask(
    model: ChatModel, question: str, history: list[tuple[str, str]], start: date | None, end: date | None
) -> Answer:
    """Модель читает отчёты через те же инструменты MCP, что и внешний ассистент"""
    async with Client(server) as reports:
        try:
            async with asyncio.timeout(ANSWER_SECONDS):
                outcome = await _dialog(model, reports, question, history, start, end)
        except TimeoutError:
            logger.warning("Модель %s не ответила за %s с", model.name, ANSWER_SECONDS)
            outcome = ModelError(
                "Модель не успела ответить за минуту. Попробуйте ещё раз или выберите в .env модель быстрее"
            )
    if isinstance(outcome, ModelError):
        raise outcome
    return outcome


async def _dialog(
    model: ChatModel,
    reports: Client,
    question: str,
    history: list[tuple[str, str]],
    start: date | None,
    end: date | None,
) -> Answer | ModelError:
    """Ошибку возвращает, а не выбрасывает: MCP-клиент завернул бы её в ExceptionGroup"""
    found = (await reports.list_tools()).tools
    titles = {tool.name: tool.title for tool in found}
    tools = [Tool(tool.name, tool.description, tool.input_schema) for tool in found]
    system = RULES.format(
        reports=server.instructions, today=date.today().isoformat(), period=_period(start, end)
    )
    messages: list[Message] = []
    for asked, answered in history:
        messages += [UserMessage(asked), AssistantMessage(answered)]
    messages.append(UserMessage(question))

    sources, contents = [], []
    for _ in range(MAX_STEPS):
        try:
            reply = await model.reply(system, messages, tools)
        except ModelError as error:
            return error
        if not reply.tool_calls:
            if not reply.text.strip():
                return ModelError("Модель вернула пустой ответ. Попробуйте ещё раз")
            return Answer(
                reply.text.strip(), list(dict.fromkeys(sources)), missing_figures(reply.text, contents)
            )
        messages.append(reply)
        for call in reply.tool_calls:
            result = await _read(reports, call)
            messages.append(result)
            if not result.is_error:
                content = json.loads(result.text)
                contents.append(content)
                sources.append(_source(titles[call.name], content))
    return ModelError("Модель так и не дошла до ответа. Задайте вопрос точнее")


async def _read(reports: Client, call: ToolCall) -> ToolResult:
    if call.arguments is None:
        return ToolResult(call.id, "Аргументы должны быть JSON-объектом", is_error=True)
    result = await reports.call_tool(call.name, call.arguments)
    return ToolResult(call.id, result.content[0].text, is_error=bool(result.is_error))


def _source(title: str, report: dict) -> str:
    dates = [
        formatting.day(date.fromisoformat(report[key])) for key in ("start", "end", "as_of") if key in report
    ]
    filters = [report[key] for key in ("product", "marketplace") if report.get(key)]
    return ", ".join([f"{title}: {' – '.join(dates)}", *filters])


def _period(start: date | None, end: date | None) -> str:
    if not start and not end:
        return "все операции"
    return f"с {start or 'первой операции'} по {end or 'последнюю операцию'}"
