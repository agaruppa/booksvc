"""MCP-сервер booksvc — без внешних зависимостей.

Тонкий клиент к HTTP API сервиса: сам каталог и индекс живут на машине
сервиса, MCP-сервер лишь разговаривает с ним по HTTP.

Протокол — JSON-RPC 2.0 поверх stdio (построчный), методы:
initialize, tools/list, tools/call, ping. Никаких pip-пакетов не нужно,
поэтому работает на чистом Python 3.8+ на любой машине (macOS, Linux, Android).

Переменные окружения:
  BOOKSVC_URL   — база, по умолчанию http://127.0.0.1:8095
  BOOKSVC_USER  — Basic Auth логин (если сервис защищён)
  BOOKSVC_PASS  — Basic Auth пароль
  BOOKSVC_DL    — куда сохранять скачанное, по умолчанию ~/.booksvc/downloads

Запуск: python3 -m booksvc.mcp   (stdio)
"""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from pathlib import Path

from .i18n import tr as _tr

URL = os.environ.get("BOOKSVC_URL", "http://127.0.0.1:8095").rstrip("/")
USER = os.environ.get("BOOKSVC_USER", "")
PASSWORD = os.environ.get("BOOKSVC_PASS") or os.environ.get("BOOKSVC_PASSWORD") or ""
DL_DIR = Path(os.environ.get("BOOKSVC_DL") or Path.home() / ".booksvc" / "downloads")

PROTOCOL = "2024-11-05"

_SAVED = (URL, USER, PASSWORD)


def configure(base: str | None = None, user: str | None = None,
              password: str | None = None) -> None:
    """Переопределить адрес и доступ на время (нужно HTTP-точке /mcp)."""
    global URL, USER, PASSWORD
    if base:
        URL = base.rstrip("/")
    if user is not None:
        USER = user
    if password is not None:
        PASSWORD = password


def reset() -> None:
    configure(*_SAVED)


# ---------------------------------------------------------------- HTTP-клиент
def _headers() -> dict:
    h = {"Accept": "application/json"}
    if USER:
        token = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        h["Authorization"] = "Basic " + token
    return h


