"""Веб-морда: серверный HTML без JS-сборки и без CDN.

Дизайн: светлая и тёмная тема по prefers-color-scheme, системный шрифт,
мягкие поверхности, скругления 16px, аккуратные состояния наведения.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import mimetypes
import os
import sqlite3
import threading
from pathlib import Path

from . import i18n
from .i18n import tr as _t
tr = _t
from urllib.parse import quote

from flask import Flask, Response, abort, redirect, request, send_file, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from . import convert, db, mail, search, users as _users
from .config import save_smtp

PAGE = 40

CSS = """
*,*::before,*::after{box-sizing:border-box}
:root{
  --bg:#fbfbfd; --surface:#ffffff; --surface-2:#f5f5f7; --border:rgba(0,0,0,.09);
  --fg:#0b0b0f; --dim:#6e6e76; --accent:#0a84ff; --accent-fg:#fff;
  --ok:#30a46c; --err:#e5484d; --radius:16px;
  --shadow:0 1px 2px rgba(0,0,0,.05), 0 8px 24px -12px rgba(0,0,0,.16);
  --ring:0 0 0 4px rgba(10,132,255,.18);
}
@media (prefers-color-scheme: dark){
  :root{
    --bg:#0a0a0c; --surface:#141419; --surface-2:#1c1c23; --border:rgba(255,255,255,.10);
    --fg:#f4f4f7; --dim:#9a9aa5; --accent:#0a84ff; --accent-fg:#fff;
    --ok:#3dd68c; --err:#ff6369;
    --shadow:0 1px 2px rgba(0,0,0,.4), 0 12px 32px -16px rgba(0,0,0,.7);
    --ring:0 0 0 4px rgba(10,132,255,.25);
  }
}
html{-webkit-text-size-adjust:100%}
body{
  margin:0;background:var(--bg);color:var(--fg);
  font:15px/1.55 -apple-system,BlinkMacSystemFont,"SF Pro Text","Inter","Segoe UI",system-ui,sans-serif;
  -webkit-font-smoothing:antialiased;
}
a{color:inherit}
h1{font-size:26px;line-height:1.2;letter-spacing:-.02em;margin:0 0 4px}
h2{font-size:17px;letter-spacing:-.01em;margin:0 0 12px}
.mono{font-variant-numeric:tabular-nums}

/* header */
header{
  position:sticky;top:0;z-index:20;display:flex;gap:10px;align-items:center;
  padding:10px max(20px,calc((100vw - 1180px)/2));
  background:color-mix(in srgb,var(--bg) 78%,transparent);
  backdrop-filter:saturate(180%) blur(16px);-webkit-backdrop-filter:saturate(180%) blur(16px);
  border-bottom:1px solid var(--border);
}
.brand{font-weight:650;letter-spacing:-.02em;text-decoration:none;font-size:16px;display:flex;gap:8px;align-items:center;white-space:nowrap;flex:0 0 auto}
.brand .dot{width:9px;height:9px;border-radius:3px;background:var(--accent);box-shadow:0 0 12px var(--accent);flex:0 0 auto}
header nav{display:flex;gap:2px;margin-left:auto;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none}
header nav::-webkit-scrollbar{display:none}
header nav a{
  text-decoration:none;color:var(--dim);padding:7px 12px;border-radius:10px;font-size:14px;font-weight:500;
  white-space:nowrap;flex:0 0 auto;transition:color .15s,background .15s;
}
header nav a:hover{color:var(--fg);background:var(--surface-2)}
header nav a.on{color:var(--fg);background:var(--surface-2)}
.langpick{margin-left:6px;flex:0 0 auto}
.langpick select{
  appearance:none;-webkit-appearance:none;border:1px solid var(--line);background:var(--surface-2);
  color:var(--fg);font:inherit;font-size:13px;padding:5px 24px 5px 9px;border-radius:9px;cursor:pointer;
  background-image:linear-gradient(45deg,transparent 50%,var(--muted) 50%),linear-gradient(135deg,var(--muted) 50%,transparent 50%);
  background-position:calc(100% - 14px) calc(50% - 1px),calc(100% - 9px) calc(50% - 1px);
  background-size:5px 5px,5px 5px;background-repeat:no-repeat;max-width:130px;text-overflow:ellipsis;
}
.langpick select:hover{border-color:var(--accent)}

main{max-width:1180px;margin:0 auto;padding:26px 20px 72px}

