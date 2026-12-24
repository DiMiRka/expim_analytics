from dataclasses import dataclass
from typing import Any, Protocol

MAX_ANSWER_TOKENS = 16000


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] | None
    """None, если модель прислала не JSON-объект"""


@dataclass(frozen=True)
class UserMessage:
    text: str


@dataclass(frozen=True)
class AssistantMessage:
    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    native: Any = None
    """Ответ в формате самой модели: его возвращают ей без изменений, иначе теряются её рассуждения"""


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    text: str
    is_error: bool = False


Message = UserMessage | AssistantMessage | ToolResult


class ModelError(Exception):
    """Модель не ответила, текст можно показать пользователю"""


class ChatModel(Protocol):
    """Всё, что приложение знает о модели. Новый провайдер добавляется одним классом с этим методом"""

    name: str

    async def reply(
        self, system: str, messages: list[Message], tools: list[Tool]
    ) -> AssistantMessage: ...


def explain_status(status: int, model: str, details: str) -> str:
    details = details.lower()
    if "location is not supported" in details:
        return "Провайдер модели не работает в вашей стране. Выберите другого в .env"
    if status == 401 or (status == 400 and "api key" in details):
        return "Ключ не подошёл. Проверьте LLM_API_KEY в .env"
    if status == 402:
        return "На счёте у провайдера модели не хватает денег"
    if status == 403:
        return "Провайдер модели отказал в доступе. Проверьте права ключа"
    if status == 404:
        return f"Модель {model} недоступна. Проверьте LLM_MODEL в .env и настройки приватности у провайдера"
    if status == 429:
        return "Лимит запросов к модели исчерпан. Подождите или выберите другую модель в .env"
    if status >= 500:
        return "Сервис модели временно не работает. Попробуйте ещё раз"
    return f"Сервис модели не принял запрос, код {status}. Подробности в журнале приложения"