def _request(path: str, method: str = "GET", payload: dict | None = None,
             timeout: int = 120) -> bytes:
    data = None
    headers = _headers()
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(URL + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        body = e.read()[:400].decode("utf-8", "replace")
        raise RuntimeError(_tr("HTTP {code} на {path}: {body}", code=e.code,
                               path=path, body=body)) from e
    except urllib.error.URLError as e:
        raise RuntimeError(_tr(
            "сервис недоступен по {url} ({reason}). Проверьте, что он запущен "
            "и что BOOKSVC_URL указывает на него.", url=URL, reason=e.reason)) from e


def _json(path: str, method: str = "GET", payload: dict | None = None,
          timeout: int = 120):
    return json.loads(_request(path, method, payload, timeout).decode("utf-8"))


# ---------------------------------------------------------------- инструменты
def books_search(query: str, limit: int = 20, offset: int = 0):
    return _json("/api/search?" + urllib.parse.urlencode(
        {"q": query, "limit": limit, "offset": offset}))


def book_get(book_id: int):
    return _json(f"/api/book/{int(book_id)}")


def books_recent(limit: int = 20):
    return _json(f"/api/recent?limit={int(limit)}")


def books_without_meta(limit: int = 50):
    return _json(f"/api/nodata?limit={int(limit)}")


def books_stats():
    return _json("/api/stats")


def books_doctor():
    return _json("/api/doctor")


def books_journal(limit: int = 50):
    return _json(f"/api/journal?limit={int(limit)}")


def books_reindex(limit: int = 0, scope: str = "all"):
    return _json("/api/index", "POST", {"limit": int(limit), "scope": scope},
                 timeout=30)


def books_job(job_id: str):
    return _json(f"/api/jobs/{urllib.parse.quote(str(job_id))}")


def books_intake_scan():
    return _json("/api/intake/scan", "POST", {"once": True}, timeout=600)


def books_download(book_id: int, fmt: str = ""):
    card = _json(f"/api/book/{int(book_id)}")
    files = card.get("files") or []
    if not files:
        raise RuntimeError(_tr("у книги {id} нет файлов", id=book_id))
    chosen = files[0]
    if fmt:
        match = [f for f in files if str(f.get("fmt", "")).lower() == fmt.lower()]
        if not match:
            raise RuntimeError(_tr("формата {fmt} нет; доступны: {list}", fmt=fmt,
                **{"list": ", ".join(str(f.get("fmt", "")) for f in files)}))
        chosen = match[0]
    raw = _request(f"/download/{chosen['id']}", timeout=600)
    DL_DIR.mkdir(parents=True, exist_ok=True)
    safe = "".join(c for c in (card.get("title") or "book")
                   if c not in '/\\:*?"<>|')[:80] or "book"
    path = DL_DIR / f"{int(book_id)}-{safe}.{chosen['fmt']}"
    path.write_bytes(raw)
    return {"path": str(path), "bytes": len(raw), "fmt": chosen["fmt"],
            "title": card.get("title"), "authors": card.get("authors")}


TOOLS = [
    ("books_search",
     "Полнотекстовый поиск по каталогу: название, автор, серия, аннотация и текст книг.",
     {"query": {"type": "string", "description": "Поисковый запрос"},
      "limit": {"type": "integer", "default": 20},
      "offset": {"type": "integer", "default": 0}},
     ["query"], books_search),
    ("book_get",
     "Карточка книги по id: метаданные, форматы, ссылки на скачивание.",
     {"book_id": {"type": "integer"}}, ["book_id"], book_get),
    ("books_recent", "Последние добавленные книги.",
     {"limit": {"type": "integer", "default": 20}}, [], books_recent),
    ("books_without_meta", "Книги без метаданных (пустые название, автор или аннотация).",
     {"limit": {"type": "integer", "default": 50}}, [], books_without_meta),
    ("books_stats", "Статистика каталога: книги, файлы, куски текста, обложки.", {}, [],
     books_stats),
    ("books_doctor", "Самопроверка сервиса: права, место, порт, состояние индекса.", {}, [],
     books_doctor),
    ("books_journal", "Журнал приёма книг: переносы, дубликаты, отказы.",
     {"limit": {"type": "integer", "default": 50}}, [], books_journal),
    ("books_reindex", "Запустить (или продолжить) индексацию библиотеки в фоне.",
     {"limit": {"type": "integer", "default": 0},
      "scope": {"type": "string", "default": "all"}}, [], books_reindex),
    ("books_job", "Статус фоновой задачи индексации по её id.",
     {"job_id": {"type": "string"}}, ["job_id"], books_job),
    ("books_intake_scan", "Разовый проход по папке приёма: проверка, дедуп, перенос.",
     {}, [], books_intake_scan),
    ("books_download", "Скачать файл книги в локальную папку и вернуть путь для чтения.",
     {"book_id": {"type": "integer"}, "fmt": {"type": "string", "default": ""}},
     ["book_id"], books_download),
]

HANDLERS = {name: fn for name, _d, _s, _r, fn in TOOLS}


def list_tools() -> list:
    return [{"name": name, "description": desc,
             "inputSchema": {"type": "object", "properties": schema,
                             "required": req}}
            for name, desc, schema, req, _fn in TOOLS]


# ---------------------------------------------------------------- JSON-RPC
def _call_tool(name: str, args: dict) -> dict:
    fn = HANDLERS.get(name)
    if not fn:
        return {"content": [{"type": "text", "text": f"неизвестный инструмент: {name}"}],
                "isError": True}
    try:
        out = fn(**(args or {}))
        return {"content": [{"type": "text",
                             "text": json.dumps(out, ensure_ascii=False, indent=1)}]}
    except Exception as exc:  # noqa: BLE001 — клиенту нужен текст, не трейсбек
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                "isError": True}


def handle(msg: dict):
    method = msg.get("method")
    mid = msg.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "booksvc", "version": "1.0"},
            "instructions": ("Каталог книг booksvc. Начните с books_search, "
                             "затем book_get или books_download."),
        }}
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": list_tools()}}
    if method == "tools/call":
        params = msg.get("params") or {}
        res = _call_tool(params.get("name", ""), params.get("arguments") or {})
        return {"jsonrpc": "2.0", "id": mid, "result": res}
    if mid is None:
        return None
    return {"jsonrpc": "2.0", "id": mid,
            "error": {"code": -32601, "message": f"метод не поддерживается: {method}"}}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            sys.stdout.write(json.dumps(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": -32700, "message": "не разобрал JSON"}}) + "\n")
            sys.stdout.flush()
            continue
        out = handle(msg)
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
