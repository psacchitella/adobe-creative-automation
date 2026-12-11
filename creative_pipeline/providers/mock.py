"""Offline provider: deterministic placeholder art, zero API keys.

Lets reviewers run the whole pipeline (crop, localize, overlay, compliance, report)
without credentials, and makes the test suite hermetic. Output is seeded by the prompt,
so the same brief always produces the same image.
"""
from __future__ import annotations

import hashlib
import random

from PIL import Image, ImageDraw, ImageFilter

from .base import ImageProvider, to_png_bytes


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


class MockProvider(ImageProvider):
    name = "mock"
    est_cost_per_image = 0.0

    def __init__(self, palette: list[str] | None = None):
        self.palette = [_hex(c) for c in (palette or ["#0B6E4F", "#F2A541", "#F7F3E9"])]

    def generate(self, prompt: str, width: int = 1024, height: int = 1024) -> bytes:
        seed = int(hashlib.sha256(prompt.encode()).hexdigest()[:8], 16)
        rnd = random.Random(seed)
        top = self.palette[0]
        bottom = _mix(self.palette[-1], self.palette[0], 0.25)

        img = Image.new("RGB", (width, height))
        px = ImageDraw.Draw(img)
        for y in range(height):
            px.line([(0, y), (width, y)], fill=_mix(top, bottom, y / height))

        # soft bokeh circles for depth
        bokeh = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bokeh)
        for _ in range(14):
            r = rnd.randint(width // 20, width // 6)
            x, y = rnd.randint(0, width), rnd.randint(0, height)
            col = rnd.choice(self.palette)
            bd.ellipse([x - r, y - r, x + r, y + r], fill=col + (70,))
        bokeh = bokeh.filter(ImageFilter.GaussianBlur(width // 60))
        img = Image.alpha_composite(img.convert("RGBA"), bokeh)

        # a stylized product silhouette, shape chosen from the prompt
        d = ImageDraw.Draw(img)
        p = prompt.lower()
        cx, cy = width // 2, int(height * 0.52)
        accent = self.palette[1] if len(self.palette) > 1 else (240, 240, 240)
        body = (250, 250, 248)
        shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(shadow).ellipse(
            [cx - width * 0.18, cy + height * 0.26, cx + width * 0.18, cy + height * 0.31],
            fill=(0, 0, 0, 90),
        )
        img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(12)))
        d = ImageDraw.Draw(img)
        if any(k in p for k in ("sunscreen", "lotion", "tube", "cream", "spf")):
            w, h = width * 0.22, height * 0.5
            d.rounded_rectangle([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], radius=int(w * 0.3), fill=body)
            d.rectangle([cx - w * 0.3, cy + h / 2 - 4, cx + w * 0.3, cy + h / 2 + h * 0.12], fill=accent)
            d.rounded_rectangle([cx - w / 2, cy - h * 0.1, cx + w / 2, cy + h * 0.12], radius=6, fill=accent)
        elif "can" in p.split():
            w, h = width * 0.22, height * 0.42
            d.rounded_rectangle([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], radius=int(w * 0.12), fill=body)
            d.rectangle([cx - w / 2, cy - h * 0.15, cx + w / 2, cy + h * 0.2], fill=accent)
        else:  # bottle
            w, h = width * 0.2, height * 0.46
            d.rounded_rectangle([cx - w / 2, cy - h / 2 + h * 0.18, cx + w / 2, cy + h / 2], radius=int(w * 0.35), fill=body)
            d.rectangle([cx - w * 0.18, cy - h / 2, cx + w * 0.18, cy - h / 2 + h * 0.2], fill=body)
            d.rectangle([cx - w * 0.22, cy - h / 2 - h * 0.06, cx + w * 0.22, cy - h / 2 + h * 0.02], fill=accent)
            d.rectangle([cx - w / 2, cy, cx + w / 2, cy + h * 0.2], fill=accent)
        d.text((16, height - 28), "MOCK GENAI PLACEHOLDER", fill=(255, 255, 255))
        return to_png_bytes(img)
