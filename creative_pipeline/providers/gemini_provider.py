"""Google Imagen via the google-genai SDK (free tier available through AI Studio).

Like the OpenAI adapter, the model is GEMINI_IMAGE_MODEL if set, otherwise the
newest Imagen "generate" model this key can list.
"""
from __future__ import annotations

import logging
import os
import re

from .base import ImageProvider, normalize_png

log = logging.getLogger(__name__)

FALLBACK_MODEL = "imagen-4.0-generate-001"


def pick_imagen_model(names: list[str]) -> str | None:
    ids = [n.split("/")[-1] for n in names]
    candidates = [m for m in ids if m.startswith("imagen") and "generate" in m]
    if not candidates:
        return None

    def key(m: str):
        nums = [int(n) for n in re.findall(r"\d+", m.split("-generate")[0])]
        lite = any(t in m for t in ("fast", "lite"))
        return (nums, not lite, "preview" not in m)

    return max(candidates, key=key)


class GeminiProvider(ImageProvider):
    name = "gemini"
    est_cost_per_image = 0.04

    def __init__(self, model: str | None = None):
        from google import genai  # optional dependency

        self.client = genai.Client(api_key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
        self.model = model or os.getenv("GEMINI_IMAGE_MODEL") or self._discover()
        log.info("Gemini image model: %s", self.model)

    def _discover(self) -> str:
        try:
            found = pick_imagen_model([m.name for m in self.client.models.list()])
            if found:
                return found
            log.warning("No Imagen model visible to this key; trying %s", FALLBACK_MODEL)
        except Exception as e:
            log.warning("Could not list Gemini models (%s); trying %s", e, FALLBACK_MODEL)
        return FALLBACK_MODEL

    def generate(self, prompt: str, width: int = 1024, height: int = 1024) -> bytes:
        from google.genai import types

        resp = self.client.models.generate_images(
            model=self.model,
            prompt=prompt,
            config=types.GenerateImagesConfig(number_of_images=1, aspect_ratio="1:1"),
        )
        if not resp.generated_images:
            raise RuntimeError("Imagen returned no image (prompt may have been filtered)")
        return normalize_png(resp.generated_images[0].image.image_bytes)
