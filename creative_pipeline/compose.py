"""Turn one master hero image into a finished, on-brand post for a given aspect ratio.

Two layout strategies:
  * stack (1:1, 4:5, 9:16): hero fills the area above a brand-color copy band, so text
    never sits on top of the product. 9:16 keeps text out of the top/bottom ~13% where Stories/Reels UI sits.
  * split (16:9): hero on the right at full height (no product cropping), brand panel
    with headline + CTA on the left.

Returns the image plus layout metadata (logo box, text/scrim colors) that the
compliance checks use to verify the result instead of trusting it.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .models import SUPPORTED_RATIOS, BrandGuidelines


def hex_to_rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


@dataclass
class Layout:
    ratio: str
    size: tuple[int, int]
    strategy: str
    logo_box: tuple[int, int, int, int] | None = None
    text_box: tuple[int, int, int, int] | None = None
    text_rgb: tuple[int, int, int] = (255, 255, 255)
    scrim_rgb: tuple[int, int, int] = (0, 0, 0)
    headline_lines: list[str] = field(default_factory=list)
    font_px: int = 0


def cover_crop(img: Image.Image, size: tuple[int, int], focal=(0.5, 0.5)) -> Image.Image:
    """Scale to cover `size`, then crop around a focal point (0..1, 0..1)."""
    tw, th = size
    scale = max(tw / img.width, th / img.height)
    resized = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    fx, fy = focal
    left = min(max(int(resized.width * fx - tw / 2), 0), resized.width - tw)
    top = min(max(int(resized.height * fy - th / 2), 0), resized.height - th)
    return resized.crop((left, top, left + tw, top + th))


def _font(path: str, px: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, px)
    except OSError:
        return ImageFont.load_default(size=px)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit_text(draw, text, font_path, max_w, max_h, start_px, min_px=28, max_lines=3):
    """Largest font size where the wrapped headline fits the box."""
    px = start_px
    while px >= min_px:
        f = _font(font_path, px)
        lines = _wrap(draw, text, f, max_w)
        line_h = int(px * 1.18)
        widest = max((draw.textlength(l, font=f) for l in lines), default=0)
        if len(lines) <= max_lines and line_h * len(lines) <= max_h and widest <= max_w:
            return f, lines, line_h, px
        px -= 2
    f = _font(font_path, min_px)
    return f, _wrap(draw, text, f, max_w), int(min_px * 1.18), min_px


def _paste_logo(canvas: Image.Image, logo: Image.Image, box_w: int, xy: tuple[int, int]):
    scale = box_w / logo.width
    lg = logo.resize((box_w, max(1, int(logo.height * scale))), Image.LANCZOS)
    canvas.alpha_composite(lg, xy)
    return (xy[0], xy[1], xy[0] + lg.width, xy[1] + lg.height)


def _draw_cta(draw, text, font_path, px, x, y, fill, text_fill):
    if not text:
        return y
    f = _font(font_path, px)
    tw = draw.textlength(text, font=f)
    pad_x, pad_y = int(px * 0.9), int(px * 0.45)
    h = px + 2 * pad_y
    draw.rounded_rectangle([x, y, x + tw + 2 * pad_x, y + h], radius=h // 2, fill=fill)
    draw.text((x + pad_x, y + pad_y - int(px * 0.08)), text, font=f, fill=text_fill)
    return y + h


def compose(
    hero_png: bytes,
    ratio: str,
    message: str,
    cta: str,
    brand: BrandGuidelines,
    root: Path,
) -> tuple[bytes, Layout]:
    size = SUPPORTED_RATIOS[ratio]
    W, H = size
    hero = Image.open(io.BytesIO(hero_png)).convert("RGB")
    logo = Image.open(root / brand.logo).convert("RGBA")
    font_path = str(root / brand.font)
    primary = hex_to_rgb(brand.primary_colors[0])
    accent = hex_to_rgb(brand.primary_colors[1] if len(brand.primary_colors) > 1 else brand.text_color)
    text_rgb = hex_to_rgb(brand.text_color)
    m = int(min(W, H) * 0.05)  # margin

    if ratio == "16:9":
        layout = Layout(ratio, size, "split", text_rgb=text_rgb, scrim_rgb=primary)
        canvas = Image.new("RGBA", size, primary + (255,))
        img_w = H  # square hero at full height on the right
        canvas.paste(cover_crop(hero, (img_w, H)), (W - img_w, 0))
        d = ImageDraw.Draw(canvas)
        panel_w = W - img_w
        layout.logo_box = _paste_logo(canvas, logo, int(panel_w * 0.5), (m * 2, m * 2))
        tx, max_w = m * 2, panel_w - m * 4
        max_h = int(H * 0.45)
        f, lines, lh, px = fit_text(d, message, font_path, max_w, max_h, start_px=86)
        cta_px = max(30, int(px * 0.5))
        block_h = lh * len(lines) + (m + int(cta_px * 1.9) if cta else 0)
        # vertically center the copy block in the space below the logo
        area_top = layout.logo_box[3] + m
        top = max(area_top, area_top + (H - area_top - m * 2 - block_h) // 2)
        y = top
        for line in lines:
            d.text((tx, y), line, font=f, fill=text_rgb)
            y += lh
        layout.text_box = (tx, top, tx + max_w, y)
        _draw_cta(d, cta, font_path, cta_px, tx, y + m, accent, primary)
    else:
        layout = Layout(ratio, size, "stack", text_rgb=text_rgb, scrim_rgb=primary)
        # Story formats: keep content out of platform UI zones
        safe_top = int(H * 0.13) if ratio == "9:16" else 0
        safe_bottom = int(H * 0.13) if ratio == "9:16" else 0
        band_h = int(H * (0.26 if ratio == "9:16" else 0.30))
        band_top = H - safe_bottom - band_h
        # The hero fills only the area above the copy band, so the band never
        # covers the product; everything below is solid brand color.
        canvas = Image.new("RGBA", size, primary + (255,))
        canvas.paste(cover_crop(hero, (W, band_top), focal=(0.5, 0.5)), (0, 0))
        layout.logo_box = _paste_logo(canvas, logo, int(W * 0.34), (m, m + safe_top))
        d = ImageDraw.Draw(canvas)
        max_w = W - 2 * m
        cta_px = int(W * 0.034)
        cta_h = int(cta_px * 1.9) if cta else 0
        max_h = band_h - 2 * m - cta_h - m // 2
        f, lines, lh, px = fit_text(d, message, font_path, max_w, max_h, start_px=int(W * 0.075))
        y = band_top + m
        for line in lines:
            d.text((m, y), line, font=f, fill=text_rgb)
            y += lh
        layout.text_box = (m, band_top + m, W - m, y)
        _draw_cta(d, cta, font_path, cta_px, m, y + m // 2, accent, primary)

    layout.headline_lines = lines
    layout.font_px = px
    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue(), layout
