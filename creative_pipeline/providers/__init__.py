"""Provider factory. Choose with --provider or IMAGE_PROVIDER (default: auto)."""
from __future__ import annotations

import logging
import os

from .base import ImageProvider
from .mock import MockProvider

log = logging.getLogger(__name__)

PROVIDERS = ("auto", "mock", "openai", "gemini", "firefly")


def make_provider(name: str | None, palette: list[str] | None = None) -> ImageProvider:
    name = (name or os.getenv("IMAGE_PROVIDER", "auto")).lower()
    if name == "auto":
        # prefer the real thing when credentials exist, otherwise stay offline
        if os.getenv("FIREFLY_CLIENT_ID") and os.getenv("FIREFLY_CLIENT_SECRET"):
            name = "firefly"
        elif os.getenv("OPENAI_API_KEY"):
            name = "openai"
        elif os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
            name = "gemini"
        else:
            name = "mock"
        log.info("Provider auto-selected: %s", name)

    if name == "mock":
        return MockProvider(palette)
    if name == "openai":
        from .openai_provider import OpenAIProvider

        return OpenAIProvider()
    if name == "gemini":
        from .gemini_provider import GeminiProvider

        return GeminiProvider()
    if name == "firefly":
        from .firefly import FireflyProvider

        return FireflyProvider()
    raise ValueError(f"unknown provider '{name}', choose from {PROVIDERS}")