/* hero / search */
.hero{padding:22px 0 26px}
.hero p{margin:0;color:var(--dim)}
form.q{display:flex;gap:10px;margin:18px 0 26px}
.field{position:relative;flex:1}
.field svg{position:absolute;left:15px;top:50%;transform:translateY(-50%);opacity:.45;width:17px;height:17px}
input:where(:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=submit]):not([type=button])),select,textarea{
  width:100%;padding:12px 14px;border-radius:12px;border:1px solid var(--border);
  background:var(--surface);color:var(--fg);font:inherit;font-size:15px;
  transition:border-color .15s, box-shadow .15s;
  appearance:none;-webkit-appearance:none;
}
select{
  background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23888' stroke-width='2'><path d='m6 9 6 6 6-6'/></svg>");
  background-repeat:no-repeat;background-position:right 12px center;background-size:16px;padding-right:38px;
}
.field input[type=search]{padding-left:42px}
input:focus,select:focus,textarea:focus{outline:none;border-color:var(--accent);box-shadow:var(--ring)}
.btn{
  display:inline-flex;align-items:center;gap:8px;padding:11px 18px;border-radius:12px;
  border:1px solid transparent;background:var(--accent);color:var(--accent-fg);
  font:inherit;font-weight:600;font-size:14.5px;cursor:pointer;text-decoration:none;
  transition:filter .15s,transform .06s,background .15s;
}
.btn:hover{filter:brightness(1.08)}
.btn:active{transform:scale(.985)}
.btn.ghost{background:var(--surface);color:var(--fg);border-color:var(--border)}
.btn.ghost:hover{background:var(--surface-2);filter:none}
.btn.sm,.btn.small{padding:8px 13px;font-size:13.5px;border-radius:10px}
pre.code{white-space:pre-wrap;word-break:break-word;overflow-x:auto;max-width:100%;margin:8px 0;
  background:var(--surface-2);border:1px solid var(--border);border-radius:12px;padding:12px 14px;
  font:12.5px/1.55 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.codewrap{position:relative;margin:8px 0}
.codewrap pre.code{margin:0;padding:38px 12px 12px;white-space:pre-wrap;word-break:break-word;
  overflow-wrap:anywhere;font-size:11.5px}
.copybtn{position:absolute;top:8px;right:8px;font:600 11px/1 inherit;padding:6px 10px;
  border-radius:8px;border:1px solid var(--border);background:var(--surface);color:var(--muted);
  cursor:pointer}
.copybtn:hover{color:var(--text);border-color:var(--muted)}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.92em;overflow-wrap:anywhere}
.tbl td,.tbl th{overflow-wrap:anywhere}

/* grid */
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(148px,1fr));gap:22px 18px}
.card{text-decoration:none;color:inherit;display:flex;flex-direction:column;gap:9px;transition:transform .18s ease}
.card:hover{transform:translateY(-3px)}
.card .shade{
  border-radius:12px;overflow:hidden;background:var(--surface-2);
  box-shadow:var(--shadow);aspect-ratio:2/3;
}
.card img{width:100%;height:100%;object-fit:cover;display:block}
.card .t{font-size:13.5px;line-height:1.35;font-weight:560;letter-spacing:-.01em;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.card .a{color:var(--dim);font-size:12.5px;margin-top:3px;
  display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical;overflow:hidden}

/* panels */
.panel{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:22px;box-shadow:var(--shadow)}
.panel + .panel{margin-top:18px}
.cmdlist{display:block;margin-top:4px}
.cmd{padding:8px 0;border-top:1px solid var(--border)}
.cmd:first-child{border-top:0}
.cmd .hd{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.cmd code{font-size:13px}
.cmd .dim{display:block;font-size:13px;margin-top:2px}
.cmd .dim code.path{word-break:normal;overflow-wrap:anywhere;white-space:normal}
details.panel2{border:1px solid var(--border);border-radius:12px;padding:10px 12px;margin-top:10px;background:var(--surface)}
details.panel2>summary{cursor:pointer;font-weight:600;font-size:14px;color:var(--muted)}
details.panel2[open]>summary{margin-bottom:8px}
.dim{color:var(--dim)}
.small{font-size:13px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}
.chip{display:inline-flex;align-items:center;gap:6px;padding:6px 12px;border:1px solid var(--border);
  border-radius:999px;font-size:13px;text-decoration:none;background:var(--surface);color:var(--fg)}
.chip:hover{background:var(--surface-2)}
.chip.acc{border-color:color-mix(in srgb,var(--accent) 40%,transparent);color:var(--accent)}

/* tabs */
.tabs{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 22px;padding:6px;border:1px solid var(--border);
  border-radius:14px;background:var(--surface-2)}
.tabs .tab{padding:9px 15px;border-radius:10px;font-size:14px;font-weight:500;color:var(--dim);
  text-decoration:none;white-space:nowrap;transition:background .15s,color .15s}
.tabs .tab:hover{background:var(--surface);color:var(--fg)}
.tabs .tab.on{background:var(--surface);color:var(--fg);box-shadow:0 1px 3px rgba(0,0,0,.12);font-weight:600}
@media(max-width:760px){
  .tabs{gap:4px;padding:5px}
  .tabs .tab{padding:8px 12px;font-size:13.5px;flex:0 0 auto}
}
.tbl{width:100%;border-collapse:collapse;font-size:14px}
.tbl th,.tbl td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--border);vertical-align:top}
.tbl th{font-weight:600;color:var(--dim);font-size:13px;text-transform:uppercase;letter-spacing:.03em}
.tbl tr:last-child td{border-bottom:none}
.tablewrap{max-width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch}
.tbl td form.inline{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.tbl td form.inline select,.tbl td form.inline input{width:auto;min-width:0;flex:1 1 150px}
.tbl td form.inline button{flex:0 0 auto}
@media(max-width:720px){
  .tbl.stack thead{display:none}
  .tbl.stack,.tbl.stack tbody,.tbl.stack tr,.tbl.stack td{display:block;width:auto}
  .tbl.stack tr{border:1px solid var(--border);border-radius:12px;padding:6px 4px;margin:0 0 12px}
  .tbl.stack td{border:0;padding:6px 10px}
  .tbl.stack td::before{content:attr(data-label);display:block;font-size:11.5px;font-weight:600;
    text-transform:uppercase;letter-spacing:.04em;color:var(--dim);margin-bottom:4px}
  .tbl.stack td:empty{display:none}
}

/* book page */
.book{display:grid;grid-template-columns:240px 1fr;gap:32px;align-items:start}
.book .cover{border-radius:14px;overflow:hidden;box-shadow:var(--shadow);background:var(--surface-2);position:sticky;top:86px}
.book .cover img{width:100%;display:block}
.book h1{margin-bottom:6px}
.btns{display:flex;flex-wrap:wrap;gap:10px;margin:18px 0 6px}

/* tables */
table{width:100%;border-collapse:collapse;font-size:13.5px}
th{text-align:left;font-weight:600;color:var(--dim);font-size:12px;text-transform:uppercase;
   letter-spacing:.04em;padding:8px 10px;border-bottom:1px solid var(--border)}
td{padding:10px;border-bottom:1px solid var(--border);vertical-align:top}
tr:last-child td{border-bottom:none}
.tag{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600}
.tag.good{background:color-mix(in srgb,var(--ok) 16%,transparent);color:var(--ok)}
.tag.bad{background:color-mix(in srgb,var(--err) 16%,transparent);color:var(--err)}
.err{padding:10px 14px;border-radius:10px;margin:0 0 14px;font-size:14.5px;
  border:1px solid color-mix(in srgb,var(--err) 45%,transparent);
  background:color-mix(in srgb,var(--err) 10%,transparent);color:var(--err)}

/* forms */
.row{display:grid;grid-template-columns:1fr 1fr;gap:16px}
label.f,label.field{display:block;margin-bottom:14px}
label.field > span{display:block;font-size:13px;font-weight:600;margin-bottom:6px}
label.field > small{display:block;margin-top:6px;line-height:1.35}
label.field > input,label.field > select,label.field > textarea{width:100%}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:16px}
.chips .chk{display:inline-flex;align-items:center;gap:7px;padding:6px 12px;border:1px solid var(--border);
  border-radius:999px;font-size:13px;cursor:pointer;background:var(--surface);user-select:none}
