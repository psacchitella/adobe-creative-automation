"""Regenerates the sample brand logo and the sample 'uploaded' product photo.

These stand in for assets a creative team would upload. Run once:
    python tools/make_sample_assets.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
BOLD = str(ROOT / "assets/fonts/DejaVuSans-Bold.ttf")
TEAL, AMBER, CREAM = (11, 93, 99), (244, 162, 89), (247, 243, 233)


def logo():
    W, H = 640, 170
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=34, fill=TEAL + (255,))
    cx, cy, r = 92, H // 2, 46
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=AMBER + (255,))
    for i in range(12):
        import math
        a = i * math.pi / 6
        d.line([(cx + math.cos(a) * (r + 8), cy + math.sin(a) * (r + 8)),
                (cx + math.cos(a) * (r + 20), cy + math.sin(a) * (r + 20))], fill=AMBER + (255,), width=6)
    f = ImageFont.truetype(BOLD, 64)
    d.text((168, H // 2 - 38), "Brightwell", font=f, fill=CREAM + (255,))
    out = ROOT / "assets/brand/logo.png"
    img.save(out)
    print("wrote", out)


def citrus_can_photo():
    W = H = 1400
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(252 - 20 * t), int(214 - 40 * t), int(170 - 50 * t)))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    # citrus slices
    for (x, y, r, col) in [(250, 980, 170, (255, 196, 0)), (1150, 1020, 150, (255, 140, 40)),
                           (1180, 360, 110, (255, 214, 40)), (230, 330, 90, (255, 160, 60))]:
        ld.ellipse([x - r, y - r, x + r, y + r], fill=col + (255,))
        ld.ellipse([x - r * .85, y - r * .85, x + r * .85, y + r * .85], fill=(255, 245, 200, 255))
        import math
        for i in range(10):
            a = i * math.pi / 5
            ld.pieslice([x - r * .8, y - r * .8, x + r * .8, y + r * .8], math.degrees(a) + 3,
                        math.degrees(a) + 33, fill=col + (230,))
    img = Image.alpha_composite(img.convert("RGBA"), layer.filter(ImageFilter.GaussianBlur(3)))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse([500, 1110, 900, 1170], fill=(0, 0, 0, 110))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(18)))
    d = ImageDraw.Draw(img)
    # can
    d.rounded_rectangle([540, 380, 860, 1140], radius=46, fill=(236, 238, 240))
    d.rectangle([540, 520, 860, 1000], fill=TEAL)
    d.rectangle([540, 760, 860, 840], fill=AMBER)
    d.ellipse([548, 360, 852, 420], fill=(205, 208, 212))
    f = ImageFont.truetype(BOLD, 46)
    d.text((700, 620), "CITRUS", font=f, fill=CREAM, anchor="mm")
    d.text((700, 680), "SPARKLING", font=ImageFont.truetype(BOLD, 34), fill=CREAM, anchor="mm")
    d.rectangle([552, 420, 566, 1110], fill=(255, 255, 255))  # highlight
    out = ROOT / "assets/products/citrus-sparkling-water/hero.png"
    img.convert("RGB").save(out)
    print("wrote", out)


if __name__ == "__main__":
    logo()
    citrus_can_photo()
