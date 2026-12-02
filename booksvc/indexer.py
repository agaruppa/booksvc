"""Индексатор: обход библиотек, инкрементность, возобновление, запись карточек."""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from . import covers, db, extract, metadata

BATCH = 25


@dataclass
class Progress:
    total_dirs: int = 0
    done_dirs: int = 0
    new: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    started: float = 0.0

    def line(self) -> str:
        pct = (self.done_dirs / self.total_dirs * 100) if self.total_dirs else 0
        el = time.time() - self.started
        return (
            f"{self.done_dirs}/{self.total_dirs} ({pct:.1f}%) "
            f"новых={self.new} обновл={self.updated} без изменений={self.skipped} "
            f"ошибок={self.failed} {el:.0f}s"
        )


def norm_title(s: str | None) -> str:
    if not s:
        return ""
    s = s.lower().replace("ё", "е")
    s = re.sub(r"[^\w\s]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def chunks_for(text: str, size: int, overlap: int):
    text = text or ""
    if not text:
        return []
    step = max(1, size - overlap)
    out = []
    for start in range(0, len(text), step):
        piece = text[start : start + size].strip()
        if len(piece) < 32 and out:
            break
        if piece:
            out.append(piece)
        if start + size >= len(text):
            break
    return out


def _book_dirs(root: Path, formats: set[str]) -> list[Path]:
    """Каталоги, в которых есть хотя бы один файл нужного формата."""
    dirs: list[Path] = []
    stack = [root]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                entries = list(it)
        except (PermissionError, FileNotFoundError):
            continue
        has_book = any(
            e.is_file(follow_symlinks=False) and e.name.lower().rsplit(".", 1)[-1] in formats
            for e in entries
        )
        if has_book:
            dirs.append(cur)
        for e in entries:
            if e.is_dir(follow_symlinks=False) and not e.name.startswith("."):
                stack.append(Path(e.path))
    return dirs


def _sha(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
    except OSError:
        return None
    return h.hexdigest()


def _file_sig(path: Path) -> tuple[float, int]:
    st = path.stat()
    return (st.st_mtime, st.st_size)


def _existing(conn: sqlite3.Connection, src: str, dir_path: str):
    return conn.execute(
        "SELECT id, mtime, size FROM books WHERE src=? AND dir=?", (src, dir_path)
    ).fetchone()


def index_root(
    conn: sqlite3.Connection,
    root: Path,
    src: str,
    cfg,
    resume: bool = True,
    log=print,
    limit: int | None = None,
) -> Progress:
    formats = set(cfg.index.formats)
    prog = Progress(started=time.time())
    if not root or not root.exists():
        log(f"[{src}] корень недоступен: {root}")
        return prog

    cal_meta: dict[str, dict] = {}
    mdb = root / "metadata.db"
    if src == "calibre" and mdb.exists():
        cal_meta = metadata.load(mdb)
        log(f"[{src}] metadata.db: {len(cal_meta)} записей")

    dirs = _book_dirs(root, formats)
    if limit:
        dirs = dirs[:limit]
    prog.total_dirs = len(dirs)

    start_from = ""
    if resume:
        start_from = db.get_meta(conn, f"resume:{src}", "") or ""
    if start_from:
        dirs = [d for d in dirs if str(d) > start_from]
        prog.done_dirs = prog.total_dirs - len(dirs)
        log(f"[{src}] продолжаю после {start_from}")

    sizes = cfg.index.cover_sizes
    for n, d in enumerate(dirs, 1):
        try:
            _index_dir(conn, d, root, src, cfg, cal_meta, sizes, prog)
        except Exception as exc:  # один сбойный каталог не валит проход
            prog.failed += 1
            log(f"[{src}] ошибка {d}: {exc}")
        prog.done_dirs += 1
        if n % BATCH == 0:
            conn.commit()
            db.set_meta(conn, f"resume:{src}", str(d))
            log(f"[{src}] {prog.line()}")
        if limit and prog.done_dirs >= limit:
            break
    conn.commit()
    if not start_from or prog.done_dirs >= prog.total_dirs:
        db.set_meta(conn, f"resume:{src}", "")
    db.set_meta(conn, "last_index_at", time.strftime("%Y-%m-%d %H:%M:%S"))
    return prog


def _index_dir(
    conn: sqlite3.Connection,
    d: Path,
    root: Path,
    src: str,
    cfg,
    cal_meta: dict[str, dict],
    sizes,
    prog: Progress,
) -> None:
    formats = set(cfg.index.formats)
    files = sorted(
        p for p in d.iterdir()
        if p.is_file() and p.name.lower().rsplit(".", 1)[-1] in formats and not p.name.startswith(".")
    )
    if not files:
        return
    newest_mtime = max(p.stat().st_mtime for p in files)
    total_size = sum(p.stat().st_size for p in files)
    row = _existing(conn, src, str(d))
    if row and abs(row["mtime"] - newest_mtime) < 1e-6 and row["size"] == total_size:
        prog.skipped += 1
        return

    rel = None
    try:
        rel = str(d.relative_to(root))
    except ValueError:
        rel = None

    # метаданные: файл → metadata.db → имя файла
    best: extract.Extracted | None = None
    order = sorted(files, key=lambda p: (p.suffix.lower() not in (".fb2", ".epub"), -p.stat().st_size))
    for f in order:
        got = extract.extract(f)
        if best is None or _score(got.meta) > _score(best.meta):
            best = got
        if _score(best.meta) >= 6 and best.text:
            break
    if best is None:
        return
    meta = best.meta
    source = best.source if _score(meta) else "none"

    cm = cal_meta.get(rel) if rel else None
    if cm and (not meta.title or not meta.authors):
        meta.title = meta.title or cm.get("title")
        if not meta.authors:
            meta.authors = [a for a in (cm.get("authors") or []) if a]
        meta.series = meta.series or cm.get("series")
        if not meta.series_num and cm.get("series_index"):
            idx = float(cm["series_index"])
            meta.series_num = str(int(idx)) if idx == int(idx) else str(idx)
        meta.year = meta.year or (cm.get("year") or None)
        meta.isbn = meta.isbn or (cm.get("isbn") or None)
        meta.annotation = meta.annotation or (cm.get("annotation") or None)
        if not meta.genres:
            meta.genres = [t for t in (cm.get("tags") or []) if t]
        source = source if source != "none" else "metadata.db"

    if not meta.title or not meta.authors:
        fn = extract.from_filename(files[0])
        meta.title = meta.title or fn.title
        if not meta.authors:
            meta.authors = fn.authors
        meta.series = meta.series or fn.series
        meta.series_num = meta.series_num or fn.series_num
        meta.year = meta.year or fn.year
        if source == "none":
            source = "filename"

    if not meta.title:
        meta.title = files[0].stem
        source = source if source != "none" else "none"

    # обложка: файл библиотеки cover.jpg → из книги → заглушка
    cover_bytes = None
    for cand in ("cover.jpg", "cover.jpeg", "cover.png"):
        cp = d / cand
        if cp.exists():
            cover_bytes = cp.read_bytes()
            break
    if not cover_bytes and meta.cover:
        cover_bytes = meta.cover

    conn.execute(
        """
        INSERT INTO books(src, dir, rel, title, authors, series, series_num, lang, year, genres,
                          annotation, isbn, formats, meta_source, mtime, size, indexed_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(dir, src) DO UPDATE SET
            rel=excluded.rel, title=excluded.title, authors=excluded.authors,
            series=excluded.series, series_num=excluded.series_num, lang=excluded.lang,
            year=excluded.year, genres=excluded.genres, annotation=excluded.annotation,
            isbn=excluded.isbn, formats=excluded.formats, meta_source=excluded.meta_source,
            mtime=excluded.mtime, size=excluded.size, indexed_at=excluded.indexed_at
        """,
        (
            src, str(d), rel, meta.title, ", ".join(meta.authors), meta.series, meta.series_num,
            meta.lang, meta.year, ", ".join(meta.genres), meta.annotation, meta.isbn,
            ", ".join(sorted({p.suffix.lower().lstrip(".") for p in files})),
            source, newest_mtime, total_size, time.strftime("%Y-%m-%d %H:%M:%S"),
        ),
    )
    book_id = conn.execute(
        "SELECT id FROM books WHERE src=? AND dir=?", (src, str(d))
    ).fetchone()["id"]

    # файлы
    conn.execute("DELETE FROM files WHERE book_id=?", (book_id,))
    for f in files:
        sig = _file_sig(f)
        conn.execute(
            "INSERT OR REPLACE INTO files(book_id, path, fmt, size, mtime, hash)"
            " VALUES(?,?,?,?,?,?)",
            (book_id, str(f), f.suffix.lower().lstrip("."), sig[1], sig[0], _sha(f)),
        )

    # текстовые чанки
    conn.execute("DELETE FROM chunks_fts WHERE book_id=?", (book_id,))
    conn.execute("DELETE FROM chunks WHERE book_id=?", (book_id,))
    pieces = chunks_for(best.text, cfg.index.chunk_size, cfg.index.chunk_overlap)
    for seq, piece in enumerate(pieces):
        cur = conn.execute(
            "INSERT INTO chunks(book_id, seq, text) VALUES(?,?,?)", (book_id, seq, piece)
        )
        conn.execute(
            "INSERT INTO chunks_fts(text, book_id, seq) VALUES(?,?,?)",
            (piece, book_id, seq),
        )

    # карточный FTS
    conn.execute("DELETE FROM books_fts WHERE book_id=?", (book_id,))
    conn.execute(
        "INSERT INTO books_fts(title, authors, series, annotation, book_id) VALUES(?,?,?,?,?)",
        (meta.title or "", ", ".join(meta.authors), meta.series or "", meta.annotation or "", book_id),
    )

    # обложка
    cover_file = covers.build(cover_bytes, cfg.paths.covers, str(book_id), sizes, meta.title or "")
    conn.execute("UPDATE books SET cover=? WHERE id=?", (cover_file, book_id))

    if row:
        prog.updated += 1
    else:
        prog.new += 1


def _score(m: extract.Meta) -> int:
    s = 0
    if m.title:
        s += 3
    if m.authors:
        s += 3
    if m.annotation:
        s += 1
    if m.series:
        s += 1
    if m.isbn:
        s += 1
    if m.cover:
        s += 1
    return s


def sha256(path: Path, bufsize: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(bufsize)
            if not block:
                break
            h.update(block)
    return h.hexdigest()