.chips .chk input{width:auto;margin:0}
.chips .chk:hover{background:var(--surface-2)}
.actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:6px}
form + .panel,.panel + form{margin-top:22px}
form + h2,.card + h2{margin-top:26px}
.picks{margin-top:8px;border-top:1px solid var(--border);padding-top:6px}
.fpick{position:fixed;inset:0;background:rgba(10,12,20,.55);display:flex;align-items:center;justify-content:center;padding:16px;z-index:50}
.fpick[hidden]{display:none}
.fpick-card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);width:min(560px,100%);max-height:80vh;display:flex;flex-direction:column;box-shadow:var(--shadow)}
.fpick-head,.fpick-foot{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:12px 16px}
.fpick-head{border-bottom:1px solid var(--border)}
.fpick-foot{border-top:1px solid var(--border)}
.fpick-x{background:none;border:0;font-size:22px;line-height:1;color:var(--muted);cursor:pointer}
.fpick-path{padding:8px 16px;font:12px/1.4 var(--mono,ui-monospace);color:var(--muted);word-break:break-all}
.fpick-list{overflow:auto;padding:4px 8px 8px}
.fpick-row{display:block;width:100%;text-align:left;background:none;border:0;border-radius:8px;padding:9px 10px;color:var(--fg);cursor:pointer;font:inherit}
.fpick-row:hover{background:var(--hover,rgba(127,127,127,.12))}
.fpick-empty{padding:14px 10px;color:var(--muted)}
.pickrow{display:flex;justify-content:space-between;gap:12px;align-items:baseline;text-decoration:none;color:var(--fg);
  padding:10px 10px;border-radius:10px;transition:background .15s}
