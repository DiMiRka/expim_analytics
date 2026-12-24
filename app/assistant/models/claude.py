import logging
from typing import Any

import anthropic

from app.assistant.models.base import (
    MAX_ANSWER_TOKENS,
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


class ClaudeModel:
    def __init__(
        self, model: str, api_key: str, base_url: str | None = None, effort: str | None = None, http_client=None
    ):
        self.name = model
        self._effort = effort
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key, base_url=base_url, http_client=http_client
        )

    async def reply(
        self, system: str, messages: list[Message], tools: list[Tool]
    ) -> AssistantMessage:
        try:
            response = await self._client.messages.create(
                model=self.name,
                max_tokens=MAX_ANSWER_TOKENS,
                output_config={"effort": self._effort} if self._effort else anthropic.omit,
                system=system,
                messages=_to_native(messages),
                tools=[
                    {"name": tool.name, "description": tool.description, "input_schema": tool.schema}
                    for tool in tools
                ],
            )
        except anthropic.APIStatusError as error:
            logger.exception("Модель %s вернула ошибку: %s", self.name, error.response.text)
            raise ModelError(explain_status(error.status_code, self.name, error.response.text)) from error
        except anthropic.APIConnectionError as error:
            logger.exception("Нет связи с моделью %s", self.name)
            raise ModelError("Нет связи с сервисом модели. Проверьте интернет и LLM_BASE_URL в .env") from error

        if response.stop_reason == "refusal":
            raise ModelError("Модель отказалась отвечать на этот вопрос")
        if response.stop_reason not in ("end_turn", "tool_use", "stop_sequence"):
            raise ModelError("Ответ модели оборвался. Задайте вопрос точнее")
        return AssistantMessage(
            text="".join(block.text for block in response.content if block.type == "text"),
            tool_calls=tuple(
                ToolCall(block.id, block.name, block.input if isinstance(block.input, dict) else None)
                for block in response.content
                if block.type == "tool_use"
            ),
            native=response.content,
        )


def _to_native(messages: list[Message]) -> list[dict[str, Any]]:
    """Результаты всех инструментов одного шага Claude ждёт в одном сообщении"""
    native: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    for message in messages:
        match message:
            case ToolResult(call_id, text, is_error):
                if not results:
                    native.append({"role": "user", "content": results})
                results.append(
                    {"type": "tool_result", "tool_use_id": call_id, "content": text, "is_error": is_error}
                )
                continue
            case UserMessage(text):
                native.append({"role": "user", "content": text})
            case AssistantMessage(text, native=content):
                native.append({"role": "assistant", "content": content or text})
        results = []
    return native
