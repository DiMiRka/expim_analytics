import os
from importlib import import_module

from app.assistant.models.base import ChatModel, ModelError

ADAPTERS = {
    "openai": ("openai_compatible", "OpenAICompatibleModel"),
    "anthropic": ("claude", "ClaudeModel"),
}


def load_model() -> ChatModel | None:
    """Модель из переменных окружения. None, если ключ не задан"""
    provider = os.getenv("LLM_PROVIDER") or "openai"
    model, api_key = os.getenv("LLM_MODEL"), os.getenv("LLM_API_KEY")
    if not api_key:
        return None
    if provider not in ADAPTERS:
        raise ModelError(f"LLM_PROVIDER в .env должен быть одним из: {', '.join(ADAPTERS)}")
    if not model:
        raise ModelError("Укажите LLM_MODEL в .env")
    # SDK провайдеров загружаются секундами, поэтому подключаем только выбранный
    module, adapter = ADAPTERS[provider]
    return getattr(import_module(f"{__name__}.{module}"), adapter)(
        model, api_key, os.getenv("LLM_BASE_URL") or None, os.getenv("LLM_EFFORT") or None
    )
