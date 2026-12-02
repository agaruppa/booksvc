"""Самопроверка (doctor): права на библиотеку, место, FTS5, модель, порт, состояние индекса."""
from __future__ import annotations

import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

OK = "ok"
WARN = "warn"
FAIL = "fail"


def _res(status: str, message: str, hint: str = "") -> dict:
    return {"status": status, "message": message, "hint": hint}


def check_python() -> dict:
    if sys.version_info < (3, 11):
        return _res(FAIL, f"Python {sys.version.split()[0]} — нужен 3.11+",
                    "поставьте сборку с python.org (universal2 / arm64)")
    return _res(OK, f"Python {sys.version.split()[0]}")


def check_fts5() -> dict:
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        conn.execute("CREATE VIRTUAL TABLE t2 USING fts5(x, tokenize='trigram')")
    except sqlite3.OperationalError as exc:
        return _res(FAIL, f"FTS5 недоступен: {exc}",
                    "сборка Python без FTS5. Поставьте Python с python.org — "
                    "в нём FTS5 и trigram есть из коробки")
    finally:
        conn.close()
    return _res(OK, f"FTS5 + trigram, SQLite {sqlite3.sqlite_version}")


def check_readable(root: Path | None, label: str) -> dict:
    if root is None:
        return _res(WARN, f"{label}: путь не задан в конфиге", "укажите путь в config.toml")
    if not root.exists():
        return _res(FAIL, f"{label}: нет такого пути {root}", "проверьте путь в config.toml")
    if not root.is_dir():
        return _res(FAIL, f"{label}: {root} — не каталог")
    try:
        with os.scandir(root) as it:
            next(it, None)
    except PermissionError:
        return _res(
            FAIL,
            f"{label}: нет прав на чтение {root}",
            "выдайте Full Disk Access: Системные настройки → Конфиденциальность и безопасность → "
            "Полный доступ к диску → добавьте /bin/zsh (или Python) и launchd-агент",
        )
    except OSError as exc:
        return _res(FAIL, f"{label}: {exc}")
    return _res(OK, f"{label}: читается {root}")


def check_writable(path: Path, label: str, need_bytes: int = 0) -> dict:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".doctor-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        return _res(FAIL, f"{label}: нет записи в {path} ({exc})")
    free = shutil.disk_usage(path).free
    if need_bytes and free < need_bytes:
        return _res(FAIL,
                    f"{label}: свободно {free / 2**30:.1f} ГиБ, нужно минимум {need_bytes / 2**30:.1f} ГиБ")
    return _res(OK, f"{label}: запись ok, свободно {free / 2**30:.1f} ГиБ")


def check_embeddings(url: str | None) -> dict:
    if not url:
        return _res(WARN, "эмбеддинги выключены в конфиге",
                    "включите [embeddings] enabled = true, когда поставите llama.cpp")
    try:
        req = urllib.request.Request(url.rstrip("/") + "/health", method="GET")
        with urllib.request.urlopen(req, timeout=4) as resp:
            if resp.status == 200:
                return _res(OK, f"сервер эмбеддингов отвечает: {url}")
            return _res(WARN, f"сервер эмбеддингов: HTTP {resp.status}")
    except Exception as exc:
        return _res(FAIL, f"сервер эмбеддингов недоступен ({exc})",
                    f"запустите llama-server --embedding --host 127.0.0.1 на {url}")


def check_port(port: int) -> dict:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError as exc:
            # может, на порту уже наш же сервис — это нормально при обновлении
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/health", timeout=3
                ) as resp:
                    body = resp.read().decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                body = ""
            if "booksvc" in body:
                return _res(OK, f"порт {port} занят работающим booksvc (идёт обновление)")
            return _res(WARN, f"порт {port} занят ({exc})", "смените port в config.toml")
    return _res(OK, f"порт {port} свободен")


def check_metadata_db(root: Path | None) -> dict:
    if not root:
        return _res(WARN, "metadata.db: корень не задан")
    mdb = root / "metadata.db"
    if not mdb.exists():
        return _res(WARN, f"metadata.db не найден в {root}",
                    "для существующих книг метаданные возьмутся из файлов и имён")
    try:
        conn = sqlite3.connect(f"file:{mdb}?mode=ro&immutable=1", uri=True, timeout=5)
        n = conn.execute("SELECT count(*) FROM books").fetchone()[0]
        conn.close()
    except sqlite3.Error as exc:
        return _res(FAIL, f"metadata.db не читается: {exc}")
    return _res(OK, f"metadata.db: {n} записей (только чтение, immutable)")


def check_index(db_path: Path) -> dict:
    if not db_path.exists():
        return _res(WARN, "индекс ещё не создан", "запустите: booksvc index")
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        books = conn.execute("SELECT count(*) FROM books").fetchone()[0]
        conn.close()
    except sqlite3.Error as exc:
        return _res(FAIL, f"индекс повреждён: {exc}", "пересоздайте: booksvc reindex --full")
    mode = "WAL" if Path(str(db_path) + "-wal").exists() else "rollback"
    return _res(OK, f"индекс: {books} книг, режим {mode}")


def check_ebook_convert(path: str | None) -> dict:
    if not path:
        return _res(WARN, "ebook-convert не настроен",
                    "не обязательно: fb2→epub делается своим конвертером")
    if not Path(path).exists():
        return _res(WARN, f"ebook-convert не найден: {path}",
                    "форматы mobi/azw3/pdf будут недоступны — это нормально")
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15)
        ver = (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else "?"
    except Exception as exc:
        return _res(WARN, f"ebook-convert не запускается: {exc}")
    return _res(OK, f"ebook-convert: {ver}")


def run(cfg) -> dict:
    checks = {
        "python": check_python(),
        "fts5": check_fts5(),
        "library": check_readable(cfg.paths.calibre_library, "библиотека (read-only)"),
        "extra_root": check_writable(cfg.paths.library_extra, "library-extra"),
        "state_dir": check_writable(cfg.paths.state, "каталог состояния"),
        "metadata_db": check_metadata_db(cfg.paths.calibre_library),
        "index": check_index(cfg.paths.db),
        "embeddings": check_embeddings(cfg.embeddings.url if cfg.embeddings.enabled else None),
        "ebook_convert": check_ebook_convert(cfg.convert.ebook_convert),
        "port": check_port(cfg.server.port),
    }
    for i, d in enumerate(cfg.paths.intake):
        checks[f"intake_{i}"] = check_writable(d, f"папка приёма {d}")
    for c in checks.values():
        c["ok"] = (c["status"] == OK) if c["status"] != WARN else None
        c["detail"] = c.get("message", "")
        c.setdefault("name", "")
    bad = [k for k, v in checks.items() if v["status"] == FAIL]
    warn = [k for k, v in checks.items() if v["status"] == WARN]
    return {
        "ok": not bad,
        "checks": checks,
        "summary": f"{len(checks)} проверок: ok={len(checks) - len(bad) - len(warn)} "
                   f"warn={len(warn)} fail={len(bad)}",
        "failed": bad,
        "warned": warn,
    }
