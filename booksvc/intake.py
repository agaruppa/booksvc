"""Приём книг: фильтр, проверка содержимого, дедуп по SHA-256, двухшаговый перенос с журналом."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import time
import zipfile
from pathlib import Path

from . import covers, db, extract

log = logging.getLogger("booksvc.intake")

BOOK_EXT = {"fb2", "epub", "pdf", "mobi", "azw3", "djvu", "cbz", "cbr", "txt"}
PARTIAL = {".part", ".crdownload", ".tmp", ".download", ".filepart", ".opdownload"}
BAD_NAME = re.compile(r"[<>:\"/\\|?*\x00-\x1f]")


# ---------------------------------------------------------------- проверки
def sniff(path: Path) -> tuple[bool, str]:
    """Возвращает (похоже_на_книгу, пояснение). Расширению не верим."""
    ext = path.suffix.lower().lstrip(".")
    try:
        with open(path, "rb") as fh:
            head = fh.read(4096)
    except OSError as exc:
        return False, f"не читается: {exc}"

    if head.startswith(b"%PDF"):
        return True, "pdf"
    if head.startswith(b"{\\rtf"):
        return (ext in ("txt", "fb2", "epub"), "rtf")
    if head[:2] == b"PK":
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist()[:200])
                if "mimetype" in names:
                    mt = zf.read("mimetype")[:64].decode("ascii", "replace").strip().lower()
                    if mt == "application/epub+zip":
                        return True, "epub"
                    if mt.startswith("application/vnd.amazon") or "kindle" in mt:
                        return True, "azw3"
                    if mt.startswith("application/vnd.comicbook"):
                        return True, "cbz"
                if any(n.lower().endswith((".xhtml", ".opf")) for n in names):
                    return True, "zip-epub-без-mimetype"
                if any(n.lower().endswith((".jpg", ".png")) for n in names):
                    return ext == "cbz", "zip-картинки"
                return False, "zip без книжного содержимого"
        except zipfile.BadZipFile:
            return False, "битый zip"
    text = None
    for enc in ("utf-8-sig", "utf-16", "cp1251"):
        try:
            text = head.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text and "<FictionBook" in text:
        return True, "fb2"
    if text and re.search(r"<html|<!doctype html", text, re.I):
        return ext in ("txt", "html", "htm", "fb2"), "html"
    if text is not None and ext in ("txt", "fb2"):
        return True, "text"
    if head.startswith(b"AT&TFORM"):
        return ext == "djvu", "djvu"
    if b"BOOKMOBI" in head[:200]:
        return ext in ("mobi", "azw3", "azw"), "mobi"
    return False, "содержимое не распознано"


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def is_partial(path: Path, stable_seconds: int,
               skip_suffixes: list[str] | None = None) -> tuple[bool, str]:
    name = path.name
    if name.startswith("."):
        return True, "скрытый файл"
    extra = {s.lower() if s.startswith(".") else "." + s.lower()
             for s in (skip_suffixes or []) if s.strip()}
    if path.suffix.lower() in PARTIAL or path.suffix.lower() in extra:
        return True, "незавершённое расширение"
    try:
        st = path.stat()
    except OSError as exc:
        return True, f"stat: {exc}"
    if time.time() - st.st_mtime < stable_seconds:
        return True, f"файл менялся менее {stable_seconds} с назад"
    if st.st_size == 0:
        return True, "нулевой размер"
    return False, ""


def safe_name(s: str | None, default: str = "Без названия", limit: int = 120) -> str:
    s = (s or "").strip()
    s = BAD_NAME.sub("_", s).replace("/", "_")
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:limit] or default


# ---------------------------------------------------------------- журнал
def journal(jconn: sqlite3.Connection, status: str, source: str, dest: str | None,
            digest: str | None, size: int | None, note: str = "") -> None:
    jconn.execute(
        "INSERT INTO intake_journal (ts, status, source, dest, sha256, size, note) VALUES (?,?,?,?,?,?,?)",
        (db.now_iso(), status, source, dest, digest, size, note),
    )
    jconn.commit()


# ---------------------------------------------------------------- перенос
def _target_path(extra_root: Path, meta, src: Path) -> Path:
    author = safe_name((meta.authors or ["Неизвестный автор"])[0], "Неизвестный автор")
    title = safe_name(meta.title or src.stem)
    year = f" ({meta.year})" if getattr(meta, "year", None) else ""
    folder = extra_root / author / f"{title}{year}"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / src.name
    n = 2
    while target.exists():
        if sha256_file(target) == sha256_file(src):
            return target  # уже есть этот же файл
        target = folder / f"{src.stem} ({n}){src.suffix}"
        n += 1
    return target


def _write_sidecars(folder: Path, meta, cfg) -> None:
    cover = None
    data = getattr(meta, "cover", None)
    if data:
        name = covers.build(data, cfg.paths.covers, covers_key_src(folder), cfg.index.cover_sizes)
        if name:
            (cfg.paths.covers / name).replace(folder / "cover.jpg")
            cover = "cover.jpg"
    payload = {
        "title": meta.title,
        "authors": meta.authors,
        "series": meta.series,
        "series_num": meta.series_num,
        "year": meta.year,
        "lang": meta.lang,
        "genres": meta.genres,
        "annotation": meta.annotation,
        "isbn": meta.isbn,
        "cover": cover,
        "source": "intake",
        "created": db.now_iso(),
    }
    (folder / "meta.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def covers_key_src(folder: Path) -> str:
    return hashlib.sha1(str(folder).encode("utf-8")).hexdigest()[:16]


def deliver(src: Path, cfg, idb: sqlite3.Connection, jconn: sqlite3.Connection) -> dict:
    """Один файл: проверки → копия → сверка хеша → удаление оригинала."""
    ok, kind = sniff(src)
    size = src.stat().st_size if src.exists() else 0
    if not ok:
        journal(jconn, "not-a-book", str(src), None, None, size, kind)
        return {"status": "not-a-book", "file": str(src), "note": kind}

    digest = sha256_file(src)
    row = idb.execute("SELECT book_id, path FROM files WHERE hash = ? LIMIT 1", (digest,)).fetchone()
    if row:
        journal(jconn, "duplicate", str(src), None, digest, size, f"уже в индексе: {row[1]}")
        return {"status": "duplicate", "file": str(src), "note": row[1]}
    seen = jconn.execute(
        "SELECT dest, status FROM intake_journal WHERE sha256 = ? AND status IN ('moved','copied')"
        " ORDER BY id DESC LIMIT 1",
        (digest,),
    ).fetchone()
    if seen:
        journal(jconn, "duplicate", str(src), None, digest, size,
                f"уже принимался: {seen[0]}")
        return {"status": "duplicate", "file": str(src), "note": seen[0]}

    ex = extract.extract(src) if src.suffix.lower() in (".fb2", ".epub", ".pdf", ".txt") else extract.Extracted(
        extract.from_filename(src), "", "none"
    )
    meta = ex.meta if (ex.meta.title or ex.meta.authors) else extract.from_filename(src)
    if getattr(ex.meta, "cover", None):
        meta.cover = ex.meta.cover

    target = _target_path(cfg.paths.library_extra, meta, src)
    tmp = target.with_name(target.name + ".copying")
    try:
        shutil.copy2(src, tmp)
        copy_digest = sha256_file(tmp)
        if copy_digest != digest:
            tmp.unlink(missing_ok=True)
            journal(jconn, "hash-mismatch", str(src), str(target), digest, size, f"копия {copy_digest}")
            return {"status": "hash-mismatch", "file": str(src), "note": "копия не совпала, оригинал не тронут"}
        if target.exists():
            tmp.unlink(missing_ok=True)
        else:
            os.replace(tmp, target)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        journal(jconn, "error", str(src), str(target), digest, size, str(exc))
        return {"status": "error", "file": str(src), "note": str(exc)}

    try:
        _write_sidecars(target.parent, meta, cfg)
    except OSError as exc:
        journal(jconn, "error", str(src), str(target), digest, size, f"sidecar: {exc}")

    if not getattr(cfg.intake, "delete_source", True):
        journal(jconn, "copied", str(src), str(target), digest, size, "источник оставлен по настройке")
        return {
            "status": "copied",
            "file": str(src),
            "dest": str(target),
            "sha256": digest,
            "removed_source": False,
            "note": "источник оставлен",
        }

    journal(jconn, "moved", str(src), str(target), digest, size, "")
    quaranantine = None
    try:
        src.unlink()
    except OSError as exc:
        quaranantine = str(exc)
    return {
        "status": "moved",
        "file": str(src),
        "dest": str(target),
        "sha256": digest,
        "removed_source": quaranantine is None,
    }


def scan(cfg, idb: sqlite3.Connection, jconn: sqlite3.Connection) -> dict:
    """Обход папок приёма. Возвращает сводку."""
    results = []
    for root in cfg.paths.intake:
        if not root.exists():
            continue
        walker = os.walk(root) if cfg.intake.recurse else [(str(root), [], os.listdir(root))]
        for dirpath, _dirs, files in walker:
            for name in files:
                p = Path(dirpath) / name
                if p.suffix.lower().lstrip(".") not in cfg.index.formats:
                    continue
                skip, why = is_partial(p, cfg.intake.stable_seconds,
                                       cfg.intake.skip_suffixes)
                if skip:
                    if why not in ("незавершённое расширение", "скрытый файл"):
                        journal(jconn, "pending", str(p), None, None, p.stat().st_size if p.exists() else 0, why)
                    continue
                results.append(deliver(p, cfg, idb, jconn))
    summary = {}
    for r in results:
        summary[r["status"]] = summary.get(r["status"], 0) + 1
    fresh = sum(summary.get(k, 0) for k in ("moved", "copied"))
    indexed = None
    if fresh and cfg.paths.library_extra and cfg.paths.library_extra.exists():
        from . import indexer
        try:
            prog = indexer.index_root(idb, cfg.paths.library_extra, "extra", cfg,
                                      resume=True, log=lambda *a: None)
            indexed = {"new": prog.new, "updated": prog.updated, "failed": prog.failed}
        except Exception as exc:  # индексация не должна рушить приём
            indexed = {"error": f"{type(exc).__name__}: {exc}"}
    return {"root": [str(x) for x in cfg.paths.intake], "count": len(results),
            "by_status": summary, "items": results[-200:], "indexed": indexed}


def restore(jconn: sqlite3.Connection, ident: int, dry: bool = False) -> dict:
    row = jconn.execute(
        "SELECT status, source, dest, sha256 FROM intake_journal WHERE id = ?", (ident,)
    ).fetchone()
    if not row:
        return {"ok": False, "error": f"записи {ident} нет в журнале"}
    status, source, dest, digest = row
    if status != "moved" or not dest:
        return {"ok": False, "error": f"запись {ident} в статусе {status} — возвращать нечего"}
    src, dst = Path(dest), Path(source)
    if not src.exists():
        return {"ok": False, "error": f"файла нет: {src}"}
    if dst.exists():
        return {"ok": False, "error": f"на месте оригинала уже есть файл: {dst}"}
    if dry:
        return {"ok": True, "dry_run": True, "from": str(src), "to": str(dst), "sha256": digest}
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    if sha256_file(dst) != digest:
        dst.unlink(missing_ok=True)
        return {"ok": False, "error": "хеш возвращённой копии не совпал, удалил её"}
    jconn.execute("INSERT INTO intake_journal (ts, status, source, dest, sha256, size, note) VALUES (?,?,?,?,?,?,?)",
                  (db.now_iso(), "restored", str(src), str(dst), digest, dst.stat().st_size, f"возврат записи {ident}"))
    jconn.commit()
    return {"ok": True, "from": str(src), "to": str(dst), "note": "source оставлен на месте (не удаляю)"}


def watch(cfg, idb: sqlite3.Connection, interval: int = 60, rounds: int = 0) -> dict:
    """Слежение за папками приёма: скан каждые interval секунд.

    rounds=0 — без ограничения (до остановки службы), иначе — указанное число проходов.
    """
    import time
    total = {"ok": True, "rounds": 0, "imported": 0, "skipped": 0, "errors": 0}
    while True:
        try:
            jconn = db.init_journal(cfg.paths.journal)
            try:
                res = scan(cfg, idb, jconn)
            finally:
                jconn.close()
            total["imported"] += int(res.get("imported") or 0)
            total["skipped"] += int(res.get("skipped") or 0)
            total["errors"] += int(res.get("errors") or 0)
        except Exception as exc:  # один сбойный проход не должен убивать наблюдение
            total["errors"] += 1
            log.warning("intake watch: %s", exc)
        total["rounds"] += 1
        if rounds and total["rounds"] >= rounds:
            return total
        time.sleep(max(5, interval))
