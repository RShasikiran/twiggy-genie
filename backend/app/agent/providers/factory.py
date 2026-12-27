"""Factory selecting the configured LLM provider (or None for deterministic fallback)."""

from __future__ import annotations

from app.agent.providers.anthropic import AnthropicProvider
from app.agent.providers.base import LLMProvider
from app.agent.providers.gemini import GeminiProvider
from app.agent.providers.openai_compat import OpenAICompatibleProvider
from app.core.config import get_settings


def get_llm_provider() -> LLMProvider | None:
    settings = get_settings()
    choice = (settings.llm_provider or "auto").strip().lower()

    if choice == "deterministic":
        return None

    if choice == "gemini":
        if settings.gemini_api_key:
            return GeminiProvider(api_key=settings.gemini_api_key, model=settings.gemini_model)
        return None

    if choice == "openai":
        if settings.llm_api_key:
            return OpenAICompatibleProvider(
                api_key=settings.llm_api_key,
                base_url=settings.llm_base_url,
                model=settings.llm_model,
            )
        return None

    if choice == "anthropic":
        if settings.anthropic_api_key:
            return AnthropicProvider(api_key=settings.anthropic_api_key, model=settings.anthropic_model)
        return None

    # Auto mode: pick first configured provider
    if settings.gemini_api_key:
        return GeminiProvider(api_key=settings.gemini_api_key, model=settings.gemini_model)
    if settings.llm_api_key:
        return OpenAICompatibleProvider(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
        )
    if settings.anthropic_api_key:
        return AnthropicProvider(api_key=settings.anthropic_api_key, model=settings.anthropic_model)
    return None
