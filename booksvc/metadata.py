"""Чтение необязательного файла metadata.db из папки библиотеки.

Файл создают сторонние программы; нам он нужен только для серий и авторов
при первом индексировании. Только чтение, immutable=1 — не блокируем и не пишем.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path


def _connect(db: Path) -> sqlite3.Connection:
    uri = f"file:{db}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def load(db: Path) -> dict[str, dict]:
    """Возвращает карту {относительный путь каталога книги: метаданные}."""
    out: dict[str, dict] = {}
    if not db.exists():
        return out
    try:
        conn = _connect(db)
    except sqlite3.Error:
        return out
    with conn:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(books)")}
        want = ["id", "title", "path", "series_index", "pubdate", "timestamp", "isbn"]
        select = [c for c in want if c in cols]
        rows = conn.execute(f"SELECT {', '.join(select)} FROM books").fetchall()

        authors: dict[int, list[str]] = {}
        if _table_exists(conn, "authors") and _table_exists(conn, "books_authors_link"):
            for r in conn.execute(
                "SELECT l.book, a.name AS name FROM books_authors_link l "
                "JOIN authors a ON a.id = l.author ORDER BY l.book"
            ):
                authors.setdefault(r["book"], []).append(r["name"])

        series: dict[int, str] = {}
        if _table_exists(conn, "series") and _table_exists(conn, "books_series_link"):
            for r in conn.execute(
                "SELECT l.book, s.name AS name FROM books_series_link l "
                "JOIN series s ON s.id = l.series"
            ):
                series[r["book"]] = r["name"]

        tags: dict[int, list[str]] = {}
        if _table_exists(conn, "tags") and _table_exists(conn, "books_tags_link"):
            for r in conn.execute(
                "SELECT l.book, t.name AS name FROM books_tags_link l "
                "JOIN tags t ON t.id = l.tag"
            ):
                tags.setdefault(r["book"], []).append(r["name"])

        comments: dict[int, str] = {}
        if _table_exists(conn, "comments"):
            for r in conn.execute("SELECT book, text FROM comments"):
                comments[r["book"]] = r["text"] or ""

        for r in rows:
            rel = (r["path"] if "path" in r.keys() else None) or ""
            rel = rel.replace("\\", "/")
            if not rel:
                continue
            out[rel] = {
                "id": r["id"],
                "title": r["title"],
                "authors": authors.get(r["id"], []),
                "series": series.get(r["id"]),
                "series_index": r["series_index"] if "series_index" in r.keys() else None,
                "year": (r["pubdate"] or "")[:4] if "pubdate" in r.keys() else None,
                "isbn": r["isbn"] if "isbn" in r.keys() else None,
                "tags": tags.get(r["id"], []),
                "annotation": comments.get(r["id"]),
            }
    conn.close()
    return out
