"""Draws assets/favicon-<theme>.png, one per color theme of core/theme.py.

A crosshair ring (the theme's accent) with a heartbeat line (its second accent) on the theme's
sidebar color. Needs Pillow (a Streamlit dependency): `python design/make_favicons.py`.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from core.theme import THEMES, favicon_name

SIZE = 1024  # drawn large, scaled down for smooth edges
OUT_SIZE = 256
ASSETS = Path(__file__).resolve().parent.parent / "assets"


def draw(background: str, ring: str, pulse: str) -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, SIZE - 1, SIZE - 1), radius=SIZE // 4, fill=background)
    c = SIZE // 2
    w = SIZE // 28
    r = int(SIZE * 0.32)
    d.ellipse((c - r, c - r, c + r, c + r), outline=ring, width=w)
    gap = int(SIZE * 0.09)
    for x1, y1, x2, y2 in (
        (c, c - r - gap, c, c - r + gap),
        (c, c + r - gap, c, c + r + gap),
        (c - r - gap, c, c - r + gap, c),
        (c + r - gap, c, c + r + gap, c),
    ):
        d.line((x1, y1, x2, y2), fill=ring, width=w)
    u = SIZE / 100  # the heartbeat line through the middle
    beat = [(18, 52), (38, 52), (44, 38), (52, 68), (59, 30), (65, 52), (82, 52)]
    points = [(x * u, y * u) for x, y in beat]
    d.line(points, fill=pulse, width=w, joint="curve")
    for x, y in (points[0], points[-1]):
        d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=pulse)
    return img.resize((OUT_SIZE, OUT_SIZE), Image.Resampling.LANCZOS)


if __name__ == "__main__":
    for name, palette in THEMES.items():
        draw(palette.sidebar, palette.brand, palette.brand_2).save(ASSETS / favicon_name(name))
