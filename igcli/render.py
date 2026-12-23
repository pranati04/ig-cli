"""Render images in the terminal.

Prefers native image protocols (real pixels, like imgcat/kitty icat):
- iTerm2/WezTerm/vscode: OSC 1337 inline-image escape
- Kitty/Ghostty: APC kitty graphics protocol

Falls back to ANSI truecolor half-block art ('▀' = 2 vertical pixels per
cell) on terminals without image support.
"""

from __future__ import annotations

import base64
import io
import os
import sys
from pathlib import Path
from typing import cast

import requests
from PIL import Image


def image_from_url(url: str, timeout: int = 30) -> Image.Image:
    resp = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
    resp.raise_for_status()
    return Image.open(io.BytesIO(resp.content))


def image_from_path(path: Path) -> Image.Image:
    return Image.open(path)


def _detect_protocol() -> str:
    term = os.environ.get("TERM", "")
    tp = os.environ.get("TERM_PROGRAM", "").lower()
    if os.environ.get("KITTY_WINDOW_ID") or "kitty" in term or "ghostty" in tp:
        return "kitty"
    if os.environ.get("WEZTERM_PANE") or tp in ("iterm.app", "wezterm", "vscode"):
        return "iterm"
    return "ansi"


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _write(data: str) -> None:
    sys.stdout.write(data)
    sys.stdout.flush()


def _render_iterm(img: Image.Image, width: int) -> str:
    """OSC 1337 inline image; width is in terminal cells."""
    b64 = base64.b64encode(_png_bytes(img)).decode()
    seq = f"\x1b]1337;File=inline=1;preserveAspectRatio=1;width={width}:{b64}\x07"
    _write(seq + "\n")
    return ""


def _render_kitty(img: Image.Image, width: int) -> str:
    """Kitty APC graphics protocol, chunked base64 PNG."""
    w_px, h_px = img.size
    b64 = base64.b64encode(_png_bytes(img)).decode()
    chunk = 4096
    parts = []
    for i in range(0, len(b64), chunk):
        piece = b64[i : i + chunk]
        m = 1 if i + chunk < len(b64) else 0
        if i == 0:
            # transmit + display, PNG format, size metadata, fit width cells
            parts.append(f"\x1b_Ga=T,f=100,s={w_px},v={h_px},c={width},m={m};{piece}\x1b\\")
        else:
            parts.append(f"\x1b_Gm={m};{piece}\x1b\\")
    _write("".join(parts) + "\n")
    return ""


def _rgb(img: Image.Image, x: int, y: int) -> tuple[int, int, int]:
    return cast(tuple[int, int, int], img.getpixel((x, y)))


def render_image(img: Image.Image, width: int = 60) -> str:
    """ANSI half-block art (fallback path)."""
    img = img.convert("RGB")
    w_px, h_px = img.size
    new_h = max(2, int(h_px * (width / w_px) * 0.5) * 2)
    img = img.resize((width, new_h), Image.Resampling.LANCZOS)
    lines = []
    for y in range(0, new_h, 2):
        parts = []
        for x in range(width):
            r1, g1, b1 = _rgb(img, x, y)
            r2, g2, b2 = _rgb(img, x, y + 1) if y + 1 < new_h else (0, 0, 0)
            parts.append(f"\x1b[38;2;{r1};{g1};{b1}m\x1b[48;2;{r2};{g2};{b2}m▀")
        parts.append("\x1b[0m")
        lines.append("".join(parts))
    return "\n".join(lines)


def show(url_or_path, width: int = 60) -> None:
    """Display an image — native protocol when available, ANSI fallback."""
    if str(url_or_path).startswith("http"):
        img = image_from_url(str(url_or_path))
    else:
        img = image_from_path(Path(url_or_path))

    proto = _detect_protocol()
    if proto == "iterm":
        _render_iterm(img, width)
    elif proto == "kitty":
        _render_kitty(img, width)
    else:
        # not through Rich: it would wrap the escape codes at the terminal width
        _write(render_image(img, width) + "\n")