.pickrow:hover{background:var(--surface2)}
.pickrow span:first-child{font-weight:500}
.pickrow .dim{color:var(--dim);font-size:13px;text-align:right;flex:0 0 auto;max-width:45%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
label.f > span{display:block;font-size:13px;font-weight:600;margin-bottom:6px}
label.f > em{display:block;font-size:12.5px;color:var(--dim);font-style:normal;margin-top:6px}
.note{border-left:3px solid var(--accent);padding:12px 16px;border-radius:0 10px 10px 0;
      background:color-mix(in srgb,var(--accent) 8%,transparent);font-size:13.5px;margin:0 0 18px}
.note.ok{border-left-color:var(--ok);background:color-mix(in srgb,var(--ok) 8%,transparent)}
.note.err{border-left-color:var(--err);background:color-mix(in srgb,var(--err) 8%,transparent)}
.flash{padding:12px 16px;border-radius:12px;margin-bottom:18px;font-size:14px;border:1px solid var(--border)}
.flash.ok{border-color:color-mix(in srgb,var(--ok) 45%,transparent);background:color-mix(in srgb,var(--ok) 10%,transparent)}
.flash.err{border-color:color-mix(in srgb,var(--err) 45%,transparent);background:color-mix(in srgb,var(--err) 10%,transparent)}
hr{border:none;border-top:1px solid var(--border);margin:22px 0}
nav.pages{display:flex;gap:8px;margin-top:26px;align-items:center}
nav.pages a{padding:8px 14px;border-radius:10px;border:1px solid var(--border);text-decoration:none;background:var(--surface);font-size:14px}
nav.pages a:hover{background:var(--surface-2)}
@media(max-width:760px){
  header{flex-wrap:wrap;gap:6px;padding:10px 16px}
  .brand{width:100%;font-size:15px}
  header nav{margin-left:0;width:100%;justify-content:space-between}
  header nav a{padding:7px 9px;font-size:13.5px}
  main{padding:18px 16px 60px}
  .book{grid-template-columns:1fr}
  .book .cover{position:static;max-width:190px}
  .row{grid-template-columns:1fr}
  h1{font-size:22px}
  form.q{gap:8px}
  .grid{grid-template-columns:repeat(auto-fill,minmax(128px,1fr));gap:18px 12px}
  .panel{padding:18px;border-radius:14px}
}
"""

def _esc(v) -> str:
    return html.escape(str(v or ""))


def _d(row) -> dict:
    return dict(row) if row is not None else {}


_THEME_CSS = {
    "light": ":root{--bg:#fbfbfd!important;--surface:#fff!important;--surface-2:#f5f5f7!important;"
             "--border:rgba(0,0,0,.09)!important;--fg:#0b0b0f!important;--dim:#6e6e76!important}",
    "dark": ":root{--bg:#0a0a0c!important;--surface:#141419!important;--surface-2:#1c1c23!important;"
            "--border:rgba(255,255,255,.10)!important;--fg:#f4f4f7!important;--dim:#9a9aa5!important}",
}


_SW = r"""/* booksvc service worker v%(ver)s */
const CACHE = 'booksvc-v%(ver)s';
const SHELL = ['/offline', '/static/icons/icon-192.png', '/static/icons/apple-touch-icon.png'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.filter((k) => k.startsWith('booksvc-') && k !== CACHE).map((k) => caches.delete(k))
    )).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/opds')) return;

  if (req.mode === 'navigate') {
    e.respondWith(
      fetch(req).catch(() => caches.match('/offline').then((r) => r || new Response('offline', {status: 503})))
    );
    return;
  }
  if (url.pathname.startsWith('/static/')) {
    e.respondWith(
      caches.match(req).then((hit) => {
        const net = fetch(req).then((res) => {
          if (res && res.ok) caches.open(CACHE).then((c) => c.put(req, res.clone()));
          return res;
        }).catch(() => hit);
        return hit || net;
      })
    );
  }
});
"""


def _ui(cfg):
    return getattr(cfg, "ui", None) if cfg is not None else None


def _lang_options() -> str:
    cur = i18n.get_language()
    out = []
    for item in i18n.LANGUAGES:
        code, name = (item, item) if isinstance(item, str) else (item[0], item[1])
        out.append(f'<option value="{_esc(code)}"{" selected" if code == cur else ""}>{_esc(name)}</option>')
    return "".join(out)

def layout(title: str, body: str, active: str = "", cfg=None) -> str:
    nav = [("/", tr("Библиотека")), ("/search", tr("Поиск")), ("/mail", tr("Почта")), ("/settings", tr("Настройки"))]
    try:
        _role = getattr(request, "bs_role", "admin")
    except Exception:
        _role = "admin"
    if _role != "admin":
        nav = [x for x in nav if x[0] != "/settings"]
    links = "".join(
        f'<a class="{"on" if active == href else ""}" href="{href}">{name}</a>'
        for href, name in nav
    )
    ui = _ui(cfg)
    app_name = _esc(ui.title if ui else "Книга онлайн")
    accent = (ui.accent if ui else "#0a84ff") or "#0a84ff"
    theme = (ui.theme if ui else "auto") or "auto"
    extra = ""
    if ui:
        extra += (f":root{{--accent:{accent};--accent-fg:#fff}}")
    if theme in _THEME_CSS:
        extra += _THEME_CSS[theme]
    scheme = {"light": "light", "dark": "dark"}.get(theme, "light dark")
    html = f"""<!doctype html>
<html lang="{i18n.get_language()}"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="{scheme}">
<meta name="theme-color" content="{accent}">
<meta name="application-name" content="{app_name}">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="{app_name}">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="format-detection" content="telephone=no">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png">
<link rel="icon" href="/static/icons/favicon-32.png" sizes="32x32">
<link rel="icon" href="/static/icons/icon-192.png" sizes="192x192">
<title>{_esc(tr(title))}</title>
<style>{CSS}</style>
<style>{extra}</style>
</head><body>
<header>
  <a class="brand" href="/"><span class="dot"></span>{app_name}</a>
  <nav>{links}</nav>
  <form class="langpick" method="post" action="/lang?next={quote(request.full_path if request.query_string else request.path, safe='/')}">
    <select name="lang" aria-label="{_t('Язык интерфейса')}" onchange="this.form.submit()">{_lang_options()}</select>
  </form>
</header>
<main>{body}</main>
<div id="fpick" class="fpick" hidden>
  <div class="fpick-card" role="dialog" aria-modal="true" aria-label="Выбор папки">
    <div class="fpick-head"><b>Выбор папки</b><button type="button" class="fpick-x" data-fp-close>&times;</button></div>
    <div class="fpick-path" id="fp-path">/</div>
    <div class="fpick-list" id="fp-list"></div>
    <div class="fpick-foot">
      <button type="button" class="btn ghost" data-fp-up>Вверх</button>
      <button type="button" class="btn" data-fp-take>Выбрать эту папку</button>
    </div>
  </div>
