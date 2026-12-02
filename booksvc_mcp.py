"""MCP-сервер управления booksvc.

Тонкий клиент к HTTP API сервиса (booksvc web/api.py). Работает где угодно,
где виден сервис; сама книга-библиотека и индекс живут на машине сервиса.

Переменные окружения:
  BOOKSVC_URL   — база, по умолчанию http://127.0.0.1:8095
  BOOKSVC_USER  — Basic Auth логин (если сервис требует)
  BOOKSVC_PASS  — Basic Auth пароль
  BOOKSVC_DL    — куда сохранять скачанное, по умолчанию /var/minis/shared/books

Запуск: python3 booksvc_mcp.py  (stdio)
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from mcp.server.mcpserver import MCPServer

URL = os.environ.get("BOOKSVC_URL", "http://127.0.0.1:8095").rstrip("/")
USER = os.environ.get("BOOKSVC_USER", "")
PASSWORD = os.environ.get("BOOKSVC_PASS") or os.environ.get("BOOKSVC_PASSWORD") or ""
DL_DIR = Path(os.environ.get("BOOKSVC_DL", "/var/minis/shared/books"))

server = MCPServer(
    name="booksvc",
    title="Book service",
    description="Каталог книг: поиск, карточки, журнал приёма, индексация, статистика.",
    version="0.1.0",
)


def _headers() -> dict[str, str]:
    h = {"Accept": "application/json"}
    if USER:
        token = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        h["Authorization"] = "Basic " + token
    return h


def _request(path: str, method: str = "GET", payload: dict | None = None,
             timeout: int = 120) -> tuple[bytes, str]:
    url = URL + path
    data = None
    headers = _headers()
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        body = e.read()[:400].decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {e.code} на {path}: {body}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"сервис недоступен по {URL} ({e.reason}). Проверьте, что он запущен "
            "и что BOOKSVC_URL указывает на него."
        ) from e


def _json(path: str, method: str = "GET", payload: dict | None = None,
          timeout: int = 120) -> dict:
    try:
        raw, _ = _request(path, method, payload, timeout)
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        try:
            with open(os.environ.get("BOOKSVC_MCP_LOG", "/var/minis/workspace/booksvc_mcp.log"), "a") as fh:
                fh.write(f"{method} {URL}{path} -> {type(exc).__name__}: {exc}\n")
        except OSError:
            pass
        raise


@server.tool(description="Полнотекстовый поиск по каталогу (название, автор, серия, аннотация, текст книг).")
def books_search(query: str, limit: int = 20, offset: int = 0) -> dict:
    q = urllib.parse.urlencode({"q": query, "limit": limit, "offset": offset})
    return _json("/api/search?" + q)


@server.tool(description="Карточка книги по id: метаданные, форматы, ссылки на скачивание.")
def book_get(book_id: int) -> dict:
    return _json(f"/api/book/{book_id}")


@server.tool(description="Последние добавленные книги.")
def books_recent(limit: int = 20) -> dict:
    return _json(f"/api/recent?limit={limit}")


@server.tool(description="Книги без метаданных (пустые название/автор/аннотация).")
def books_without_meta(limit: int = 50) -> dict:
    return _json(f"/api/nodata?limit={limit}")


@server.tool(description="Статистика каталога: число книг, файлов, чанков, обложек.")
def books_stats() -> dict:
    return _json("/api/stats")


@server.tool(description="Самопроверка сервиса: права, место, модель, порт, состояние индекса.")
def books_doctor() -> dict:
    return _json("/api/doctor")


@server.tool(description="Журнал приёма книг: переносы, дубликаты, отказы, расхождения хешей.")
def books_journal(limit: int = 50) -> dict:
    return _json(f"/api/journal?limit={limit}")


@server.tool(description="Запустить (или продолжить) индексацию библиотеки в фоне. Возвращает id задачи.")
def books_reindex(limit: int = 0, scope: str = "all", with_meta: bool = True) -> dict:
    return _json("/api/index", "POST",
                 {"limit": limit, "scope": scope, "with_meta": with_meta}, timeout=30)


@server.tool(description="Статус фоновой задачи индексации по её id.")
def books_job(job_id: str) -> dict:
    return _json(f"/api/jobs/{job_id}")


@server.tool(description="Разовый проход по папке приёма: проверка, дедуп, двухшаговый перенос.")
def books_intake_scan(dry_run: bool = False) -> dict:
    return _json("/api/intake/scan", "POST", {"dry_run": dry_run}, timeout=600)


@server.tool(description="Скачать файл книги в локальную папку и вернуть путь для чтения.")
def books_download(book_id: int, fmt: str = "") -> dict:
    card = _json(f"/api/book/{book_id}")
    files = card.get("files") or []
    if not files:
        raise RuntimeError(f"у книги {book_id} нет файлов")
    chosen = files[0]
    if fmt:
        match = [f for f in files if f.get("fmt") == fmt.lower()]
        if not match:
            raise RuntimeError(
                f"формата {fmt} нет; доступны: " + ", ".join(f.get("fmt", "") for f in files)
            )
        chosen = match[0]
    raw, _ = _request(f"/download/{chosen['id']}", timeout=600)
    DL_DIR.mkdir(parents=True, exist_ok=True)
    safe = "".join(c for c in (card.get("title") or "book") if c not in '/\\:*?"<>|')[:80] or "book"
    name = f"{book_id}-{safe}.{chosen['fmt']}"
    path = DL_DIR / name
    path.write_bytes(raw)
    return {"path": str(path), "bytes": len(raw), "fmt": chosen["fmt"],
            "title": card.get("title"), "authors": card.get("authors")}


if __name__ == "__main__":
    server.run()
