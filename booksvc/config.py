"""Конфиг сервиса: один config.toml, профиль пользователя macOS."""
from __future__ import annotations

import copy
import dataclasses
import os
import tomllib
from dataclasses import dataclass, field

from .mail import Smtp
from pathlib import Path

DEFAULT_FORMATS = ["fb2", "epub", "pdf", "mobi", "azw3", "djvu", "cbz", "cbr", "txt"]
SKIP_SUFFIXES = [".part", ".crdownload", ".tmp", ".download", ".filepart", ".opdownload"]


def _expand(p: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(p)))).resolve()


def _expand_one(value, default=None):
    """Список путей → каталог; один путь → каталог; пусто → default."""
    if not value:
        return default
    if isinstance(value, (list, tuple)):
        value = next((x for x in value if str(x).strip()), None)
        return _expand(value) if value else default
    return _expand(value)


@dataclass
class Paths:
    state: Path
    config: Path | None = None
    library: Path | None = None
    library_extra: Path | None = None
    intake: list[Path] = field(default_factory=list)

    @property
    def db(self) -> Path:
        return self.state / "index.db"

    @property
    def journal(self) -> Path:
        return self.state / "journal.db"

    @property
    def covers(self) -> Path:
        return self.state / "covers"

    @property
    def cache(self) -> Path:
        return self.state / "cache"

    @property
    def logs(self) -> Path:
        return self.state / "logs"


@dataclass
class Server:
    hosts: list[str] = field(default_factory=lambda: ["127.0.0.1"])
    port: int = 8095
    user: str = ""
    password: str = ""


@dataclass
class IndexOpts:
    formats: list[str] = field(default_factory=lambda: list(DEFAULT_FORMATS))
    chunk_size: int = 600
    chunk_overlap: int = 60
    cover_sizes: list[tuple[int, int]] = field(
        default_factory=lambda: [(200, 300), (400, 600)]
    )


@dataclass
class IntakeOpts:
    stable_seconds: int = 30
    recurse: bool = False
    delete_source: bool = True
    skip_suffixes: list[str] = field(default_factory=lambda: list(SKIP_SUFFIXES))


@dataclass
class ConvertOpts:
    ebook_convert: str | None = None
    cache_ttl_days: int = 30
    cache_max_mb: int = 2048


@dataclass
class NetworkOpts:
    openlibrary: bool = False
    googlebooks: bool = False
    timeout: int = 8


@dataclass
class Embeddings:
    enabled: bool = False
    url: str = "http://127.0.0.1:8081/v1/embeddings"
    model: str = "Qwen3-Embedding-0.6B"
    batch: int = 8


@dataclass
class SearchOpts:
    limit: int = 30
    fuzzy: bool = True
    semantic: bool = False
    min_chars: int = 2


@dataclass
class UiOpts:
    title: str = "Books Online"
    short_name: str = "Books"
    accent: str = "#c8452b"
    theme: str = "auto"          # auto | light | dark
    per_page: int = 24
    language: str = ""           # "" — спросить при первом входе


@dataclass
class Config:
    paths: Paths
    server: Server = field(default_factory=Server)
    index: IndexOpts = field(default_factory=IndexOpts)
    intake: IntakeOpts = field(default_factory=IntakeOpts)
    convert: ConvertOpts = field(default_factory=ConvertOpts)
    network: NetworkOpts = field(default_factory=NetworkOpts)
    embeddings: Embeddings = field(default_factory=Embeddings)
    search: SearchOpts = field(default_factory=SearchOpts)
    ui: UiOpts = field(default_factory=UiOpts)
    smtp: "Smtp" = field(default_factory=lambda: Smtp())
    raw: dict = field(default_factory=dict)

    def ensure_dirs(self) -> None:
        for d in (self.paths.state, self.paths.covers, self.paths.cache, self.paths.logs):
            d.mkdir(parents=True, exist_ok=True)
        for d in self.paths.intake:
            d.mkdir(parents=True, exist_ok=True)


def default_state_dir() -> Path:
    env = os.environ.get("BOOKSVC_STATE")
    if env:
        return _expand(env)
    return _expand("~/.booksvc")


def find_config() -> Path:
    env = os.environ.get("BOOKSVC_CONFIG")
    if env:
        return _expand(env)
    return default_state_dir() / "config.toml"


