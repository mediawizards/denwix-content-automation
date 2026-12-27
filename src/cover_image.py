"""Branded cover image (1000x420): title, tool name, denwix.com and a screenshot card."""
from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

log = logging.getLogger("cover")

W, H = 1000, 420
BOLD_FONTS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
REGULAR_FONTS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
]


def _font(paths: list[str], size: int):
    for p in paths:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int, max_lines: int) -> list[str]:
    words, lines, line = text.split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while lines[-1] and draw.textlength(lines[-1] + "…", font=font) > width:
            lines[-1] = lines[-1].rsplit(" ", 1)[0]
        lines[-1] += "…"
    return lines


COVER_NAME = "cover-v2.png"  # new name so platforms that cache by URL pick up the fixed layout


def make_cover(title: str, label: str, screenshot: Path | None, dest: Path) -> Path:
    img = Image.new("RGB", (W, H))
    top, bottom = (15, 32, 77), (37, 99, 235)
    for y in range(H):
        t = y / H
        ImageDraw.Draw(img).line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    draw = ImageDraw.Draw(img)
    text_w = 900

    if screenshot and screenshot.exists():
        with Image.open(screenshot) as shot:
            shot = shot.convert("RGB")
            shot.thumbnail((360, 300))
            card = Image.new("RGBA", (shot.width + 16, shot.height + 16), (0, 0, 0, 0))
            shadow = Image.new("RGBA", card.size, (0, 0, 0, 110)).filter(ImageFilter.GaussianBlur(6))
            x, y = W - shot.width - 50, (H - shot.height) // 2
            img.paste(shadow, (x - 4, y + 4), shadow)
            frame = Image.new("RGB", (shot.width + 8, shot.height + 8), (255, 255, 255))
            frame.paste(shot, (4, 4))
            img.paste(frame, (x - 4, y - 4))
            text_w = x - 4 - 50 - 36  # keep a clear gap between the title and the screenshot card

    pill_font = _font(BOLD_FONTS, 18)
    pill = label.upper()[:40]
    while draw.textlength(pill, font=pill_font) + 28 > text_w and " " in pill:
        pill = pill.rsplit(" ", 1)[0]
    pw = int(draw.textlength(pill, font=pill_font)) + 28
    draw.rounded_rectangle([50, 48, 50 + pw, 84], radius=18, fill=(250, 204, 21))
    draw.text((64, 55), pill, font=pill_font, fill=(15, 23, 42))

    size = 44
    while size >= 28:
        title_font = _font(BOLD_FONTS, size)
        lines = _wrap(draw, title, title_font, text_w, 4)
        fits = all(draw.textlength(line, font=title_font) <= text_w for line in lines)
        if fits and len(lines) <= 4 and not lines[-1].endswith("…"):
            break
        size -= 4
    y = 110
    for line in lines:
        draw.text((50, y), line, font=title_font, fill=(255, 255, 255))
        y += int(size * 1.22)

    foot = _font(REGULAR_FONTS, 20)
    draw.text((50, H - 52), "denwix.com  ·  free online tools", font=foot, fill=(203, 213, 225))
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG", optimize=True)
    log.info("Cover image saved (%d KB)", dest.stat().st_size // 1024)
    return dest
