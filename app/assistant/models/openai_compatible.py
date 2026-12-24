import json
import logging
from typing import Any

import openai

from app.assistant.models.base import (
    AssistantMessage,
    Message,
    ModelError,
    Tool,
    ToolCall,
    ToolResult,
    UserMessage,
    explain_status,
)

logger = logging.getLogger(__name__)


class OpenAICompatibleModel:
    """GPT и все, кто повторяет его протокол: Gemini, OpenRouter, Groq, Mistral, Ollama"""

    def __init__(
        self, model: str, api_key: str, base_url: str | None = None, effort: str | None = None, http_client=None
    ):
        self.name = model
        self._effort = effort
        self._client = openai.AsyncOpenAI(
            api_key=api_key, base_url=base_url, http_client=http_client
        )

    async def reply(
        self, system: str, messages: list[Message], tools: list[Tool]
    ) -> AssistantMessage:
        try:
            response = await self._client.chat.completions.create(
                model=self.name,
                reasoning_effort=self._effort or openai.omit,
                messages=[{"role": "system", "content": system}, *map(_to_native, messages)],
                tools=[
                    {
                        "type": "function",
                        "function": {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": tool.schema,
                        },
                    }
                    for tool in tools
                ],
            )
        except openai.APIStatusError as error:
            logger.exception("Модель %s вернула ошибку: %s", self.name, error.response.text)
            raise ModelError(explain_status(error.status_code, self.name, error.response.text)) from error
        except openai.APIConnectionError as error:
            logger.exception("Нет связи с моделью %s", self.name)
            raise ModelError("Нет связи с сервисом модели. Проверьте интернет и LLM_BASE_URL в .env") from error

        if not response.choices:
            raise ModelError("Модель вернула пустой ответ. Попробуйте ещё раз")
        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise ModelError("Ответ модели оборвался: он слишком длинный. Задайте вопрос точнее")
        if choice.finish_reason == "content_filter":
            raise ModelError("Модель отказалась отвечать на этот вопрос")
        calls = [call for call in choice.message.tool_calls or [] if call.type == "function"]
        return AssistantMessage(
            text=choice.message.content or "",
            tool_calls=tuple(
                ToolCall(call.id, call.function.name, _arguments(call.function.arguments)) for call in calls
            ),
            native=_assistant_message(choice.message, calls),
        )


def _assistant_message(message, calls: list) -> dict[str, Any]:
    native = {"role": "assistant", "content": message.content or ""}
    if calls:
        # Целиком, с полями провайдера: Gemini без своей подписи вызова отвечает ошибкой 400
        native["tool_calls"] = [call.model_dump(exclude_none=True) for call in calls]
    if reasoning := (message.model_extra or {}).get("reasoning_details"):
        native["reasoning_details"] = reasoning
    return native


def _to_native(message: Message) -> dict[str, Any]:
    match message:
        case UserMessage(text):
            return {"role": "user", "content": text}
        case ToolResult(call_id, text):
            return {"role": "tool", "tool_call_id": call_id, "content": text}
        case AssistantMessage(text, native=native):
            return native or {"role": "assistant", "content": text}


def _arguments(raw: str) -> dict[str, Any] | None:
    try:
        arguments = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return None
    return arguments if isinstance(arguments, dict) else None
