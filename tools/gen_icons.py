"""Генерация иконок PWA для booksvc.

Запуск: python3 tools/gen_icons.py
Пишет PNG в booksvc/static/icons/.
"""
from __future__ import annotations

import os
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "booksvc", "static", "icons")

BG_TOP = (32, 33, 36)
BG_BOTTOM = (17, 18, 20)
ACCENT = (232, 179, 76)
PAGE = (244, 241, 234)


def rounded(draw, box, radius, fill):
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def render(size: int, maskable: bool = False) -> Image.Image:
    scale = 4
    s = size * scale
    img = Image.new("RGB", (s, s), BG_BOTTOM)
    d = ImageDraw.Draw(img)

    # фон: вертикальный градиент
    for y in range(s):
        t = y / max(1, s - 1)
        col = tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3))
        d.line([(0, y), (s, y)], fill=col)

    # рамка-обложка
    pad = int(s * (0.30 if maskable else 0.20))
    box = (pad, pad, s - pad, s - pad)
    rounded(d, box, int(s * 0.06), PAGE)
    d.rounded_rectangle(box, radius=int(s * 0.06), outline=ACCENT, width=max(2, int(s * 0.012)))

    # корешок
    spine = int((box[2] - box[0]) * 0.16)
    d.rectangle((box[0], box[1], box[0] + spine, box[3]), fill=ACCENT)

    # строки текста
    x0 = box[0] + spine + int(s * 0.07)
    x1 = box[2] - int(s * 0.06)
    y = box[1] + int(s * 0.12)
    step = int(s * 0.075)
    widths = [1.0, 0.82, 0.94, 0.6, 0.88, 0.7]
    for i, w in enumerate(widths):
        if y + step > box[3] - int(s * 0.06):
            break
        xr = x0 + int((x1 - x0) * w)
        d.rounded_rectangle((x0, y, xr, y + int(step * 0.34)),
                            radius=int(step * 0.17),
                            fill=(120, 118, 112) if i else (70, 68, 64))
        y += step

    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    for size in (192, 256, 384, 512):
        render(size).save(os.path.join(OUT, f"icon-{size}.png"), optimize=True)
    render(512, maskable=True).save(os.path.join(OUT, "icon-maskable-512.png"), optimize=True)
    render(180).save(os.path.join(OUT, "apple-touch-icon.png"), optimize=True)
    render(32).save(os.path.join(OUT, "favicon-32.png"), optimize=True)
    print("ok:", sorted(os.listdir(OUT)))


if __name__ == "__main__":
    main()
