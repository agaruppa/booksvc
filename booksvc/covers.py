"""Обложки: превью из байтов, заглушка, кеш в covers/."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

PLACEHOLDER_COLORS = [(120, 120, 130), (140, 110, 90), (90, 110, 130), (110, 130, 100)]


def _pil():
    from PIL import Image  # noqa: WPS433
    return Image


def previews(data: bytes, out_dir: Path, key: str, sizes: list[tuple[int, int]]) -> list[str]:
    """Сохраняет превью и возвращает имена файлов (в порядке sizes)."""
    Image = _pil()
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        return []
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    names = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for w, h in sizes:
        thumb = img.copy()
        thumb.thumbnail((w, h), Image.LANCZOS)
        name = f"{key}-{w}.jpg"
        thumb.convert("RGB").save(out_dir / name, "JPEG", quality=82, optimize=True)
        names.append(name)
    return names


def placeholder(out_dir: Path, key: str, sizes: list[tuple[int, int]], label: str = "") -> list[str]:
    Image = _pil()
    ImageDraw = __import__("PIL.ImageDraw", fromlist=["ImageDraw"])
    digest = hashlib.sha1(key.encode("utf-8")).digest()
    color = PLACEHOLDER_COLORS[digest[0] % len(PLACEHOLDER_COLORS)]
    names = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for w, h in sizes:
        img = Image.new("RGB", (w, h), color)
        draw = ImageDraw.Draw(img)
        draw.rectangle([w * 0.06, h * 0.06, w * 0.94, h * 0.94], outline=(235, 235, 235), width=2)
        if label:
            short = label[:40]
            draw.text((w * 0.1, h * 0.1), short, fill=(240, 240, 240))
        name = f"{key}-{w}.jpg"
        img.save(out_dir / name, "JPEG", quality=80, optimize=True)
        names.append(name)
    return names


def build(data: bytes | None, out_dir: Path, key: str, sizes: list[tuple[int, int]], label: str = "") -> str | None:
    """Возвращает имя файла-обложки (самый крупный размер) или None."""
    got = previews(data, out_dir, key, sizes) if data else []
    if not got:
        got = placeholder(out_dir, key, sizes, label)
    return got[-1] if got else None


def cover_name_for(key: str, sizes: list[tuple[int, int]], big: bool = True) -> str:
    return f"{key}-{sizes[-1 if big else 0][0]}.jpg"
