"""CLI: init, doctor, index, serve, search, stats, intake, restore, journal."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config as cfgmod
from . import db, doctor as doctormod, indexer, intake as intakemod, search as searchmod


def _open(cfg):
    idb = db.init(cfg.paths.db)
    jconn = db.init_journal(cfg.paths.journal)
    return idb, jconn


# ---------------------------------------------------------------- команды
def cmd_init(args) -> int:
    path = Path(args.config).expanduser()
    cfg = cfgmod.load(path, create_if_missing=True)
    for p in (cfg.paths.state, cfg.paths.covers, cfg.paths.cache, cfg.paths.logs, cfg.paths.library_extra):
        p.mkdir(parents=True, exist_ok=True)
    idb, _ = _open(cfg)
    db.stats(idb)
    print(f"конфиг: {path}")
    print(f"состояние: {cfg.paths.state}")
    print("дальше: booksvc doctor")
    return 0


def cmd_doctor(args) -> int:
    cfg = cfgmod.load(Path(args.config).expanduser())
    report = doctormod.run(cfg)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for name, c in report["checks"].items():
            mark = {True: "ok", False: "FAIL", None: "warn"}[c["ok"]]
            print(f"[{mark:4}] {name}: {c['detail']}")
            if c.get("hint"):
                print(f"         → {c['hint']}")
        print("\n" + report["summary"])
        print("итог:", "всё в порядке" if report["ok"] else "есть замечания")
    return 0 if report["ok"] else 1


def cmd_index(args) -> int:
    cfg = cfgmod.load(Path(args.config).expanduser())
    idb, jconn = _open(cfg)
    roots = []
    only = "library" if args.only == "calibre" else args.only  # старое имя режима
    if not only or only == "library":
        roots.append(("library", cfg.paths.library))
    if not only or only == "extra":
        roots.append(("extra", cfg.paths.library_extra))
    roots = [(src, r) for src, r in roots if r is not None]
    if not roots:
        print("не задана ни одна библиотека в конфиге: paths.library / paths.library_extra",
              file=sys.stderr)
        return 2

    total = 0
    for src, root in roots:
        if not root.exists():
            print(f"пропуск {src}: нет каталога {root}", file=sys.stderr)
            continue
        res = indexer.index_root(idb, root, src, cfg, limit=args.limit, resume=not args.full,
                                 log=lambda m: print(m, file=sys.stderr))
        print(f"\n{src}: каталогов {res.done_dirs}/{res.total_dirs}, новых {res.new}, "
              f"обновлено {res.updated}, без изменений {res.skipped}, ошибок {res.failed}")
        total += res.new + res.updated
    print("статистика:", json.dumps(db.stats(idb), ensure_ascii=False))
    return 0 if total >= 0 else 1


def cmd_serve(args) -> int:
    from .web import serve
    cfg = cfgmod.load(Path(args.config).expanduser())
    db.init(cfg.paths.db).close()   # схема и миграции при каждом старте
    serve(cfg, host=args.host, port=args.port)
    return 0


def cmd_search(args) -> int:
    cfg = cfgmod.load(Path(args.config).expanduser())
    idb, _ = _open(cfg)
    res = searchmod.search(idb, " ".join(args.query), limit=args.limit)
    print(f"найдено: {res['total']} мс: {res.get('ms', 0)} ({res.get('order')})")
    for it in res["items"]:
        print(f"  [{it['id']}] {it.get('title')} — {it.get('authors') or '-'}"
              f" | {it.get('series') or '-'} | {it.get('formats') or '-'}")
    return 0


def cmd_stats(args) -> int:
    cfg = cfgmod.load(Path(args.config).expanduser())
    idb, jconn = _open(cfg)
    out = db.stats(idb)
    out["journal"] = {r[0]: r[1] for r in jconn.execute("SELECT status, count(*) FROM intake_journal GROUP BY status")}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_intake(args) -> int:
    cfg = cfgmod.load(Path(args.config).expanduser())
    idb, jconn = _open(cfg)
    res = intakemod.scan(cfg, idb, jconn)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if args.index:
        indexer.index_root(idb, cfg.paths.library_extra, "extra", cfg, resume=True)
    return 0


def cmd_restore(args) -> int:
    cfg = cfgmod.load(Path(args.config).expanduser())
    _, jconn = _open(cfg)
    print(json.dumps(intakemod.restore(jconn, args.id, dry=args.dry), ensure_ascii=False, indent=2))
    return 0


def cmd_journal(args) -> int:
    cfg = cfgmod.load(Path(args.config).expanduser())
    _, jconn = _open(cfg)
    rows = jconn.execute(
        "SELECT id, ts, status, source, dest, note FROM intake_journal ORDER BY id DESC LIMIT ?", (args.limit,)
    ).fetchall()
    for r in rows:
        print(f"#{r[0]} {r[1]} {r[2]} {r[3]}\n   → {r[4] or '-'} {('| ' + r[5]) if r[5] else ''}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="booksvc", description="Каталог и выдача книг")
    p.add_argument("-c", "--config", default="~/.booksvc/config.toml")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="создать конфиг и каталоги").set_defaults(fn=cmd_init)

    d = sub.add_parser("doctor", help="самопроверка")
    d.add_argument("--json", action="store_true")
    d.set_defaults(fn=cmd_doctor)

    i = sub.add_parser("index", help="индексация")
    i.add_argument("--only", choices=["library", "extra", "calibre"], help="library | extra (calibre — старое имя)")
    i.add_argument("--limit", type=int)
    i.add_argument("--full", action="store_true", help="переиндексировать всё")
    i.set_defaults(fn=cmd_index)

    s = sub.add_parser("serve", help="веб и OPDS")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    s.set_defaults(fn=cmd_serve)

    q = sub.add_parser("search", help="поиск из терминала")
    q.add_argument("query", nargs="+")
    q.add_argument("--limit", type=int, default=10)
    q.set_defaults(fn=cmd_search)

    st = sub.add_parser("stats", help="состояние индекса")
    st.set_defaults(fn=cmd_stats)

    ia = sub.add_parser("intake", help="разовый обход папки приёма")
    ia.add_argument("--index", action="store_true", help="сразу проиндексировать library-extra")
    ia.set_defaults(fn=cmd_intake)

    r = sub.add_parser("restore", help="вернуть файл по записи журнала")
    r.add_argument("id", type=int)
    r.add_argument("--dry", action="store_true")
    r.set_defaults(fn=cmd_restore)

    j = sub.add_parser("journal", help="журнал приёма")
    j.add_argument("--limit", type=int, default=20)
    j.set_defaults(fn=cmd_journal)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