def _sizes(raw) -> list[tuple[int, int]]:
    out = []
    for item in raw or []:
        if isinstance(item, str) and "x" in item:
            w, h = item.lower().split("x", 1)
            out.append((int(w), int(h)))
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            out.append((int(item[0]), int(item[1])))
    return out or [(200, 300), (400, 600)]


def _hosts(cfg: dict) -> list[str]:
    srv = cfg.get("server", {})
    hosts = srv.get("hosts")
    if not hosts:
        one = srv.get("host")
        hosts = [one] if one else ["127.0.0.1"]
    return [str(h) for h in hosts]


def _example_text() -> str:
    """Полный образец конфига: рядом с репозиторием или в самом пакете."""
    here = Path(__file__).resolve().parent
    for cand in (
        here.parent / "config.example.toml",
        here / "config.example.toml",
        Path.cwd() / "config.example.toml",
    ):
        try:
            if cand.is_file():
                return cand.read_text(encoding="utf-8")
        except OSError:
            continue
    return (
        "# «Books Online» — конфигурация\n"
        "[paths]\n"
        'state = "~/.booksvc"\n'
        'library = ""\n'
        'library_extra = ""\n'
        "intake = []\n"
        "\n[server]\n"
        'hosts = ["127.0.0.1"]\n'
        "port = 8095\n"
        'user = ""\n'
        'password = ""\n'
        "\n[ui]\n"
        'language = ""\n'
        'title = "Books Online"\n'
    )


def load(path: Path | str | None = None, create_if_missing: bool = False) -> Config:
    p = Path(path) if path else find_config()
    p = Path(os.path.expanduser(str(p)))
    if create_if_missing and not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_example_text(), encoding="utf-8")
    raw: dict = {}
    if p.exists():
        with open(p, "rb") as fh:
            raw = tomllib.load(fh)
    pths = raw.get("paths", {})
    state = _expand(pths["state"]) if pths.get("state") else default_state_dir()
    lib = pths.get("library") or raw.get("library")
    if not lib:  # старое имя ключа, оставлено для совместимости
        lib = pths.get("calibre_library") or raw.get("calibre_library")
    extra = pths.get("library_extra", raw.get("library_extra"))
    intake = pths.get("intake") or []
    if isinstance(intake, str):
        intake = [intake]

    cfg = raw.get("server", {})
    ix = raw.get("index", {})
    it = raw.get("intake", {})
    cv = raw.get("convert", {})
    nw = raw.get("network", {})
    em = raw.get("embeddings", {})
    se = raw.get("search", {})
    ui = raw.get("ui", {})
    sm = raw.get("smtp", {})

    return Config(
        paths=Paths(
            state=state,
            config=p,
            library=_expand_one(lib),
            library_extra=_expand_one(extra, state / "library-extra"),
            intake=[_expand(x) for x in intake],
        ),
        server=Server(
            hosts=_hosts(raw),
            port=int(cfg.get("port", 8095)),
            user=str(cfg.get("user", "") or ""),
            password=str(os.environ.get(r"BOOKSVC_PASSWORD") or cfg.get("password", "") or ""),
        ),
        index=IndexOpts(
            formats=[str(x).lower().lstrip(".") for x in ix.get("formats", DEFAULT_FORMATS)],
            chunk_size=int(ix.get("chunk_size", 600)),
            chunk_overlap=int(ix.get("chunk_overlap", 60)),
            cover_sizes=_sizes(ix.get("cover_sizes")),
        ),
        intake=IntakeOpts(
            stable_seconds=int(it.get("stable_seconds", 30)),
            recurse=bool(it.get("recurse", False)),
            delete_source=bool(it.get("delete_source", True)),
            skip_suffixes=[str(x).lower() for x in it.get("skip_suffixes", SKIP_SUFFIXES)],
        ),
        convert=ConvertOpts(
            ebook_convert=cv.get("ebook_convert"),
            cache_ttl_days=int(cv.get("cache_ttl_days", 30)),
            cache_max_mb=int(cv.get("cache_max_mb", 2048)),
        ),
        network=NetworkOpts(
            openlibrary=bool(nw.get("openlibrary", False)),
            googlebooks=bool(nw.get("googlebooks", False)),
            timeout=int(nw.get("timeout", 8)),
        ),
        embeddings=Embeddings(
            enabled=bool(em.get("enabled", False)),
            url=str(em.get("url", "http://127.0.0.1:8081/v1/embeddings")),
            model=str(em.get("model", "Qwen3-Embedding-0.6B")),
            batch=int(em.get("batch", 8)),
        ),
        search=SearchOpts(
            limit=int(se.get("limit", 30)),
            fuzzy=bool(se.get("fuzzy", True)),
            semantic=bool(se.get("semantic", False)),
            min_chars=int(se.get("min_chars", 2)),
        ),
        ui=UiOpts(
            title=str(ui.get("title", "Books Online") or "Books Online"),
            short_name=str(ui.get("short_name", "Books") or "Books"),
            accent=str(ui.get("accent", "#c8452b") or "#c8452b"),
            theme=str(ui.get("theme", "auto") or "auto"),
            per_page=int(ui.get("per_page", 24)),
            language=str(ui.get("language", "") or ""),
        ),
        smtp=Smtp(
            host=str(sm.get("host", "") or ""),
            port=int(sm.get("port", 587)),
            mode=str(sm.get("mode", "starttls") or "starttls"),
            user=str(sm.get("user", "") or ""),
            password=str(os.environ.get("BOOKSVC_SMTP_PASSWORD") or sm.get("password", "") or ""),
            sender=str(sm.get("sender", "") or ""),
            sender_name=str(sm.get("sender_name", "Книги") or "Книги"),
            max_mb=int(sm.get("max_mb", 20)),
        ),
        raw=raw,
    )


