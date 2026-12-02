"""JSON API поверх того же индекса — для MCP-сервера и внешних клиентов.

Все маршруты наследуют Basic Auth из create_app(): before_request работает
на уровне приложения, blueprint'у достаточно не мешать.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
import uuid

from flask import Blueprint, jsonify, request

from . import db, search as search_mod


JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()


def _job_start(kind: str, fn) -> str:
    jid = uuid.uuid4().hex[:12]
    with _LOCK:
        JOBS[jid] = {"id": jid, "kind": kind, "status": "running",
                     "started": time.time(), "finished": None,
                     "result": None, "error": None}

    def run():
        try:
            res = fn()
            with _LOCK:
                JOBS[jid].update(status="done", result=res, finished=time.time())
        except Exception as exc:  # noqa: BLE001 — статус важнее трейсбека
            with _LOCK:
                JOBS[jid].update(status="failed", error=f"{type(exc).__name__}: {exc}",
                                 finished=time.time())

    threading.Thread(target=run, name=f"job-{kind}-{jid}", daemon=True).start()
    return jid


def create_blueprint(cfg, conn, retry_after=1.0) -> Blueprint:
    bp = Blueprint("api", __name__, url_prefix="/api")
    state = {"conn": conn}
    local = threading.local()

    def dbc() -> sqlite3.Connection:
        # соединение на поток: sqlite3.Connection не потокобезопасен
        if state["conn"] is not None:
            return state["conn"]
        c = getattr(local, "conn", None)
        if c is None:
            c = db.connect(cfg.paths.db)
            local.conn = c
        return c

    def limit_arg(default=20, cap=200) -> int:
        try:
            return max(1, min(cap, int(request.args.get("limit", default))))
        except (TypeError, ValueError):
            return default

    def offset_arg() -> int:
        try:
            return max(0, int(request.args.get("offset", 0)))
        except (TypeError, ValueError):
            return 0

    @bp.get("/search")
    def api_search():
        q = request.args.get("q", "").strip()
        c = dbc()
        t0 = time.perf_counter()
        res = search_mod.search(c, q, limit=limit_arg(), offset=offset_arg(),
                                author=request.args.get("author", ""),
                                series=request.args.get("series", ""),
                                fmt=request.args.get("fmt", ""))
        ms = round((time.perf_counter() - t0) * 1000, 2)
        items = [{
            "id": b["id"], "title": b.get("title"), "authors": b.get("authors"),
            "series": b.get("series"), "series_num": b.get("series_num"),
            "year": b.get("year"), "lang": b.get("lang"),
            "formats": (b.get("formats") or "").split(",") if b.get("formats") else [],
            "cover_small": b.get("cover_small"), "meta_source": b.get("meta_source"),
            "in_text": bool(b.get("hit_chunks")),
            "snippet": (b.get("snippet") or "")[:400],
        } for b in res["items"]]
        return jsonify({"query": q, "total": res["total"], "order": res.get("order"),
                        "ms": ms, "items": items})

    @bp.get("/book/<int:bid>")
    def api_book(bid: int):
        c = dbc()
        row = c.execute("SELECT * FROM books WHERE id=?", (bid,)).fetchone()
        if not row:
            return jsonify({"error": "not found", "id": bid}), 404
        book = dict(row)
        files = []
        for f in db.files_of(c, bid):
            item = {k: f[k] for k in ("id", "fmt", "size")}
            item["download"] = f"/download/{f['id']}"
            item["filename"] = f["path"].rsplit("/", 1)[-1]
            files.append(item)
        book["files"] = files
        return jsonify(book)

    @bp.get("/recent")
    def api_recent():
        c = dbc()
        ids = [r["id"] for r in c.execute(
            "SELECT id FROM books ORDER BY id DESC LIMIT ?", (limit_arg(),))]
        return jsonify({"items": search_mod.fetch_many(c, ids)})

    @bp.get("/nodata")
    def api_nodata():
        c = dbc()
        rows = c.execute(
            "SELECT * FROM books WHERE meta_source IN ('none','filename') "
            "ORDER BY id DESC LIMIT ? OFFSET ?", (limit_arg(), offset_arg())).fetchall()
        return jsonify({"items": [dict(r) for r in rows]})

    @bp.get("/stats")
    def api_stats():
        return jsonify(db.stats(dbc()))

    @bp.get("/journal")
    def api_journal():
        try:
            j = db.connect(cfg.paths.journal, readonly=True)
        except Exception as exc:  # noqa: BLE001 — журнал может ещё не существовать
            return jsonify({"error": f"journal unavailable: {exc}", "items": []}), 200
        try:
            rows = j.execute(
                "SELECT * FROM intake_journal ORDER BY id DESC LIMIT ?",
                (limit_arg(50, 500),),
            ).fetchall()
        except Exception as exc:  # noqa: BLE001 — база журнала может быть старой схемы
            j.close()
            return jsonify({"error": f"journal schema: {exc}", "items": []}), 200
        j.close()
        return jsonify({"items": [dict(r) for r in rows]})

    @bp.post("/index")
    def api_index():
        body = request.get_json(silent=True) or {}
        limit = int(body.get("limit") or 0)
        scope = body.get("scope") or "all"

        def work():
            return run_index(cfg, limit=limit, scope=scope)

        return jsonify({"job": _job_start("index", work), "limit": limit, "scope": scope})

    @bp.post("/intake/scan")
    def api_intake_scan():
        body = request.get_json(silent=True) or {}
        once = bool(body.get("once", True))

        def work():
            return run_intake(cfg, once=once)

        return jsonify({"job": _job_start("intake", work), "once": once})

    @bp.get("/browse")
    def api_browse():
        """Список подпапок для выбора пути в настройках."""
        raw = (request.args.get("path") or "").strip()
        from pathlib import Path as _P

        if raw:
            base = _P(raw).expanduser()
        else:
            base = _P.home()
        if not base.exists():
            base = _P.home()
        if base.is_file():
            base = base.parent
        dirs, err = [], ""
        try:
            with os.scandir(base) as it:
                for e in it:
                    if e.name.startswith("."):
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            dirs.append(str(base / e.name))
                    except OSError:
                        continue
        except OSError as exc:
            err = str(exc)
        dirs.sort(key=str.lower)
        return jsonify({
            "path": str(base),
            "parent": str(base.parent) if base.parent != base else "",
            "home": str(_P.home()),
            "dirs": dirs[:500],
            "error": err,
        })

    @bp.get("/jobs")
    def api_jobs():
        with _LOCK:
            items = sorted(JOBS.values(), key=lambda j: j["started"], reverse=True)
        return jsonify({"items": [dict(j) for j in items[:20]]})

    @bp.get("/jobs/<jid>")
    def api_job(jid: str):
        j = JOBS.get(jid)
        if not j:
            return jsonify({"error": "unknown job", "id": jid}), 404
        out = dict(j)
        out["elapsed"] = round((out["finished"] or time.time()) - out["started"], 1)
        return jsonify(out)

    @bp.get("/doctor")
    def api_doctor():
        from .doctor import run

        try:
            out = run(cfg)
        except Exception as exc:  # noqa: BLE001
            return jsonify({"ok": False, "error": str(exc), "checks": {}}), 200
        return jsonify(out)

    return bp


def run_index(cfg, limit: int = 0, scope: str = "all") -> dict:
    """Синхронная индексация: вызывается из джобы API и из CLI."""
    from .indexer import index_all
    conn = db.init(cfg.paths.db)
    try:
        return index_all(cfg, conn, limit=limit, scope=scope)
    finally:
        conn.close()


def run_intake(cfg, once: bool = True) -> dict:
    from .intake import scan, watch
    conn = db.init(cfg.paths.db)
    jconn = db.init_journal(cfg.paths.journal)
    try:
        if once:
            return scan(cfg, conn, jconn)
        return watch(cfg, conn)
    finally:
        conn.close()
