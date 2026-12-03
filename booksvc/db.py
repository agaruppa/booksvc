"""Схема и доступ к SQLite (index.db + journal.db).

Только этот модуль знает SQL. Всё остальное ходит через функции.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS books (
    id        INTEGER PRIMARY KEY,
    src       TEXT NOT NULL,            -- library | extra
    dir       TEXT NOT NULL,            -- каталог книги (абсолютный)
    rel       TEXT,                     -- путь внутри корня (для сверки с metadata.db)
    title     TEXT,
    authors   TEXT,
    series    TEXT,
    series_num TEXT,
    lang      TEXT,
    year      TEXT,
    genres    TEXT,
    annotation TEXT,
    isbn      TEXT,
    cover     TEXT,                     -- имя файла в covers/ (400x600)
    cover_small TEXT,                   -- имя файла 200x300
    formats   TEXT,                     -- через запятую
    meta_source TEXT,                   -- fb2 | epub-opf | metadata.db | filename | none
    mtime     REAL,
    size      INTEGER,
    hash      TEXT,
    indexed_at TEXT,
    UNIQUE(dir, src)
);
CREATE INDEX IF NOT EXISTS books_title ON books(title);
CREATE INDEX IF NOT EXISTS books_authors ON books(authors);

CREATE TABLE IF NOT EXISTS files (
    id      INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    path    TEXT NOT NULL UNIQUE,
    fmt     TEXT NOT NULL,
    size    INTEGER,
    mtime   REAL,
    hash    TEXT
);
CREATE INDEX IF NOT EXISTS files_book ON files(book_id);

CREATE TABLE IF NOT EXISTS chunks (
    id      INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    seq     INTEGER NOT NULL,
    text    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_book ON chunks(book_id);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text, book_id UNINDEXED, seq UNINDEXED, tokenize='trigram'
);

CREATE VIRTUAL TABLE IF NOT EXISTS books_fts USING fts5(
    title, authors, series, annotation, book_id UNINDEXED, tokenize='trigram'
);

CREATE TABLE IF NOT EXISTS vec_chunks (
    chunk_id INTEGER PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE,
    book_id  INTEGER NOT NULL,
    v        BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS vec_book ON vec_chunks(book_id);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

JOURNAL_SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS intake (
    id        INTEGER PRIMARY KEY,
    ts        TEXT NOT NULL,
    status    TEXT NOT NULL,   -- moved | duplicate | not-a-book | hash-mismatch | error
    source    TEXT,
    dest      TEXT,
    sha256    TEXT,
    size      INTEGER,
    detail    TEXT
);
"""


def connect(path: Path | str, readonly: bool = False) -> sqlite3.Connection:
    p = str(path)
    if readonly:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10,
                               check_same_thread=False)
    else:
        conn = sqlite3.connect(p, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init(path: Path | str) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()
    return conn


MIGRATIONS = {
    "books": {"cover_small": "TEXT"},
}


def _migrate(conn: sqlite3.Connection) -> None:
    """Догоняющие ALTER'ы: индекс пользователя не должен пересоздаваться."""
    for table, cols in MIGRATIONS.items():
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for col, decl in cols.items():
            if col not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    # старое имя источника: src='calibre' → 'library'
    try:
        conn.execute("UPDATE books SET src='library' WHERE src='calibre'")
    except sqlite3.Error:
        pass


def stats(conn: sqlite3.Connection) -> dict:
    def one(sql: str, *a):
        row = conn.execute(sql, a).fetchone()
        return row[0] if row else None

    db_path = conn.execute("PRAGMA database_list").fetchone()[2]
    return {
        "books": one("SELECT count(*) FROM books") or 0,
        "files": one("SELECT count(*) FROM files") or 0,
        "chunks": one("SELECT count(*) FROM chunks") or 0,
        "with_cover": one("SELECT count(*) FROM books WHERE cover IS NOT NULL") or 0,
        "without_meta": one(
            "SELECT count(*) FROM books WHERE meta_source IS NULL OR meta_source IN ('','none','filename')"
        ) or 0,
        "by_src": {r[0]: r[1] for r in conn.execute("SELECT src, count(*) FROM books GROUP BY src")},
        "last_indexed": one("SELECT max(indexed_at) FROM books"),
        "db_bytes": os.path.getsize(db_path) if db_path and os.path.exists(db_path) else 0,
    }


JOURNAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS mail (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT, book_id INTEGER, fmt TEXT, to_addr TEXT, subject TEXT,
    size INTEGER, ok INTEGER, error TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS intake_journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    status TEXT NOT NULL,       -- moved | duplicate | not-a-book | hash-mismatch | restored | error
    source TEXT,
    dest TEXT,
    sha256 TEXT,
    size INTEGER,
    note TEXT
);
"""


def init_journal(path: Path | str) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(JOURNAL_SCHEMA)
    conn.commit()
    return conn


def now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")



def files_of(conn: sqlite3.Connection, book_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id, path, fmt, size, mtime, hash FROM files WHERE book_id=? ORDER BY "
        "CASE fmt WHEN 'fb2' THEN 0 WHEN 'epub' THEN 1 ELSE 2 END, fmt", (book_id,)
    ).fetchall()
    return [dict(r) for r in rows]




def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def delete_book(conn: sqlite3.Connection, book_id: int) -> None:
    """Удаление карточки со всеми связями (FTS чистим вручную: без внешних триггеров)."""
    conn.execute("DELETE FROM chunks_fts WHERE book_id=?", (book_id,))
    conn.execute("DELETE FROM books_fts WHERE book_id=?", (book_id,))
    conn.execute("DELETE FROM vec_chunks WHERE book_id=?", (book_id,))
    conn.execute("DELETE FROM chunks WHERE book_id=?", (book_id,))
    conn.execute("DELETE FROM files WHERE book_id=?", (book_id,))
    conn.execute("DELETE FROM books WHERE id=?", (book_id,))
