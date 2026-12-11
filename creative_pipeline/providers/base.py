"""Image provider interface.

Every GenAI backend implements one method: prompt in, PNG bytes out. The rest of the
pipeline never imports a vendor SDK directly.
"""
from __future__ import annotations

import io
from abc import ABC, abstractmethod

from PIL import Image


class ImageProvider(ABC):
    name: str = "base"
    # rough per-image list price in USD, used only for the cost estimate in the run report
    est_cost_per_image: float = 0.0

    @abstractmethod
    def generate(self, prompt: str, width: int = 1024, height: int = 1024) -> bytes:
        """Return PNG bytes for the prompt."""


def to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def normalize_png(data: bytes) -> bytes:
    """Re-encode whatever the vendor returned (webp, jpeg) as PNG."""
    return to_png_bytes(Image.open(io.BytesIO(data)))
