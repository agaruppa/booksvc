"""Локализация интерфейса.

Ключом перевода служит исходная русская строка (или шаблон с {0}, {1}).
Каталоги лежат в booksvc/locales/<код>.json как {"ru-текст": "перевод"}.
Если перевода нет — возвращается исходный текст, поэтому частичный
перевод не ломает интерфейс.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCALES = HERE / "locales"

# (код, название на своём языке, английское название)
LANGUAGES: list[tuple[str, str, str]] = [
    ("ru", "Русский", "Russian"),
    ("en", "English", "English"),
    ("es", "Español", "Spanish"),
    ("fr", "Français", "French"),
    ("de", "Deutsch", "German"),
    ("pt", "Português", "Portuguese"),
    ("zh", "中文", "Chinese"),
]

CODES = [c for c, _, _ in LANGUAGES]
NATIVE = {c: n for c, n, _ in LANGUAGES}
# BCP-47 для <html lang>, манифеста и Content-Language.
LANG_TAG = {
    "ru": "ru", "en": "en", "es": "es", "fr": "fr", "de": "de",
    "pt": "pt-BR", "zh": "zh-Hans",
}
DEFAULT = "ru"

_lock = threading.Lock()
_cache: dict[str, dict[str, str]] = {}
_state = threading.local()


def catalog(code: str) -> dict[str, str]:
    """Каталог перевода с кэшем; пустой, если файла нет."""
    code = code if code in CODES else DEFAULT
    with _lock:
        if code in _cache:
            return _cache[code]
    data: dict[str, str] = {}
    path = LOCALES / f"{code}.json"
    if code != DEFAULT and path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = {str(k): str(v) for k, v in raw.items() if not k.startswith("__")}
        except (OSError, ValueError):
            data = {}
    with _lock:
        _cache[code] = data
    return data


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def get_language() -> str:
    code = getattr(_state, "lang", None)
    if code not in CODES:
        code = os.environ.get("BOOKSVC_LANG")
    return code if code in CODES else DEFAULT


def set_language(code: str) -> str:
    code = code if code in CODES else DEFAULT
    _state.lang = code
    return code


def normalize(header: str | None) -> str:
    """Выбрать ближайший поддерживаемый язык по Accept-Language."""
    if not header:
        return DEFAULT
    items: list[tuple[float, str]] = []
    for part in header.split(","):
        part = part.strip()
        if not part:
            continue
        bits = part.split(";")
        tag = bits[0].strip().lower()
        q = 1.0
        for b in bits[1:]:
            b = b.strip()
            if b.startswith("q="):
                try:
                    q = float(b[2:])
                except ValueError:
                    q = 1.0
        items.append((q, tag))
    items.sort(reverse=True)
    for _q, tag in items:
        base = re.split(r"[-_]", tag)[0]
        if base in CODES:
            return base
    return DEFAULT


def t(text: str) -> str:
    """Перевод строки; вне запроса и без каталога — исходный текст."""
    cat = catalog(get_language())
    return cat.get(text, text)


def _(text: str) -> str:  # короткий псевдоним для шаблонов
    return t(text)


def tr(template: str, **kw) -> str:
    """Перевести шаблон с подстановками: tr("{n} книг", n=9)."""
    txt = t(template)
    try:
        return txt.format(**kw)
    except Exception:
        return template


def label(code: str) -> str:
    return NATIVE.get(code, code)


_TEXT = re.compile(r">([^<>]+)<")
_ATTR = re.compile(r'\b(placeholder|title|alt|aria-label|value)="([^"]*)"')


def translate_html(html: str) -> str:
    """Перевести текст в готовой разметке: узлы текста и видимые атрибуты.

    Так закрываются строки, зашитые прямо в HTML-шаблонах, без переписывания
    разметки. Ключ ищется по точному совпадению, поэтому разметка не страдает.
    """
    code = get_language()
    if code == DEFAULT:
        return html
    cat = catalog(code)
    if not cat:
        return html

    prefixes = [k for k in cat if len(k) > 2 and k[-1] not in ":.,!?»«"]
    prefixes.sort(key=len, reverse=True)

    def node(m):
        raw = m.group(1)
        core = raw.strip()
        if not core:
            return m.group(0)
        if core in cat:
            i = raw.index(core)
            return ">" + raw[:i] + cat[core] + raw[i + len(core):] + "<"
        # «Поиск: кровля» — переводим только префикс, данные не трогаем
        for k in prefixes:
            if core.startswith(k + ":"):
                i = raw.index(core)
                head = cat[k] + core[len(k):]
                return ">" + raw[:i] + head + raw[i + len(core):] + "<"
        return m.group(0)

    def attr(m):
        val = m.group(2)
        if val in cat:
            return f'{m.group(1)}="{cat[val]}"'
        return m.group(0)

    html = _TEXT.sub(node, html)
    return _ATTR.sub(attr, html)


_CHOOSER = """<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Choose language</title>
<style>
:root{{color-scheme:light dark}}
*{{box-sizing:border-box}}
body{{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;
  font:16px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;
  background:#f6f4f1;color:#211d1a}}
@media (prefers-color-scheme:dark){{body{{background:#17151a;color:#ece8e3}}}}
.card{{width:100%;max-width:520px;background:#fff;border:1px solid #e3ded7;border-radius:18px;
  padding:26px 24px 20px;box-shadow:0 12px 40px rgba(0,0,0,.08)}}
@media (prefers-color-scheme:dark){{.card{{background:#211e26;border-color:#332f3a}}}}
h1{{margin:0 0 4px;font-size:20px;letter-spacing:-.01em}}
p.sub{{margin:0 0 18px;font-size:14px;opacity:.6}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px}}
button{{font:inherit;cursor:pointer;padding:12px 10px;border-radius:12px;text-align:left;
  border:1px solid #e3ded7;background:#faf8f5;color:inherit;transition:.15s}}
button:hover{{border-color:#c8452b;transform:translateY(-1px)}}
@media (prefers-color-scheme:dark){{button{{background:#272430;border-color:#3a3542}}}}
b{{display:block;font-weight:600}}small{{opacity:.55;font-size:12px}}
</style></head><body><form class="card" method="post" action="/lang">
<h1>Books Online</h1>
<p class="sub">Choose your language · Выберите язык</p>
<div class="grid">{buttons}</div>
</form></body></html>"""


def chooser_page():
    """Страница выбора языка для первого входа."""
    from flask import Response
    buttons = "".join(
        f'<button type="submit" name="lang" value="{code}"><b>{native}</b><small>{code}</small></button>'
        for code, native, _en in LANGUAGES
    )
    return Response(_CHOOSER.format(lang=get_language(), buttons=buttons), mimetype="text/html")


def install(app, cfg) -> None:
    from flask import g, request

    @app.before_request
    def _pick_language():
        chosen = request.cookies.get(COOKIE, "")
        if chosen not in CODES:
            chosen = (getattr(cfg.ui, "language", "") or "").strip()
        if chosen not in CODES:
            chosen = ""
        g.lang_chosen = bool(chosen)
        g.lang = set_language(chosen or normalize(request.headers.get("Accept-Language")))

    @app.before_request
    def _need_choice():
        """Первый вход: предложить язык, пока выбор не сделан и не записан в конфиг."""
        if getattr(g, "lang_chosen", True) or request.method != "GET":
            return None
        p = request.path
        if p.startswith(("/opds", "/api", "/static", "/cover", "/download", "/health", "/lang", "/favicon")):
            return None
        if "text/html" not in (request.headers.get("Accept") or "text/html"):
            return None
        return chooser_page()

    @app.get("/lang")
    def _lang_page():
        return chooser_page()

    @app.post("/lang")
    def _lang_set():
        from flask import redirect, make_response
        code = (request.form.get("lang") or request.args.get("lang") or "").strip()
        if code not in CODES:
            code = DEFAULT
        # выбор языка — только cookie этого посетителя; язык по умолчанию задаётся в настройках
        resp = make_response(redirect(request.args.get("next") or "/"))
        resp.set_cookie(COOKIE, code, max_age=365 * 86400, samesite="Lax")
        return resp

    @app.context_processor
    def _inject():
        return {"lang": get_language(), "languages": LANGUAGES, "lang_label": label,
                "lang_chosen": getattr(g, "lang_chosen", True)}

    @app.after_request
    def _translate_html(resp):
        if get_language() == DEFAULT:
            return resp
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "text/html" not in ctype or resp.direct_passthrough or resp.status_code >= 400:
            return resp
        body = resp.get_data(as_text=True)
        out = translate_html(body)
        if out != body:
            resp.set_data(out)
        return resp


COOKIE = "lang"

FIRST_CHOICE_TEXT = "Выберите язык интерфейса"
