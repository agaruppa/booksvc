"""OPDS 1.2 (Atom XML) для booksvc.

Требования ТЗ §4.6: разделы новые / авторы / серии / поиск / жанры, карточка книги с
прямыми ссылками на форматы. Поиск и карточка работают без library_id и не отдают 404
на существующую книгу — это главная претензия к штатному серверу Calibre.
"""
from __future__ import annotations

import html
from urllib.parse import quote

from flask import Blueprint, Response, request, url_for

from . import db
from .i18n import tr

OPDS_NS = (
    'xmlns="http://www.w3.org/2005/Atom" '
    'xmlns:opds="http://opds-spec.org/2010/catalog" '
    'xmlns:dc="http://purl.org/dc/terms/" '
    'xmlns:os="http://a9.com/-/spec/opensearch/1.1/"'
)
NAV_TYPE = "application/atom+xml;profile=opds-catalog;kind=navigation"
ACQ_TYPE = "application/atom+xml;profile=opds-catalog;kind=acquisition"
FMT_MIME = {
    "fb2": "application/fb2+xml",
    "epub": "application/epub+zip",
    "pdf": "application/pdf",
    "mobi": "application/x-mobipocket-ebook",
    "azw3": "application/vnd.amazon.ebook",
    "djvu": "image/vnd.djvu",
    "cbz": "application/x-cbz",
    "cbr": "application/x-cbr",
    "txt": "text/plain",
}


