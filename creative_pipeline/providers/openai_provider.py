"""OpenAI image generation (GPT Image models).

OpenAI renames and retires image models regularly (gpt-image-1 is no longer served
to every account), so the model is resolved at startup:
  1. OPENAI_IMAGE_MODEL if set
  2. otherwise the best GPT Image model this key can see, via the models endpoint
"""
from __future__ import annotations

import base64
import logging
import os
import re

from .base import ImageProvider, normalize_png

log = logging.getLogger(__name__)

FALLBACK_MODEL = "gpt-image-2"


def _version_key(model_id: str):
    """Sort key: higher version first, full models before -mini/-flare variants."""
    nums = [int(n) for n in re.findall(r"\d+", model_id)]
    lite = any(t in model_id for t in ("mini", "nano", "flare", "lite"))
    return (nums, not lite, "latest" not in model_id)


def pick_image_model(model_ids: list[str]) -> str | None:
    candidates = [m for m in model_ids if m.startswith("gpt-image")]
    if not candidates:
        candidates = [m for m in model_ids if "image" in m and m.startswith("chatgpt")]
    return max(candidates, key=_version_key) if candidates else None


class OpenAIProvider(ImageProvider):
    name = "openai"
    est_cost_per_image = 0.04

    def __init__(self, model: str | None = None):
        from openai import OpenAI  # optional dependency

        self.client = OpenAI()  # reads OPENAI_API_KEY
        self.model = model or os.getenv("OPENAI_IMAGE_MODEL") or self._discover()
        log.info("OpenAI image model: %s", self.model)

    def _discover(self) -> str:
        try:
            ids = [m.id for m in self.client.models.list()]
            found = pick_image_model(ids)
            if found:
                return found
            log.warning("No GPT Image model visible to this key; trying %s", FALLBACK_MODEL)
        except Exception as e:
            log.warning("Could not list OpenAI models (%s); trying %s", e, FALLBACK_MODEL)
        return FALLBACK_MODEL

    def generate(self, prompt: str, width: int = 1024, height: int = 1024) -> bytes:
        # Ask for a square master; every aspect ratio is derived from it downstream.
        resp = self.client.images.generate(model=self.model, prompt=prompt, size="1024x1024", n=1)
        item = resp.data[0]
        if getattr(item, "b64_json", None):
            return normalize_png(base64.b64decode(item.b64_json))
        import requests  # some models return a URL instead of base64

        r = requests.get(item.url, timeout=120)
        r.raise_for_status()
        return normalize_png(r.content)
