"""Поиск: FTS5 (trigram) по карточкам и телу, заготовка гибрида с векторами.

Решение по морфологии: trigram-токенайзер вместо pymorphy3.
Замер на тестовом корпусе (см. tests/fts_bench.py): trigram находит словоформы
по подстроке («кровл» → кровля/кровли/кровлю), индекс ~2.1x к тексту, построение
без внешних зависимостей и без словаря. Лемматизация даёт лучший bm25, но требует
pymorphy3 + словари (~30 МБ) и переиндексации при смене версии.
"""
from __future__ import annotations

import re
import sqlite3
import time

MIN_TRIGRAM = 3


def normalize(q: str) -> str:
    return re.sub(r"\s+", " ", (q or "").lower().replace("ё", "е")).strip()


def _terms(q: str) -> tuple[list[str], list[str]]:
    words = [w for w in re.split(r"[^\w]+", normalize(q)) if w]
    long_terms = [w for w in words if len(w) >= MIN_TRIGRAM]
    short_terms = [w for w in words if len(w) < MIN_TRIGRAM]
    return long_terms, short_terms


def _match_expr(terms: list[str], fuzzy: bool = True) -> str:
    """Термы длиннее 5 символов получают ещё и усечённый префикс.

    Так «мембрана» находит «мембраны/мембраной», а не только точную подстроку:
    trigram-индекс умеет префиксный поиск по усечённой основе.
    """
    parts = []
    for t in terms:
        t = t.replace('"', '""')
        if fuzzy and len(t) >= 6:
            parts.append('("%s" OR "%s"*)' % (t, t[:-2]))
        elif fuzzy and len(t) == 5:
            parts.append('("%s" OR "%s"*)' % (t, t[:-1]))
        else:
            parts.append('"%s"' % t)
    return " AND ".join(parts)


def _short_filter(short_terms: list[str]) -> tuple[str, list]:
    if not short_terms:
        return "", []
    parts, args = [], []
    for t in short_terms:
        parts.append("(lower(title) LIKE ? OR lower(authors) LIKE ?)")
        args += [f"%{t}%", f"%{t}%"]
    return " AND " + " AND ".join(parts), args


def search(conn: sqlite3.Connection, query: str, limit: int = 50, offset: int = 0,
           author: str = "", series: str = "", fmt: str = "", lang: str = "",
           fuzzy: bool = True) -> dict:
    t0 = time.perf_counter()
    terms, short = _terms(query)
    where, args = [], []
    if author:
        where.append("lower(b.authors) LIKE ?")
        args.append(f"%{normalize(author)}%")
    if series:
        where.append("lower(b.series) LIKE ?")
        args.append(f"%{normalize(series)}%")
    if fmt:
        where.append("(',' || replace(lower(b.formats), ' ', '') || ',') LIKE ?")
        args.append(f"%,{fmt.lower()},%")
    if lang:
        where.append("b.lang = ?")
        args.append(lang)
    post = (" AND " + " AND ".join(where)) if where else ""

    ids: list[int] = []
    order = "bm25"
    if terms:
        expr = _match_expr(terms, fuzzy)
        sfx, sargs = _short_filter(short)
        rows = conn.execute(
            f"""SELECT b.id FROM books_fts JOIN books b ON b.id=books_fts.book_id
                WHERE books_fts MATCH ?{sfx}{post}
                ORDER BY bm25(books_fts)""",
            [expr, *sargs, *args],
        ).fetchall()
        if len(rows) < 3 and len(terms) > 1 and fuzzy:
            # строгое И не нашло — пробуем ИЛИ, релевантность всё равно по bm25
            expr = " OR ".join(f'"{t}"' for t in terms)
            rows = conn.execute(
                f"""SELECT b.id FROM books_fts JOIN books b ON b.id=books_fts.book_id
                    WHERE books_fts MATCH ?{sfx}{post}
                    ORDER BY bm25(books_fts)""",
                [expr, *sargs, *args],
            ).fetchall()
            order = "bm25-or"
        ids = [r["id"] for r in rows]
        if len(ids) < 5:
            # bm25 не работает в агрегатном контексте: сначала отбор FTS, потом группировка
            rows = conn.execute(
                f"""SELECT c.book_id AS id, bm25(chunks_fts) AS r
                    FROM chunks_fts JOIN chunks c ON c.id=chunks_fts.rowid
                    JOIN books b ON b.id=c.book_id
                    WHERE chunks_fts MATCH ?{sfx}{post}
                    ORDER BY r LIMIT ?""",
                [expr, *sargs, *args, limit * 40],
            ).fetchall()
            seen = set(ids)
            for r in rows:
                if r["id"] not in seen:
                    seen.add(r["id"])
                    ids.append(r["id"])
            order = "bm25+body"
    else:
        sql = "SELECT b.id FROM books b WHERE 1=1" + post
        sql += " ORDER BY b.indexed_at DESC, b.id DESC"
        ids = [r["id"] for r in conn.execute(sql, args).fetchall()]

    total = len(ids)
    page = ids[offset : offset + limit]
    return {"total": total, "order": order, "items": fetch_many(conn, page), "query": query,
            "ms": round((time.perf_counter() - t0) * 1000, 1)}


def fetch_many(conn: sqlite3.Connection, ids: list[int]) -> list[dict]:
    if not ids:
        return []
    ph = ",".join("?" * len(ids))
    rows = {r["id"]: dict(r) for r in conn.execute(f"SELECT * FROM books WHERE id IN ({ph})", ids)}
    out = []
    for i in ids:
        if i in rows:
            out.append(rows[i])
    return out


def facets(conn: sqlite3.Connection, field: str, limit: int = 30) -> list[tuple[str, int]]:
    if field not in ("authors", "series", "lang", "formats"):
        raise ValueError(field)
    col = "lang" if field == "lang" else field
    rows = conn.execute(
        f"""SELECT {col} AS v, count(*) AS n FROM books
            WHERE {col} IS NOT NULL AND {col} != '' GROUP BY v ORDER BY n DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    return [(r["v"], r["n"]) for r in rows]