def _e(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _updated() -> str:
    return db.now_iso()


def _entry_book(book: dict, files: list[dict], base: str) -> str:
    title = book.get("title") or "(без названия)"
    authors = (book.get("authors") or "").split(",")
    authors = [a.strip() for a in authors if a.strip()]
    summary = (book.get("annotation") or "").strip()
    cats = [c for c in [
        ("series", book.get("series")),
        ("genre", book.get("genres")),
        ("language", book.get("lang")),
    ] if c[1]]

    parts = [f'<entry><title>{_e(title)}</title>',
             f'<id>urn:booksvc:book:{book["id"]}</id>',
             f'<updated>{_updated()}</updated>']
    for a in authors or ["(автор неизвестен)"]:
        parts.append(f"<author><name>{_e(a)}</name></author>")
    for cat, val in cats:
        parts.append(f'<category term="{_e(cat)}" label="{_e(val)}"/>')
    if summary:
        parts.append(f'<content type="text">{_e(summary[:2000])}</content>')
    parts.append(
        f'<link rel="http://opds-spec.org/acquisition" '
        f'type="application/atom+xml;type=entry;profile=opds-catalog" '
        f'href="{base}/opds/book/{book["id"]}"/>'
    )
    if book.get("cover"):
        parts.append(f'<link rel="http://opds-spec.org/image" href="{base}/cover/{_e(book["cover"])}"/>')
        parts.append(
            f'<link rel="http://opds-spec.org/image/thumbnail" '
            f'href="{base}/cover/{_e(book.get("cover_small") or book["cover"])}"/>'
        )
    for f in files:
        mime = FMT_MIME.get(f["fmt"], "application/octet-stream")
        parts.append(
            f'<link rel="http://opds-spec.org/acquisition" type="{mime}" '
            f'href="{base}/download/{f["id"]}" '
            f'title="{_e(f["fmt"].upper())} {round((f.get("size") or 0) / 1024)} KB"/>'
        )
    parts.append("</entry>")
    return "".join(parts)


def _nav_entry(base: str, path: str, title: str, summary: str = "", count: int | None = None) -> str:
    label = f"{title} ({count})" if count is not None else title
    return (
        f'<entry><title>{_e(label)}</title>'
        f'<id>urn:booksvc:{_e(path)}</id>'
        f'<updated>{_updated()}</updated>'
        f'<content type="text">{_e(summary or title)}</content>'
        f'<link rel="subsection" type="{NAV_TYPE}" href="{base}{path}"/>'
        f"</entry>"
    )


def _feed(base: str, fid: str, title: str, entries: list[str], kind: str,
          self_path: str, next_path: str | None = None, search_total: int | None = None) -> str:
    parts = [
        '<?xml version="1.0" encoding="utf-8"?>',
        f"<feed {OPDS_NS}>",
        f"<id>{fid}</id>",
        f"<title>{_e(title)}</title>",
        f"<updated>{_updated()}</updated>",
        f'<link rel="self" href="{base}{self_path}" type="{kind}"/>',
        f'<link rel="start" href="{base}/opds" type="{NAV_TYPE}"/>',
    ]
    if next_path:
        parts.append(f'<link rel="next" href="{base}{next_path}" type="{kind}"/>')
    if search_total is not None:
        parts.append(f'<opensearch:totalResults xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">{search_total}</opensearch:totalResults>')
    parts.extend(entries)
    parts.append("</feed>")
    return "".join(parts)


def create_blueprint(cfg, conn, check_auth) -> Blueprint:
    bp = Blueprint("opds", __name__)

    @bp.before_request
    def _auth():
        return check_auth()

    def base_url() -> str:
        # OPDS-клиент должен получать абсолютные ссылки; берём Host из запроса.
        # OPDS-клиент должен получать абсолютные ссылки; proto учитывает X-Forwarded-Proto (ProxyFix)
        proto = request.scheme
        return f"{proto}://{request.host}".rstrip("/")

    @bp.get("/opds")
    def root():
        b = base_url()
        total = conn.execute("SELECT COUNT(*) c FROM books").fetchone()["c"]
        ent = [
            _nav_entry(b, "/opds/new", tr("Новые поступления"), tr("Последние добавленные книги"),
                       min(total, 30)),
            _nav_entry(b, "/opds/authors", tr("Авторы"), tr("Все авторы"), None),
            _nav_entry(b, "/opds/series", tr("Серии"), tr("Все серии"), None),
            _nav_entry(b, "/opds/genres", tr("Жанры"), tr("Жанры и теги"), None),
            _nav_entry(b, "/opds/nodata", tr("Без метаданных"), tr("Книги без названия/автора"), None),
        ]
        body = _feed(b, "urn:booksvc:root", tr("booksvc ({total} книг)", total=total), ent, NAV_TYPE, "/opds")
        return Response(body, mimetype=NAV_TYPE)

    @bp.get("/opds/new")
    def new():
        b = base_url()
        rows = conn.execute(
            "SELECT id,title,authors,series,genres,lang,annotation,cover,cover_small "
            "FROM books ORDER BY id DESC LIMIT 30"
        ).fetchall()
        ent = [_entry_book(dict(r), db.files_of(conn, r["id"]), b) for r in rows]
        body = _feed(b, "urn:booksvc:new", tr("Новые поступления"), ent, ACQ_TYPE, "/opds/new")
        return Response(body, mimetype=ACQ_TYPE)

    def _group_feed(field: str, title: str, path: str):
        b = base_url()
        rows = conn.execute(
            f"SELECT {field} v, COUNT(*) c FROM books WHERE {field} IS NOT NULL AND {field} != '' "
            f"GROUP BY {field} ORDER BY {field} COLLATE NOCASE"
        ).fetchall()
        ent = [
            _nav_entry(b, f"{path}/{quote(str(r['v']))}", str(r["v"]), tr("книг: {c}", c=r["c"]), r["c"])
            for r in rows
        ]
        body = _feed(b, f"urn:booksvc:{path}", title, ent, NAV_TYPE, path)
        return Response(body, mimetype=NAV_TYPE)

    @bp.get("/opds/authors")
    def authors():
        return _group_feed("authors", tr("Авторы"), "/opds/authors")

    @bp.get("/opds/series")
    def series():
        return _group_feed("series", tr("Серии"), "/opds/series")

    @bp.get("/opds/genres")
    def genres():
        return _group_feed("genres", tr("Жанры"), "/opds/genres")

    def _list_by(field: str, value: str, title: str, path: str, mime: str):
        b = base_url()
        rows = conn.execute(
            f"SELECT id,title,authors,series,genres,lang,annotation,cover,cover_small FROM books "
            f"WHERE {field} = ? ORDER BY id DESC LIMIT 100", (value,)
        ).fetchall()
        ent = [_entry_book(dict(r), db.files_of(conn, r["id"]), b) for r in rows]
        body = _feed(b, f"urn:booksvc:{path}", f"{title}: {value}", ent, ACQ_TYPE, path)
        return Response(body, mimetype=mime)

    @bp.get("/opds/authors/<path:value>")
    def by_author(value):
        return _list_by("authors", value, "Автор", f"/opds/authors/{quote(value)}", ACQ_TYPE)

    @bp.get("/opds/series/<path:value>")
    def by_series(value):
        return _list_by("series", value, "Серия", f"/opds/series/{quote(value)}", ACQ_TYPE)

    @bp.get("/opds/genres/<path:value>")
    def by_genre(value):
        return _list_by("genres", value, "Жанр", f"/opds/genres/{quote(value)}", ACQ_TYPE)

    @bp.get("/opds/nodata")
    def nodata():
        b = base_url()
        rows = conn.execute(
            "SELECT id,title,authors,series,genres,lang,annotation,cover,cover_small FROM books "
            "WHERE title IS NULL OR title = '' OR authors IS NULL OR authors = '' LIMIT 100"
        ).fetchall()
        ent = [_entry_book(dict(r), db.files_of(conn, r["id"]), b) for r in rows]
        body = _feed(b, "urn:booksvc:nodata", tr("Без метаданных"), ent, ACQ_TYPE, "/opds/nodata")
        return Response(body, mimetype=ACQ_TYPE)

    @bp.get("/opds/search")
    def search():
        from . import search as search_mod
        q = (request.args.get("q") or "").strip()
        offset = max(0, int(request.args.get("offset") or 0))
        b = base_url()
        if not q:
            body = _feed(b, "urn:booksvc:search", "Поиск", [], ACQ_TYPE, "/opds/search")
            return Response(body, mimetype=ACQ_TYPE)
        res = search_mod.search(conn, q, limit=30, offset=offset)
        ent = [_entry_book(it, db.files_of(conn, it["id"]), b) for it in res["items"]]
        nxt = f"/opds/search?q={quote(q)}&offset={offset + 30}" if res["total"] > offset + 30 else None
        body = _feed(b, f"urn:booksvc:search:{quote(q)}", f"Поиск: {q}", ent, ACQ_TYPE,
                     f"/opds/search?q={quote(q)}", nxt, res["total"])
        return Response(body, mimetype=ACQ_TYPE)

    @bp.get("/opds/book/<int:book_id>")
    def book_card(book_id: int):
        b = base_url()
        row = conn.execute(
            "SELECT id,title,authors,series,genres,lang,annotation,cover,cover_small FROM books WHERE id=?",
            (book_id,)
        ).fetchone()
        if not row:
            return Response("not found", status=404, mimetype="text/plain")
        files = db.files_of(conn, book_id)
        entry = _entry_book(dict(row), files, b)
        feed = (
            '<?xml version="1.0" encoding="utf-8"?>'
            f"<feed {OPDS_NS}><id>urn:booksvc:book:{book_id}</id>"
            f"<title>{_e(row['title'] or 'Книга')}</title><updated>{_updated()}</updated>"
            f'<link rel="self" href="{b}/opds/book/{book_id}" type="{ACQ_TYPE}"/>'
            f'<link rel="start" href="{b}/opds" type="{NAV_TYPE}"/>{entry}</feed>'
        )
        return Response(feed, mimetype=ACQ_TYPE)

    return bp
