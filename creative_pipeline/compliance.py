"""Legal and brand compliance checks.

Legal checks run BEFORE generation (shift left: do not pay for images whose copy will be
rejected). Brand checks run AFTER composition on the actual pixels, so they verify the
output rather than trusting the layout code.
"""
from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml
from PIL import Image

from .compose import Layout, hex_to_rgb
from .models import BrandGuidelines


@dataclass
class Finding:
    check: str
    status: str  # pass | warn | fail
    detail: str

    def to_dict(self):
        return asdict(self)


@dataclass
class LegalRule:
    term: str
    severity: str  # warn | block
    reason: str
    categories: list[str] = field(default_factory=list)  # empty = all categories
    locales: list[str] = field(default_factory=list)  # language prefixes, empty = all


def _fold(s: str) -> str:
    """Lowercase and strip accents so 'GARANTÍA' matches 'garantia'."""
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def load_legal_rules(path: str | Path) -> list[LegalRule]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return [LegalRule(**r) for r in data.get("rules", [])]


def legal_check(text: str, locale: str, category: str, rules: list[LegalRule]) -> list[Finding]:
    folded = _fold(text)
    lang = locale.split("-")[0].lower()
    out: list[Finding] = []
    for r in rules:
        if r.categories and category not in r.categories:
            continue
        if r.locales and lang not in [l.lower() for l in r.locales]:
            continue
        if re.search(rf"(?<!\w){re.escape(_fold(r.term))}(?!\w)", folded):
            out.append(
                Finding(
                    "legal:prohibited_term",
                    "fail" if r.severity == "block" else "warn",
                    f"'{r.term}' ({locale}): {r.reason}",
                )
            )
    return out


# ---------------- brand checks on rendered pixels ----------------

def _pixels(img: Image.Image) -> list[tuple[int, int, int]]:
    """RGB pixel tuples (portable across Pillow versions; getdata() is deprecated)."""
    raw = img.convert("RGB").tobytes()
    return [tuple(raw[i : i + 3]) for i in range(0, len(raw), 3)]


def _luminance(rgb) -> float:
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a, b) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def check_logo(img: Image.Image, layout: Layout, logo_path: Path) -> Finding:
    """Verify the logo pixels are actually in the expected box (not covered or cropped)."""
    if not layout.logo_box:
        return Finding("brand:logo_present", "fail", "no logo placed")
    x0, y0, x1, y1 = layout.logo_box
    if x0 < 0 or y0 < 0 or x1 > img.width or y1 > img.height:
        return Finding("brand:logo_present", "fail", f"logo box {layout.logo_box} out of frame")
    region = img.crop(layout.logo_box).convert("RGB")
    logo = Image.open(logo_path).convert("RGBA").resize(region.size, Image.LANCZOS)
    diffs, n = 0.0, 0
    rp, lp = region.load(), logo.load()
    for y in range(0, region.height, 2):
        for x in range(0, region.width, 2):
            r, g, b, a = lp[x, y]
            if a > 200:  # only compare opaque logo pixels
                pr = rp[x, y]
                diffs += (abs(pr[0] - r) + abs(pr[1] - g) + abs(pr[2] - b)) / 3
                n += 1
    mad = diffs / max(n, 1)
    status = "pass" if n and mad < 12 else "fail"
    return Finding("brand:logo_present", status, f"logo pixel match error {mad:.1f} (<12 passes)")


def check_brand_colors(img: Image.Image, brand: BrandGuidelines) -> Finding:
    small = img.convert("RGB").resize((160, int(160 * img.height / img.width)))
    targets = [hex_to_rgb(c) for c in brand.primary_colors]
    px = _pixels(small)
    near = sum(
        1 for p in px if any(sum((p[i] - t[i]) ** 2 for i in range(3)) < 45**2 for t in targets)
    )
    ratio = near / len(px)
    status = "pass" if ratio >= brand.min_brand_color_ratio else "warn"
    return Finding(
        "brand:color_presence", status,
        f"{ratio:.0%} of pixels within tolerance of brand palette (min {brand.min_brand_color_ratio:.0%})",
    )


def check_text_contrast(img: Image.Image, layout: Layout, brand: BrandGuidelines) -> Finding:
    if not layout.text_box:
        return Finding("brand:text_contrast", "fail", "no headline rendered")
    region = img.crop(layout.text_box).convert("RGB").resize((64, 32))
    px = sorted(_pixels(region), key=_luminance)
    # background = the pixels least like the text color (text covers a minority of the box)
    text_l = _luminance(layout.text_rgb)
    bg = px[: len(px) // 2] if text_l > 0.5 else px[len(px) // 2 :]
    avg = tuple(sum(p[i] for p in bg) // len(bg) for i in range(3))
    cr = contrast_ratio(layout.text_rgb, avg)
    status = "pass" if cr >= brand.min_text_contrast else "fail"
    return Finding("brand:text_contrast", status, f"contrast {cr:.1f}:1 (WCAG AA needs {brand.min_text_contrast}:1)")


def check_safe_zone(layout: Layout) -> Finding:
    W, H = layout.size
    if layout.ratio != "9:16" or not layout.text_box:
        return Finding("layout:safe_zone", "pass", "n/a for this format" if layout.ratio != "9:16" else "")
    _, top, _, bottom = layout.text_box
    ok = top >= H * 0.13 and bottom <= H * 0.87
    return Finding("layout:safe_zone", "pass" if ok else "fail", "headline inside Stories/Reels safe area")


def check_headline_fit(layout: Layout) -> Finding:
    ok = 1 <= len(layout.headline_lines) <= 3 and layout.font_px >= 28
    return Finding(
        "layout:headline_fit", "pass" if ok else "warn",
        f"{len(layout.headline_lines)} line(s) at {layout.font_px}px",
    )


def brand_checks(png: bytes, layout: Layout, brand: BrandGuidelines, root: Path) -> list[Finding]:
    img = Image.open(io.BytesIO(png))
    return [
        check_logo(img, layout, root / brand.logo),
        check_brand_colors(img, brand),
        check_text_contrast(img, layout, brand),
        check_safe_zone(layout),
        check_headline_fit(layout),
    ]


def rollup(findings: list[Finding]) -> str:
    s = {f.status for f in findings}
    return "fail" if "fail" in s else "warn" if "warn" in s else "pass"