</div>
<script>
(function () {{
  var box = document.getElementById('fpick');
  if (!box) return;
  var target = null, cur = '';
  function q(sel) {{ return box.querySelector(sel); }}
  function load(path) {{
    q('#fp-list').innerHTML = '<div class="fpick-empty">Загрузка…</div>';
    fetch('/api/browse?path=' + encodeURIComponent(path || ''), {{credentials: 'same-origin'}})
      .then(function (r) {{ return r.json(); }})
      .then(function (d) {{
        cur = d.path || '';
        q('#fp-path').textContent = cur;
        q('[data-fp-up]').disabled = !d.parent;
        var html = '';
        if (d.error) html += '<div class="fpick-empty">' + d.error + '</div>';
        (d.dirs || []).forEach(function (p) {{
          var name = p.split('/').filter(Boolean).pop() || p;
          html += '<button type="button" class="fpick-row" data-p="' + p.replace(/"/g, '&quot;') + '">' + name + '</button>';
        }});
        if (!(d.dirs || []).length && !d.error) html += '<div class="fpick-empty">Подпапок нет</div>';
        q('#fp-list').innerHTML = html;
      }}).catch(function () {{ q('#fp-list').innerHTML = '<div class="fpick-empty">Не удалось прочитать каталог</div>'; }});
  }}
  box.addEventListener('click', function (e) {{
    if (e.target === box || e.target.hasAttribute('data-fp-close')) {{ box.hidden = true; return; }}
    var row = e.target.closest('[data-p]');
    if (row) {{ load(row.getAttribute('data-p')); return; }}
    if (e.target.closest('[data-fp-up]')) {{ fetch('/api/browse?path=' + encodeURIComponent(cur), {{credentials:'same-origin'}}).then(function(r){{return r.json();}}).then(function(d){{ load(d.parent || ''); }}); return; }}
    if (e.target.closest('[data-fp-take]')) {{
      if (target && cur) {{ target.value = cur; target.dispatchEvent(new Event('change', {{bubbles: true}})); }}
      box.hidden = true;
    }}
  }});
  document.addEventListener('click', function (e) {{
    var b = e.target.closest('[data-browse]');
    if (!b) return;
    e.preventDefault();
    target = b.parentElement.querySelector('input');
    box.hidden = false;
    load((target && target.value) || '');
  }});
}})();
if ('serviceWorker' in navigator) {{
  window.addEventListener('load', function () {{
    navigator.serviceWorker.register('/sw.js', {{scope: '/'}}).catch(function () {{}});
  }});
}}
</script>
</body></html>"""
    return i18n.translate_html(html)


def _cover_url(row) -> str:
    r = _d(row)
    return f"/cover/{quote(r['cover'])}" if r.get("cover") else "/cover/_placeholder-200.jpg"


def _cards(rows) -> str:
    if not rows:
        return '<p class="dim">Ничего не найдено.</p>'
    out = ['<div class="grid">']
    for row in rows:
        r = _d(row)
        out.append(
            f'<a class="card" href="/book/{r["id"]}">'
            f'<div class="shade"><img loading="lazy" src="{_cover_url(r)}" alt=""></div>'
            f'<div class="t">{_esc(r["title"] or "без названия")}'
            f'<div class="a">{_esc(r["authors"] or "автор неизвестен")}</div></div></a>'
        )
    out.append("</div>")
    return "".join(out)


def _flash(msg: str, kind: str = "ok") -> str:
    if not msg:
        return ""
    return f'<div class="flash {kind}">{_esc(msg)}</div>'


def create_app(cfg, conn: sqlite3.Connection | None = None) -> Flask:
    app = Flask(__name__)
    # за обратным прокси (Caddy) — учитывать X-Forwarded-Proto/Host, иначе OPDS отдаёт http-ссылки
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    # waitress обслуживает запросы в нескольких потоках, а объект sqlite3.Connection
    # не потокобезопасен: одно общее соединение давало «bad parameter or other API
    # misuse» и 500 на части запросов. Поэтому соединение своё для каждого потока.
    state = {"conn": conn}
    local = threading.local()
    i18n.install(app, cfg)

    def dbc() -> sqlite3.Connection:
        if state["conn"] is not None:
            return state["conn"]
        c = getattr(local, "conn", None)
        if c is None:
            c = db.connect(cfg.paths.db)
            local.conn = c
        return c

    @app.teardown_appcontext
    def _close_thread_conn(exc):  # noqa: ARG001 - вызывается Flask после запроса
        c = getattr(local, "conn", None)
        if c is not None:
            try:
                c.close()
            except Exception:
                pass
            local.conn = None

    try:
        _users.ensure_default_admin(dbc(), cfg.server.user, cfg.server.password)
    except Exception as _exc:  # не валим сервис из-за миграции пользователей
        log.warning("users: %s", _exc)

    def _session_token(user: str) -> str:
        row = _users.get_user(dbc(), user)
        return _users.token_for(row) if row else ""

    def _same(a: str, b: str) -> bool:
        """Сравнение без падения на не-ASCII: compare_digest требует ASCII."""
        try:
            return hmac.compare_digest((a or "").encode("utf-8"), (b or "").encode("utf-8"))
        except Exception:
            return False

    def _cookie_user() -> dict | None:
        raw = request.cookies.get("bs_session", "")
        if "|" not in raw:
            return None
        name, _, tok = raw.rpartition("|")
        return _users.check_token(dbc(), name, tok)

    def auth_user() -> dict | None:
        """Кто пришёл: {'name','role'} либо None. Без настроенных пользователей
        авторизация выключена и работаем как admin."""
        if not _users.has_users(dbc()):
            return {"name": "admin", "role": "admin"}
        u = _cookie_user()
        if u:
            return {"name": u["name"], "role": u["role"]}
        hdr = request.headers.get("Authorization", "")
        if hdr.startswith("Basic "):
            try:
                name, _, pw = base64.b64decode(hdr[6:]).decode("utf-8", "replace").partition(":")
            except Exception:
                return None
            u = _users.authenticate(dbc(), name.strip(), pw)
            if u:
                return {"name": u["name"], "role": u["role"]}
        return None

    def auth_ok() -> bool:
        return auth_user() is not None

    def is_admin() -> bool:
        u = auth_user()
        return bool(u and u.get("role") == "admin")

    PUBLIC = ("/health", "/login", "/lang", "/manifest.webmanifest", "/sw.js", "/offline")

    ADMIN_ONLY = ("/settings", "/intake", "/api/browse", "/api/intake", "/mcp")

    @app.before_request
    def guard():
        if request.path in PUBLIC or request.path.startswith("/static/"):
            return None
        me = auth_user()
        if me:
            request.bs_role = me.get("role", "user")
            request.bs_user = me.get("name", "")
            if (is_admin_only(request.path) and me.get("role") != "admin"):
                machine = request.path.startswith("/api/")
                if machine:
                    return Response("Недостаточно прав", 403, {"Content-Type": "text/plain; charset=utf-8"})
                return layout(_t("Недостаточно прав"), f'<section class="panel"><h2 style="margin-top:0">{_t("Недостаточно прав")}</h2><p class="dim">{_t("Раздел доступен только администратору.")}</p><p><a class="btn" href="/">← {_t("В библиотеку")}</a></p></section>', "", cfg), 403
            return None
        machine = (request.path.startswith(("/api/", "/opds", "/download/", "/cover/"))
                   or request.path in ("/api", "/opds"))
        if machine:
            return Response("Требуется авторизация", 401,
                            {"WWW-Authenticate": 'Basic realm="booksvc"'})
        nxt = request.full_path if request.method == "GET" else "/"
        return redirect("/login?next=" + quote(nxt.rstrip("?"), safe=""))

    def is_admin_only(path: str) -> bool:
        return any(path == a or path.startswith(a + "/") for a in ADMIN_ONLY)

    _fails: dict[str, list[float]] = {}

    def _throttled(ip: str) -> bool:
        import time as _t
        now = _t.time()
        hits = [t for t in _fails.get(ip, []) if now - t < 600]
        _fails[ip] = hits
        return len(hits) >= 8

    @app.route("/login", methods=["GET", "POST"])
    def login():
        nxt = request.args.get("next") or "/"
        if not nxt.startswith("/") or nxt.startswith("//"):
            nxt = "/"
        if not _users.has_users(dbc()):
            return redirect(nxt)
        err = ""
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "?").split(",")[0].strip()
        if request.method == "POST":
            if _throttled(ip):
                return layout("Слишком много попыток", '<section style="max-width:380px;margin:8vh auto 0">'
                              '<h2 style="margin:0 0 8px">Слишком много попыток</h2>'
                              '<p class="dim" style="margin:0">Повторите через 10 минут.</p></section>', "", cfg), 429
            u = request.form.get("user", "")
            p = request.form.get("password", "")
            nxt = request.form.get("next") or "/"
            if not nxt.startswith("/") or nxt.startswith("//"):
                nxt = "/"
            row = _users.authenticate(dbc(), u.strip(), p.strip())
            if row:
                resp = redirect(nxt)
                resp.set_cookie("bs_session", f"{row['name']}|{_users.token_for(row)}", max_age=34560000,
                                httponly=True, samesite="Lax",
                                secure=request.headers.get("X-Forwarded-Proto", request.scheme) == "https")
                return resp
            err = "Неверный логин или пароль."
            _fails.setdefault(ip, []).append(__import__("time").time())
        body = f"""
<section style="max-width:380px;margin:8vh auto 0">
  <h2 style="margin:0 0 4px">Вход в библиотеку</h2>
  <p class="dim" style="margin:0 0 18px">Логин и пароль задаются в настройках сервера.</p>
  {f'<div class="err">{_esc(err)}</div>' if err else ''}
  <form method="post" action="/login">
    <input type="hidden" name="next" value="{_esc(nxt)}">
    <label class="field"><span>Логин</span>
      <input type="text" name="user" autocomplete="username" autocapitalize="none" required></label>
    <label class="field"><span>Пароль</span>
      <input type="password" name="password" autocomplete="current-password" required></label>
    <div class="actions"><button class="btn" type="submit">Войти</button></div>
  </form>
</section>"""
        return layout("Вход", body, "", cfg)

    def book_row(bid: int) -> dict:
        row = dbc().execute("SELECT * FROM books WHERE id=?", (bid,)).fetchone()
        if row is None:
            abort(404)
        return _d(row)

    def recent(limit: int = 40) -> list:
        return dbc().execute(
            "SELECT id,title,authors,cover FROM books ORDER BY indexed_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    # ---------- страницы ----------

    @app.get("/")
    def index():
        st = db.stats(dbc())
        rows = recent(60)
        body = f"""
<div class="hero">
  <h1>Библиотека</h1>
  <p>{tr('{n} книг · {c} с обложками · {f} фрагментов текста', n=st['books'], c=st['with_cover'], f=_num(st['chunks']))}</p>
</div>
<form class="q" action="/search" method="get">
  <div class="field">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
    <input type="search" name="q" placeholder="Название, автор или текст…" autofocus>
  </div>
  <button class="btn" type="submit">Найти</button>
</form>
<h2>Недавно добавленные</h2>
{_cards(rows)}
"""
        return layout("Библиотека", body, "/", cfg)

    @app.get("/search")
    def do_search():
        pp = int(getattr(cfg.ui, "per_page", PAGE) or PAGE)
        q = (request.args.get("q") or "").strip()
        page = max(1, int(request.args.get("page") or 1))
        flt = {
            "author": request.args.get("author") or "",
            "fmt": request.args.get("fmt") or "",
            "series": request.args.get("series") or "",
        }
        if not q:
            return redirect(url_for("index"))
        res = search.search(dbc(), q, limit=pp, offset=(page - 1) * pp, **flt)
        total = res.get("total", 0)
        nav = ""
        if total > pp:
            parts = []
            if page > 1:
                parts.append(f'<a href="?q={quote(q)}&page={page-1}">← Назад</a>')
            parts.append(f'<span class="dim small">{page} из {-(-total // pp)}</span>')
            if page * pp < total:
                parts.append(f'<a href="?q={quote(q)}&page={page+1}">Дальше →</a>')
            nav = f'<nav class="pages">{"".join(parts)}</nav>'
        body = f"""
<form class="q" action="/search" method="get">
  <div class="field">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
    <input type="search" name="q" value="{_esc(q)}" autofocus>
  </div>
  <button class="btn" type="submit">Найти</button>
</form>
<p class="dim small">{tr('По запросу «{q}» найдено {n} книг', q=_esc(q), n=total)}</p>
{_cards(res.get("items", []))}
{nav}
"""
        return layout(f"Поиск: {q}", body, "/search", cfg)

    @app.get("/book/<int:bid>")
    def book(bid: int):
        r = book_row(bid)
        files = db.files_of(dbc(), bid)
        src = Path(r["dir"])
        dl = []
        for f in files:
            p = Path(f["path"])
            size = tr("{s} МБ", s=f"{f['size'] / 1048576:.1f}") if f.get("size") else ""
            dl.append(
                f'<a class="chip" href="/download/{f["id"]}">{f["fmt"].upper()}'
                f'<span class="dim small">{size}</span></a>'
            )
        targets = convert.targets(r["formats"] or "")
        opts = "".join(
            f'<option value="{t}"{" selected" if not i else ""}>{t.upper()}</option>'
            for i, t in enumerate(targets)
        )
        meta_bits = []
        for k, label in (("series", "Серия"), ("year", "Год"), ("lang", "Язык"),
                         ("publisher", "Издатель"), ("isbn", "ISBN")):
            if r.get(k):
                v = f'{r[k]} №{r["series_num"]}' if k == "series" and r.get("series_num") else r[k]
                meta_bits.append(f'<span class="chip">{label}: {_esc(v)}</span>')
        note = ""
        if not targets:
            note = '<div class="note">' + tr("Для этой книги нет формата, из которого я умею конвертировать. Доступно только скачивание.") + '</div>'
        body = f"""
<div class="book">
  <div class="cover"><img src="{_cover_url(r)}" alt=""></div>
  <div>
    <h1>{_esc(r['title'] or 'Без названия')}</h1>
    <p class="dim" style="margin:0 0 6px">{_esc(r['authors'] or 'автор неизвестен')}</p>
    <div class="chips">{''.join(meta_bits)}</div>
    <h2 style="margin-top:22px">Файлы</h2>
    <div class="chips">{''.join(dl) or '<span class="dim small">файлов нет</span>'}</div>
    <hr>
    <h2>Конвертировать</h2>
    {note}
    <form method="post" action="/book/{bid}/convert" style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
      <select name="fmt" style="max-width:170px">{opts}</select>
      <button class="btn" type="submit" {"disabled" if not targets else ""}>Скачать в этом формате</button>
      <span class="dim small">из {_esc((r['formats'] or '').upper() or '—')}</span>
    </form>
    <hr>
    <h2>Отправить по почте</h2>
    <form method="post" action="/mail">
      <input type="hidden" name="book_id" value="{bid}">
      <div class="row">
        <label class="f"><span>Кому</span><input type="email" name="to" placeholder="reader@kindle.com" required></label>
        <label class="f"><span>Формат</span><select name="fmt"><option value="auto">как есть / ближайший</option>{opts}</select></label>
      </div>
      <button class="btn ghost" type="submit">Отправить</button>
      <span class="dim small">{'SMTP настроен' if cfg.smtp.configured else 'SMTP не настроен — /settings'}</span>
    </form>
    <hr>
    <p class="small dim">Каталог: <span class="mono">{_esc(src.name)}</span></p>
    <p class="small">{_esc((r.get('annotation') or '')[:900])}</p>
  </div>
</div>
"""
        return layout(r["title"] or "Книга", body, "/", cfg)

    @app.get("/cover/<path:name>")
    def cover(name: str):
        root = Path(cfg.paths.covers).resolve()
        p = (root / name).resolve()
        if root not in p.parents or not p.is_file():
            abort(404)
        return send_file(p, max_age=86400 * 7)

    @app.get("/download/<int:fid>")
    def download(fid: int):
        row = dbc().execute("SELECT path, fmt FROM files WHERE id=?", (fid,)).fetchone()
        if row is None:
            abort(404)
        p = Path(row["path"])
        if not p.exists():
            abort(404)
        return send_file(p, as_attachment=True, download_name=p.name)

    @app.post("/book/<int:bid>/convert")
    def do_convert(bid: int):
        r = book_row(bid)
        fmt = (request.form.get("fmt") or request.args.get("fmt") or "").lower().strip().lstrip(".")
        if not fmt:
            return layout("Ошибка конвертации",
                          _flash("не выбран формат", "err") + '<p><a class="btn ghost" href="/book/%d">Назад</a></p>' % bid,
                          "/", cfg), 400
        try:
            out = convert.convert_book(r, fmt, cache_dir=Path(cfg.paths.cache))
        except convert.ConvertError as e:
            return layout("Ошибка конвертации",
                          _flash(str(e), "err") + '<p><a class="btn ghost" href="/book/%d">Назад</a></p>' % bid,
                          "/", cfg), 400
        resp = send_file(out, as_attachment=False, download_name=out.name)
        stem = _ascii_name(Path(out.name).stem)
        resp.headers["Content-Disposition"] = (
            'attachment; filename="%s%s"; filename*=UTF-8\'\'%s'
            % (stem, out.suffix, quote(out.name, safe=""))
        )
        resp.headers["Content-Type"] = _MIME.get(out.suffix.lstrip("."), "application/octet-stream")
        return resp

    @app.get("/health")
    def health():
        from . import __version__
        try:
            n = dbc().execute("SELECT count(*) FROM books").fetchone()[0]
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "service": "booksvc", "version": __version__,
                    "error": str(e)}, 500
        return {"ok": True, "service": "booksvc", "version": __version__, "books": n}

    @app.get("/manifest.webmanifest")
    def manifest():
        ui = _ui(cfg)
        lang = i18n.get_language()
        name = (ui.title if ui else "Книга онлайн")
        short = (ui.short_name if ui else "Книги")
        accent = (ui.accent if ui else "#0a84ff")
        body = {
            "name": name,
            "short_name": short,
            "description": tr("Домашняя библиотека: поиск, чтение, отправка на читалку"),
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "display_override": ["standalone", "minimal-ui"],
            "orientation": "any",
            "background_color": "#0a0a0c",
            "theme_color": accent,
            "lang": i18n.LANG_TAG.get(i18n.get_language(), "ru"),
            "dir": "ltr",
            "categories": ["books", "education", "productivity"],
            "icons": [
                {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                {"src": "/static/icons/icon-256.png", "sizes": "256x256", "type": "image/png", "purpose": "any"},
                {"src": "/static/icons/icon-384.png", "sizes": "384x384", "type": "image/png", "purpose": "any"},
                {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                {"src": "/static/icons/icon-maskable-512.png", "sizes": "512x512",
                 "type": "image/png", "purpose": "maskable"},
            ],
            "shortcuts": [
                {"name": tr("Поиск"), "url": "/search"},
                {"name": tr("Почта"), "url": "/mail"},
                {"name": tr("Настройки"), "url": "/settings"},
            ],
        }
        return Response(json.dumps(body, ensure_ascii=False), 200,
                        {"Content-Type": "application/manifest+json; charset=utf-8",
                         "Cache-Control": "public, max-age=3600"})

    @app.get("/sw.js")
    def service_worker():
        from . import __version__
        return Response(_SW % {"ver": __version__}, 200,
                        {"Content-Type": "application/javascript; charset=utf-8",
                         "Cache-Control": "no-cache",
                         "Service-Worker-Allowed": "/"})

    @app.get("/offline")
    def offline():
        body = f"""
<div class="hero"><h1>Нет сети</h1>
<p>Сервис недоступен. Проверьте, что телефон или компьютер в той же сети, что и библиотека.</p></div>
<p><a class="btn ghost" href="/">Попробовать снова</a></p>
"""
        return layout("Нет сети", body, "", cfg)

    from .pages import register
    register(app, cfg, dbc, layout, _esc, _flash, book_row, PAGE)

    from . import api as apimod, opds as opdsmod

    def check_auth():
        if auth_ok():
            return None
        return Response("нужна авторизация", 401,
                        {"WWW-Authenticate": 'Basic realm="booksvc"'})

    app.register_blueprint(opdsmod.create_blueprint(cfg, dbc(), check_auth))
    app.register_blueprint(apimod.create_blueprint(cfg, dbc()))

    @app.post("/mcp")
    def mcp_http():
        """MCP поверх HTTP (JSON-RPC 2.0), один запрос — один вызов."""
        if not auth_ok():
            return Response("нужна авторизация", 401,
                            {"WWW-Authenticate": 'Basic realm="booksvc"'})
        from . import mcp as mcpmod
        payload = request.get_json(force=True, silent=True)
        if not isinstance(payload, dict):
            return Response(json.dumps({"jsonrpc": "2.0", "id": None,
                                        "error": {"code": -32700,
                                                  "message": "нужен JSON-объект"}}),
                            400, {"Content-Type": "application/json"})
        mcpmod.configure(base=request.host_url,
                         user=cfg.server.user or "", password=cfg.server.password or "")
        try:
            res = mcpmod.handle(payload)
        finally:
            mcpmod.reset()
        if res is None:
            return Response("", 202)
        return Response(json.dumps(res, ensure_ascii=False),
                        200, {"Content-Type": "application/json"})

    return app


_MIME = {
    "epub": "application/epub+zip",
    "kepub": "application/epub+zip",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "fb2": "application/x-fictionbook+xml",
    "html": "text/html; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
}


_ASCII = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def _ascii_name(name: str) -> str:
    """Латинский запасной вариант имени файла (для старых клиентов)."""
    out = []
    for ch in name:
        low = ch.lower()
        if low in _ASCII:
            rep = _ASCII[low]
            out.append(rep.upper() if ch.isupper() and rep else rep)
        elif ch.isalnum() and ch.isascii():
            out.append(ch)
        elif ch in " -_":
            out.append(ch)
        else:
            out.append("_")
    res = "".join(out).strip(" ._") or "book"
    return res


def _num(n) -> str:
    try:
        return f"{int(n):,}".replace(",", " ")
    except Exception:
        return str(n)


def serve(cfg, host: str | None = None, port: int | None = None) -> None:
    """Продакшн-запуск через waitress; при его отсутствии — встроенный сервер."""
    import logging

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    app = create_app(cfg)
    hosts = [host] if host else list(cfg.server.hosts or ["127.0.0.1"])
    hosts = [h for h in hosts if h]
    if not hosts:
        hosts = ["127.0.0.1"]
    host = hosts[0]
    port = int(port or cfg.server.port)
    try:
        from waitress import serve as ws

        level = logging.INFO
        logging.getLogger("waitress").setLevel(level)
        # за обратным прокси waitress по умолчанию вырезает X-Forwarded-*.
        # Доверяем ровно одному адресу: waitress не разбирает список через запятую,
        # поэтому прокси на той же машине = адрес, на котором слушает сервис.
        trusted = os.environ.get("BOOKSVC_TRUSTED_PROXY") or (
            "127.0.0.1" if host in ("0.0.0.0", "127.0.0.1") else host)
        listen = [f"{h}:{port}" for h in hosts]
        bind = dict(app=app, threads=16, ident="booksvc",
                    trusted_proxy=trusted, trusted_proxy_count=1,
                    trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto", "x-forwarded-host"},
                    clear_untrusted_proxy_headers=True)
        if len(listen) > 1:
            ws(listen=listen, **bind)
            return
        ws(host=host, port=port, **bind)
    except ImportError:
        app.run(host=host, port=port, threaded=True)
