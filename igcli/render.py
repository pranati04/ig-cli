"""Render images as ANSI truecolor art — view media without leaving the terminal.

Each terminal cell shows two vertical pixels via the upper-half block
glyph '▀' (foreground = top pixel, background = bottom pixel).
"""

from __future__ import annotations

import io
from pathlib import Path

import requests
from PIL import Image


def image_from_url(url: str, timeout: int = 30) -> Image.Image:
    resp = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
    resp.raise_for_status()
    return Image.open(io.BytesIO(resp.content))


def image_from_path(path: Path) -> Image.Image:
    return Image.open(path)


def render_image(img: Image.Image, width: int = 60) -> str:
    """ANSI string rendering of `img` at `width` columns (2 rows per char)."""
    img = img.convert("RGB")
    w_px, h_px = img.size
    # character cells are ~2x taller than wide; 2 vertical pixels per row
    new_h = max(2, int(h_px * (width / w_px) * 0.5) * 2)
    img = img.resize((width, new_h), Image.LANCZOS)
    px = img.load()
    lines = []
    for y in range(0, new_h, 2):
        parts = []
        for x in range(width):
            r1, g1, b1 = px[x, y]
            r2, g2, b2 = px[x, y + 1] if y + 1 < new_h else (0, 0, 0)
            parts.append(f"\x1b[38;2;{r1};{g1};{b1}m\x1b[48;2;{r2};{g2};{b2}m▀")
        parts.append("\x1b[0m")
        lines.append("".join(parts))
    return "\n".join(lines)


def show(url_or_path, width: int = 60) -> None:
    """Print an image to the terminal."""
    from .output import console

    if str(url_or_path).startswith("http"):
        img = image_from_url(str(url_or_path))
    else:
        img = image_from_path(Path(url_or_path))
    console.print(render_image(img, width))