# --- запись конфига (для страницы «Настройки») ----------------------------

def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def dump_toml(raw: dict) -> str:
    """Минимальный TOML-писатель: простые значения и один уровень секций."""
    top, sections = [], []
    for k, v in raw.items():
        if isinstance(v, dict):
            lines = [f"[{k}]"]
            lines += [f"{kk} = {_toml_value(vv)}" for kk, vv in v.items()]
            sections.append("\n".join(lines))
        else:
            top.append(f"{k} = {_toml_value(v)}")
    return "\n".join(top + ([""] if top and sections else []) + ["\n\n".join(sections)]) + "\n"


def save_sections(cfg: "Config", sections: dict, top: dict | None = None) -> Path:
    """Слить изменения в raw-словарь конфига, атомарно записать файл и обновить cfg.

    sections: {"server": {"port": 8091}, "index": {...}} — значения уже приведены к типам.
    top: изменения ключей верхнего уровня (library, library_extra, intake).
    """
    raw = copy.deepcopy(cfg.raw or {})
    for name, values in (sections or {}).items():
        cur = dict(raw.get(name, {}) or {})
        cur.update(values or {})
        raw[name] = cur
    for k, v in (top or {}).items():
        raw[k] = v
    if "library" in (top or {}):
        raw.pop("calibre_library", None)  # старое имя ключа больше не пишем
    text = dump_toml(raw)
    target = Path(cfg.paths.config) if cfg.paths.config else find_config()
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)
    fresh = load(target)
    for f in dataclasses.fields(Config):
        setattr(cfg, f.name, getattr(fresh, f.name))
    return target


def save_smtp(cfg: "Config", values: dict) -> None:
    """Обновить секцию [smtp] в config.toml, не трогая остальные ключи."""
    raw = dict(cfg.raw or {})
    sm = dict(raw.get("smtp", {}) or {})
    for k in ("host", "port", "mode", "user", "sender", "sender_name", "timeout"):
        if k in values:
            sm[k] = values[k]
    sm["port"] = int(sm.get("port") or 587)
    sm["timeout"] = int(values.get("timeout") or sm.get("timeout") or 45)
    sm["max_mb"] = int(values.get("max_mb") or sm.get("max_mb") or 20)
    if values.get("password"):
        # пароль не храним в файле, если он пришёл из переменной окружения
        sm["password"] = values["password"]
    raw["smtp"] = sm
    text = dump_toml(raw)
    target = Path(cfg.paths.config) if cfg.paths.config else find_config()
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)
    cfg.raw = raw
    cfg.smtp = Smtp(
        host=str(sm.get("host", "") or ""), port=int(sm.get("port", 587)),
        mode=str(sm.get("mode", "starttls") or "starttls"),
        user=str(sm.get("user", "") or ""),
        password=str(os.environ.get("BOOKSVC_SMTP_PASSWORD") or sm.get("password", "") or ""),
        sender=str(sm.get("sender", "") or ""),
        sender_name=str(sm.get("sender_name", "Книги") or "Книги"),
        max_mb=int(sm.get("max_mb", 20)),
        timeout=int(sm.get("timeout", 45) or 45),
    )
