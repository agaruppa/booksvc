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

def tr(template: str, **kw) -> str:
    """Подстановка вида tr("свободно {t1:.1f} ГиБ", t1=12.345).

    Понимает форматную спецификацию в фигурных скобках ({t1:.1f}), не падает
    на неизвестных ключах — такой плейсхолдер остаётся как есть.
    """
    import re as _re

    def sub(m):
        key, spec = m.group(1), m.group(2)
        if key not in kw:
            return m.group(0)
        val = kw[key]
        if spec:
            try:
                return format(val, spec.lstrip(":"))
            except Exception:
                return str(val)
        return str(val)

    return _re.sub(r"\{(\w+)(:[^{}]*)?\}", sub, template)


def check_python() -> dict:
    if sys.version_info < (3, 11):
        return _res(FAIL, tr("Python {t0} — нужен 3.11+", t0=(sys.version.split()[0])),
                    "поставьте сборку с python.org (universal2 / arm64)")
    return _res(OK, f"Python {sys.version.split()[0]}")


def check_fts5() -> dict:
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        conn.execute("CREATE VIRTUAL TABLE t2 USING fts5(x, tokenize='trigram')")
    except sqlite3.OperationalError as exc:
        return _res(FAIL, tr("FTS5 недоступен: {t0}", t0=(exc)),
                    "сборка Python без FTS5. Поставьте Python с python.org — "
                    "в нём FTS5 и trigram есть из коробки")
    finally:
        conn.close()
    return _res(OK, f"FTS5 + trigram, SQLite {sqlite3.sqlite_version}")


def check_readable(root: Path | None, label: str) -> dict:
    if root is None:
        return _res(WARN, tr("{t0}: путь не задан в конфиге", t0=(label)), "укажите путь в config.toml")
    if not root.exists():
        return _res(FAIL, tr("{t0}: нет такого пути {t1}", t0=(label), t1=(root)), "проверьте путь в config.toml")
    if not root.is_dir():
        return _res(FAIL, tr("{t0}: {t1} — не каталог", t0=(label), t1=(root)))
    try:
        with os.scandir(root) as it:
            next(it, None)
    except PermissionError:
        return _res(
            FAIL,
            tr("{t0}: нет прав на чтение {t1}", t0=(label), t1=(root)),
            "выдайте Full Disk Access: Системные настройки → Конфиденциальность и безопасность → "
            "Полный доступ к диску → добавьте /bin/zsh (или Python) и launchd-агент",
        )
    except OSError as exc:
        return _res(FAIL, f"{label}: {exc}")
    return _res(OK, tr("{t0}: читается {t1}", t0=(label), t1=(root)))


def check_writable(path: Path, label: str, need_bytes: int = 0) -> dict:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".doctor-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        return _res(FAIL, tr("{t0}: нет записи в {t1} ({t2})", t0=(label), t1=(path), t2=(exc)))
    free = shutil.disk_usage(path).free
    if need_bytes and free < need_bytes:
        return _res(FAIL,
                    tr("{t0}: свободно {t1:.1f} ГиБ, нужно минимум {t2:.1f} ГиБ", t0=(label), t1=(free / 2**30), t2=(need_bytes / 2**30)))
    return _res(OK, tr("{t0}: запись ok, свободно {t1:.1f} ГиБ", t0=(label), t1=(free / 2**30)))


def check_embeddings(url: str | None) -> dict:
    if not url:
        return _res(WARN, "эмбеддинги выключены в конфиге",
                    "включите [embeddings] enabled = true, когда поставите llama.cpp")
    try:
        req = urllib.request.Request(url.rstrip("/") + "/health", method="GET")
        with urllib.request.urlopen(req, timeout=4) as resp:
            if resp.status == 200:
                return _res(OK, tr("сервер эмбеддингов отвечает: {t0}", t0=(url)))
            return _res(WARN, tr("сервер эмбеддингов: HTTP {t0}", t0=(resp.status)))
    except Exception as exc:
        return _res(FAIL, tr("сервер эмбеддингов недоступен ({t0})", t0=(exc)),
                    tr("запустите llama-server --embedding --host 127.0.0.1 на {t0}", t0=(url)))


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
                return _res(OK, tr("порт {t0} занят работающим booksvc (идёт обновление)", t0=(port)))
            return _res(WARN, tr("порт {t0} занят ({t1})", t0=(port), t1=(exc)), "смените port в config.toml")
    return _res(OK, tr("порт {t0} свободен", t0=(port)))


def check_metadata_db(root: Path | None) -> dict:
    if not root:
        return _res(WARN, "metadata.db: корень не задан")
    mdb = root / "metadata.db"
    if not mdb.exists():
        return _res(WARN, tr("metadata.db не найден в {t0}", t0=(root)),
                    "для существующих книг метаданные возьмутся из файлов и имён")
    try:
        conn = sqlite3.connect(f"file:{mdb}?mode=ro&immutable=1", uri=True, timeout=5)
        n = conn.execute("SELECT count(*) FROM books").fetchone()[0]
        conn.close()
    except sqlite3.Error as exc:
        return _res(FAIL, tr("metadata.db не читается: {t0}", t0=(exc)))
    return _res(OK, tr("metadata.db: {t0} записей (только чтение, immutable)", t0=(n)))


def check_index(db_path: Path) -> dict:
    if not db_path.exists():
        return _res(WARN, "индекс ещё не создан", "запустите: booksvc index")
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        books = conn.execute("SELECT count(*) FROM books").fetchone()[0]
        conn.close()
    except sqlite3.Error as exc:
        return _res(FAIL, tr("индекс повреждён: {t0}", t0=(exc)), "пересоздайте: booksvc reindex --full")
    mode = "WAL" if Path(str(db_path) + "-wal").exists() else "rollback"
    return _res(OK, tr("индекс: {t0} книг, режим {t1}", t0=(books), t1=(mode)))


def check_ebook_convert(path: str | None) -> dict:
    if not path:
        return _res(WARN, "ebook-convert не настроен",
                    "не обязательно: fb2→epub делается своим конвертером")
    if not Path(path).exists():
        return _res(WARN, tr("ebook-convert не найден: {t0}", t0=(path)),
                    "форматы mobi/azw3/pdf будут недоступны — это нормально")
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15)
        ver = (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else "?"
    except Exception as exc:
        return _res(WARN, tr("ebook-convert не запускается: {t0}", t0=(exc)))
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
        checks[f"intake_{i}"] = check_writable(d, tr("папка приёма {t0}", t0=(d)))
    for c in checks.values():
        c["ok"] = (c["status"] == OK) if c["status"] != WARN else None
        c["detail"] = c.get("message", "")
        c.setdefault("name", "")
    bad = [k for k, v in checks.items() if v["status"] == FAIL]
    warn = [k for k, v in checks.items() if v["status"] == WARN]
    return {
        "ok": not bad,
        "checks": checks,
        "summary": tr("{t0} проверок: ok={t1} warn={t2} fail={t3}",
                      t0=len(checks), t1=len(checks) - len(bad) - len(warn),
                      t2=len(warn), t3=len(bad)),
        "failed": bad,
        "warned": warn,
    }
