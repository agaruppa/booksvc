"""Страницы настроек и почты: форма пишет в config.toml атомарно."""
from __future__ import annotations

import json as _json
import platform
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

from flask import redirect, request, url_for

from . import __version__, mail
from .config import DEFAULT_FORMATS, save_sections, save_smtp
from .i18n import get_language, tr
from .mcp import TOOLS as MCP_TOOLS

COPY_JS = """
(function(){
  document.querySelectorAll('.panel pre.code').forEach(function(pre){
    var wrap=document.createElement('div'); wrap.className='codewrap';
    pre.parentNode.insertBefore(wrap,pre); wrap.appendChild(pre);
    var L=(window.BS_COPY||{}); var b=document.createElement('button'); b.type='button'; b.className='copybtn'; b.textContent=L.copy||'Copy';
    b.addEventListener('click', function(){
      var tx=pre.innerText;
      var ok=false;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(tx).then(function(){}, function(){});
        ok=true;
      }
      if (!ok) {
        var ta=document.createElement('textarea'); ta.value=tx; ta.style.position='fixed';
        ta.style.opacity='0'; document.body.appendChild(ta); ta.select();
        try { ok=document.execCommand('copy'); } catch(e) { ok=false; }
        document.body.removeChild(ta);
      }
      b.textContent = ok ? (L.done||'Copied') : (L.manual||'Select manually');
      setTimeout(function(){ b.textContent=L.copy||'Copy'; }, 1600);
    });
    wrap.appendChild(b);
  });
})();
"""

PRESETS = {
    "custom": ("Свои настройки", "", 587, "starttls"),
    "gmail": ("Gmail", "smtp.gmail.com", 587, "starttls"),
    "yandex": ("Яндекс", "smtp.yandex.ru", 465, "ssl"),
    "mailru": ("Mail.ru", "smtp.mail.ru", 465, "ssl"),
    "outlook": ("Outlook", "smtp-mail.outlook.com", 587, "starttls"),
    "icloud": ("iCloud", "smtp.mail.me.com", 587, "starttls"),
}


def register(app, cfg, dbc, layout, esc, flash, book_row, PAGE):
    def journal_conn():
        import sqlite3

        conn = sqlite3.connect(cfg.paths.journal)
        conn.row_factory = sqlite3.Row
        conn.execute("""CREATE TABLE IF NOT EXISTS mail (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, book_id INTEGER, fmt TEXT,
            to_addr TEXT, subject TEXT, size INTEGER, ok INTEGER, error TEXT, note TEXT)""")
        conn.commit()
        return conn

    # ---------- почта ----------

    @app.get("/mail")
    def mail_page():
        from .search import search
        from flask import request as _rq
        q = (_rq.args.get("q") or "").strip()
        sel_id = (_rq.args.get("book") or "").strip()
        if sel_id and not sel_id.isdigit():
            sel_id = ""
        sel_title, pick = "", ""
        conn = dbc()
        if q:
            hits = search(conn, q, limit=8)["items"]
            if hits:
                items = "".join(
                    f'<a class="pickrow" href="/mail?book={h["id"]}">'
                    f'<span>{esc(h["title"] or "без названия")}</span>'
                    f'<span class="dim small">{esc(h["authors"] or "")}</span></a>'
                    for h in hits)
                pick = f'<div class="picks">{items}</div>'
            else:
                pick = '<div class="note" style="margin:12px 0 0">Ничего не найдено.</div>'
        if sel_id:
            row = conn.execute("SELECT id, title, authors FROM books WHERE id=?", (sel_id,)).fetchone()
            if row:
                sel_title = row["title"] or ""
        rows = journal_conn().execute(
            "SELECT * FROM mail ORDER BY id DESC LIMIT 50").fetchall()
        rows_html = []
        for r in rows:
            ts = time.strftime("%d.%m %H:%M", time.localtime(r["ts_epoch"])) if "ts_epoch" in r.keys() else (r["ts"] or "")[:16]
            state = ('<span class="tag good">отправлено</span>' if r["ok"]
                     else f'<span class="tag bad">{esc((r["error"] or "ошибка")[:70])}</span>')
            title = tr("книга #{i}", i=r["book_id"]) if r["book_id"] else (r["subject"] or tr("письмо"))
            rows_html.append(f'<tr><td class="mono small">{esc(ts)}</td><td>{esc(title)}</td>'
                      f'<td class="mono small">{esc(r["to_addr"] or "")}</td>'
                      f'<td class="mono small">{(r["fmt"] or "").upper()}</td><td>{state}</td></tr>')
        sm = cfg.smtp
        state_box = (
            f'<div class="note ok">{tr("SMTP настроен")}: {esc(sm.host)}:{sm.port} · {tr("отправитель")} {esc(sm.sender or sm.user)}</div>'
            if sm.configured else
            f'<div class="note">{tr("SMTP не настроен.")} {tr("Заполните данные на странице")} <a href="/settings">{tr("Настройки")}</a>.</div>'
        )
        body = f"""
<h1>Почта</h1>
{state_box}
<div class="card">
  <form action="/mail" method="get" style="display:flex;gap:8px">
    <label class="f" style="flex:1;margin:0"><span>Книга</span>
      <input type="search" name="q" value="{esc(q)}" placeholder="Название или автор…"></label>
    <button class="btn ghost" type="submit" style="align-self:flex-end;margin-bottom:14px">Найти</button>
  </form>
  {pick}
</div>
<form method="post" action="/mail" class="card">
  <div class="row">
    <label class="f"><span>Кому</span>
      <input type="email" name="to" placeholder="reader@kindle.com" required></label>
    <label class="f"><span>Книга</span>
      <input type="text" name="book_title" value="{esc(sel_title)}" placeholder="найдите книгу выше" {'' if sel_id else 'readonly'}></label>
    <input type="hidden" name="book_id" value="{sel_id or ''}">
  </div>
  <div class="row">
    <label class="f"><span>Формат</span>
      <select name="fmt"><option value="auto">как есть / ближайший</option>
        <option value="epub">EPUB</option><option value="kepub">KEPUB</option>
        <option value="html">HTML</option><option value="txt">TXT</option>
        <option value="md">MD</option><option value="docx">DOCX</option>
        <option value="pdf">PDF</option></select></label>
    <label class="f"><span>Тема (необязательно)</span>
      <input type="text" name="subject" placeholder="пусто — название книги"></label>
  </div>
  <button class="btn" type="submit">Отправить</button>
</form>
<h2>Журнал</h2>
<div class="card tight">
<table class="t"><thead><tr><th>когда</th><th>книга</th><th>кому</th><th>фмт</th><th>состояние</th></tr></thead>
<tbody>{''.join(rows_html) or '<tr><td colspan="5" class="dim small">пока пусто</td></tr>'}</tbody></table>
</div>
"""
        return layout("Почта", body, "/mail", cfg)

    @app.post("/mail")
    def mail_send():
        to = (request.form.get("to") or "").strip()
        fmt = (request.form.get("fmt") or "auto").lower()
        subject = (request.form.get("subject") or "").strip()
        bid = request.form.get("book_id") or request.args.get("book_id")
        if not to:
            return layout("Почта", flash("Адрес получателя пуст", "err")
                          + '<p><a class="btn ghost" href="/mail">Назад</a></p>', "/mail", cfg), 400
        if not cfg.smtp.configured:
            return layout("Почта", flash("SMTP не настроен: заполните Настройки", "err")
                          + '<p><a class="btn ghost" href="/settings">Настройки</a></p>', "/mail", cfg), 400

        book, attach, link = None, None, ""
        if bid:
            try:
                book = book_row(int(bid))
            except Exception:
                return layout("Почта", flash(f"Книга #{bid} не найдена", "err")
                              + '<p><a class="btn ghost" href="/mail">Назад</a></p>', "/mail", cfg), 404
            from . import convert

            target = fmt if fmt != "auto" else (
                "epub" if "epub" not in (book.get("formats") or "") else "kepub")
            try:
                attach = convert.convert_book(book, target, cache_dir=Path(cfg.paths.cache))
            except Exception as e:  # noqa: BLE001
                return layout("Почта", flash(f"Конвертация не удалась: {e}", "err")
                              + f'<p><a class="btn ghost" href="/book/{bid}">Назад</a></p>', "/mail", cfg), 400
        if not subject:
            subject = (book or {}).get("title") or "Книга"

        limit = cfg.smtp.max_mb * 1048576
        if attach and attach.stat().st_size > limit:
            link = f"{request.scheme}://{request.host}/download/{bid}"
            note = tr("файл {a} МБ больше лимита {b} МБ — отправлена ссылка", a=attach.stat().st_size // 1048576, b=cfg.smtp.max_mb)
            attach = None
        else:
            note = ""

        ok, info = mail.send(cfg.smtp, to, subject,
                             body=(f"Книга «{subject}» во вложении." if attach
                                   else f"Книга «{subject}». Скачать: {link}" if link
                                   else f"Книга «{subject}»."),
                             attachment=attach, link=link)
        jc = journal_conn()
        jc.execute("INSERT INTO mail (ts,book_id,fmt,to_addr,subject,size,ok,error,note) "
                   "VALUES (?,?,?,?,?,?,?,?,?)",
                   (time.strftime("%Y-%m-%d %H:%M:%S"),
                    int(bid) if bid else None, fmt, to, subject,
                    attach.stat().st_size if attach else 0, 1 if ok else 0,
                    "" if ok else str(info)[:300], note))
        jc.commit()
        html = flash(f"Отправлено на {to}" if ok else f"Не отправлено: {info}", "ok" if ok else "err")
        back = f'/book/{bid}' if bid else "/mail"
        return layout("Почта", html + f'<p><a class="btn ghost" href="{back}">Назад</a> '
                      '<a class="btn ghost" href="/mail">Журнал</a></p>', "/mail", cfg)

    # ---------- настройки ----------

    # ---------- настройки ----------

    TABS = [
        ("library", "Библиотека"),
        ("search", "Поиск"),
        ("mail", "Почта"),
        ("server", "Сервер"),
        ("users", "Пользователи"),
        ("app", "Приложение"),
        ("convert", "Конвертация"),
        ("net", "Сеть"),
        ("mcp", "MCP"),
        ("about", "О сервисе"),
    ]

    def _chip(name, cur, opts):
        out = []
        for value, label in opts:
            on = " on" if str(cur) == str(value) else ""
            out.append(f'<option value="{esc(str(value))}"{" selected" if on else ""}>{esc(label)}</option>')
        return f'<select name="{name}">{"".join(out)}</select>'

    def _select_lang(cur):
        from .i18n import LANGUAGES
        cur = (cur or "").strip()
        out = [f'<option value=""{" selected" if not cur else ""}>{tr("Автоматически (по языку браузера)")}</option>']
        for item in LANGUAGES:
            code, name = (item, item) if isinstance(item, str) else (item[0], item[1])
            out.append(f'<option value="{esc(code)}"{" selected" if code == cur else ""}>{esc(name)}</option>')
        return f'<select name="lang">{"".join(out)}</select>'

    def _tabs_html(active):
        links = "".join(
            f'<a class="tab{" on" if key == active else ""}" href="/settings?tab={key}">{esc(name)}</a>'
            for key, name in TABS
        )
        return f'<div class="tabs">{links}</div>'

    def _saved(tab, text="Сохранено"):
        return redirect(f"/settings?tab={tab}&ok={quote(text, safe='')}")

    def _bad(tab, text):
        return redirect(f"/settings?tab={tab}&err={quote(text, safe='')}")

    def _col(name, label, value, *, typ="text", hint="", placeholder="", width="", browse=False):
        style = f' style="max-width:{width}"' if width else ""
        if isinstance(value, (list, tuple)):
            field = (f'<textarea name="{name}" rows="{max(2, min(6, len(value) + 1))}" '
                     f'placeholder="{esc(placeholder)}" autocomplete="off"{style}>'
                     f'{esc("\n".join(str(v) for v in value))}</textarea>')
        else:
            field = (f'<input type="{typ}" name="{name}" value="{esc(str(value))}" '
                     f'placeholder="{esc(placeholder)}" autocomplete="off"{style}>')
        pick = ""
        if browse:
            pick = (f'<div class="browsewrap"><button type="button" class="btn ghost small" '
                    f'data-browse="{name}" data-multi="{1 if isinstance(value, (list, tuple)) else 0}">'
                    f'Обзор…</button></div>')
        return f"""<label class="field"><span>{esc(label)}</span>
{field}
{pick}
{f'<small class="dim">{hint}</small>' if hint else ''}</label>"""

    def _row(*items):
        return f'<div class="cols">{"".join(items)}</div>'

    def _form(action, body, submit="Сохранить"):
        return f"""<form method="post" action="{action}">{body}
<div class="actions"><button class="btn primary" type="submit">{esc(submit)}</button></div></form>"""

    # ---- вкладки ----

    def _tab_library(cfg):
        p, idx = cfg.paths, cfg.index
        fmts = "".join(
            f'<label class="chk"><input type="checkbox" name="formats" value="{f}"'
            f'{" checked" if f in idx.formats else ""}><span>{f}</span></label>'
            for f in DEFAULT_FORMATS
        )
        body = f"""
<div class="panel">
  <h2 style="margin-top:0">Где лежит библиотека</h2>
  {_col("library", "Каталог библиотеки (основной)", p.library or "", hint="Путь к папке с книгами. Сетевой диск, NAS или синхронизированная облачная папка — просто путь. Файл metadata.db, если он есть в папке, читается один раз при первом индексировании.", placeholder="/Volumes/Books", browse=True)}
  {_col("library_extra", "Дополнительный каталог", p.library_extra or "", hint="Любая папка с книгами — индексируется вторым корнем. Пусто — ~/.booksvc/library-extra.", browse=True)}
  {_col("intake", "Папки приёма (по одной в строке)", list(p.intake or []), hint="Всё, что сюда положить, попадёт в очередь принятия. «Обзор…» дописывает строку.", browse=True)}
</div>
<div class="panel">
  <h2 style="margin-top:0">Что индексировать</h2>
  <div class="chips">{fmts}</div>
  {_row(_col("chunk_size", "Размер куска, символов", idx.chunk_size, typ="number"),
        _col("chunk_overlap", "Перекрытие, символов", idx.chunk_overlap, typ="number"))}
  {_col("cover_sizes", "Размеры обложек, px", ", ".join(f"{w}x{h}" for w, h in (idx.cover_sizes or [])), hint="Через запятую, формат ШИРИНАxВЫСОТА, например 400x600, 200x300.")}
  <p class="dim small">Мельче куски — точнее поиск, крупнее — быстрее индексация.</p>
</div>
<div class="panel">
  <h2 style="margin-top:0">Приём новых книг</h2>
  {_row(_col("stable_seconds", "Ждать неподвижности файла, с", cfg.intake.stable_seconds, typ="number"),
        f'<label class="field"><span>Вложенные папки</span>{_chip("recurse", "1" if cfg.intake.recurse else "0", [("0", "Не обходить"), ("1", "Обходить")])}</label>')}
  <label class="field"><span>Источник после приёма</span>
  {_chip("delete_source", "1" if getattr(cfg.intake, "delete_source", True) else "0", [("1", "Забрать и удалить (перемещение)"), ("0", "Скопировать, оригинал оставить")])}</label>
  <p class="dim small">Пока файл копируется, сервис не трогает его, а ждёт, пока размер перестанет меняться.</p>
  {_col("skip_suffixes", "Не принимать расширения", list(cfg.intake.skip_suffixes or []), hint="Через запятую. Служебные и нечитаемые форматы: .part, .tmp, .crdownload и подобные.")}
</div>
<div class="panel">
  <h2 style="margin-top:0">Счётчики</h2>
  <p class="dim small">Книг в базе: <b>{cfg_stats(cfg)}</b></p>
</div>
"""
        return _form("/settings/library", body)

    def cfg_stats(cfg):
        try:
            import sqlite3
            conn = sqlite3.connect(cfg.paths.db)
            n = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
            conn.close()
            return n
        except Exception:
            return "?"

    def _tab_search(cfg):
        s, em = cfg.search, cfg.embeddings
        body = f"""
<div class="panel">
  <h2 style="margin-top:0">Поиск</h2>
  {_row(_col("limit", "Результатов на страницу", s.limit, typ="number"),
        _col("min_chars", "Минимум символов в запросе", s.min_chars, typ="number"))}
  <label class="field"><span>Словоформы</span>
  {_chip("fuzzy", "1" if s.fuzzy else "0", [("1", "Включены — «мембрана» найдёт «мембраны»"), ("0", "Только точная форма")])}</label>
</div>
<div class="panel">
  <h2 style="margin-top:0">Семантический поиск</h2>
  <label class="field"><span>Режим</span>
  {_chip("semantic", "1" if s.semantic else "0", [("0", "Выключен (только полнотекстовый)"), ("1", "Включён: FTS + эмбеддинги")])}</label>
  {_col("embeddings_url", "Адрес сервера эмбеддингов", em.url, hint="OpenAI-совместимый /v1/embeddings, например http://127.0.0.1:11434/v1/embeddings", placeholder="http://…/v1/embeddings")}
  {_row(_col("embeddings_model", "Модель", em.model),
        _col("embeddings_batch", "Размер пакета", em.batch, typ="number"))}
  <p class="dim small">Сервер эмбеддингов — отдельная программа (Ollama, llama.cpp, любой OpenAI-совместимый API). Сервис книг только обращается к нему по адресу.</p>
  <div class="actions"><button class="btn ghost" type="submit" formaction="/settings/emb/test">Проверить связь</button></div>
</div>
"""
        return _form("/settings/search", body)

    def _tab_server(cfg):
        srv = cfg.server
        body = f"""
<div class="panel">
  <h2 style="margin-top:0">Адрес и доступ</h2>
  {_col("hosts", "Адреса прослушивания", ", ".join(srv.hosts), hint="0.0.0.0 — вся сеть, 127.0.0.1 — только этот компьютер. Несколько адресов через запятую.")}
  {_row(_col("port", "Порт", srv.port, typ="number"),
        _col("user", "Логин", srv.user, hint="Пусто — без пароля."))}
  {_col("password", "Пароль", "", typ="password", hint="Оставьте пустым, чтобы не менять текущий.", placeholder="••••••")}
  <p class="dim small">После смены адреса или порта нужен перезапуск службы.</p>
</div>
"""
        return _form("/settings/server", body)

    def _tab_users(cfg):
        from .users import list_users
        rows = list_users(dbc())
        role_title = {"admin": "Администратор", "user": "Читатель"}
        tr_rows = []
        ask = tr("Удалить пользователя")
        for u in rows:
            name = esc(u["name"])
            role = u["role"]
            sel = "".join(
                f'<option value="{r}"{" selected" if r == role else ""}>{role_title[r]}</option>'
                for r in ("user", "admin")
            )
            tr_rows.append(f"""<tr>
  <td data-label="{tr('Логин')}"><strong>{name}</strong>{' <span class="dim small">(вы)</span>' if u.get("is_self") else ''}</td>
  <td data-label="{tr('Права')}"><form method="post" action="/settings/users/update" class="inline">
      <input type="hidden" name="name" value="{name}">
      <select name="role">{sel}</select>
      <input type="password" name="password" placeholder="{tr('Новый пароль')}" autocomplete="new-password">
      <button class="btn small" type="submit">Применить</button>
    </form></td>
  <td data-label="{tr('Действие')}" class="right"><form method="post" action="/settings/users/delete" class="inline" onsubmit="return confirm('{ask}: {name}?')">
      <input type="hidden" name="name" value="{name}">
      <button class="btn ghost small" type="submit">Удалить</button>
    </form></td>
</tr>""")
        body = f"""
<div class="panel">
  <h2 style="margin-top:0">Пользователи и права</h2>
  <p class="dim small">Администратор видит и меняет все настройки. Читатель — только библиотека, поиск, книга и почта. Логин из вкладки «Сервер» всегда остаётся администратором.</p>
  <div class="tablewrap"><table class="tbl stack">
    <thead><tr><th>Логин</th><th>Права</th><th class="right">Действие</th></tr></thead>
    <tbody>{''.join(tr_rows) or '<tr><td colspan="3" class="dim">Пока только встроенный администратор.</td></tr>'}</tbody>
  </table></div>
</div>

<div class="panel">
  <h2 style="margin-top:0">Добавить пользователя</h2>
  <form method="post" action="/settings/users/add">
    {_row(_col("name", "Логин", "", placeholder="anna"),
          _col("password", "Пароль", "", typ="password", placeholder="не короче 4 символов"),
          f'<label class="field"><span>Права</span>{_chip("role", "user", [("user", "Читатель"), ("admin", "Администратор")])}</label>')}
    <div class="actions"><button class="btn" type="submit">Создать</button></div>
  </form>
</div>
"""
        return body

    def _tab_app(cfg):
        ui = cfg.ui
        body = f"""
<div class="panel">
  <h2 style="margin-top:0">Название и вид</h2>
  {_row(_col("title", "Название приложения", ui.title),
        _col("short_name", "Короткое имя (под иконкой)", ui.short_name, width="180px"))}
  {_row(_col("accent", "Акцентный цвет (HEX)", ui.accent, placeholder="#c8452b", hint="Например #c8452b. Пусто — цвет по умолчанию."),
        f'<label class="field"><span>Тема</span>{_chip("theme", ui.theme, [("auto", "Как в системе"), ("light", "Светлая"), ("dark", "Тёмная")])}</label>',
        _col("per_page", "Книг на страницу", ui.per_page, typ="number"))}
  {_row(f'<label class="field"><span>Язык интерфейса</span>{_select_lang(ui.language)}</label>')}
</div>
<div class="panel">
  <h2 style="margin-top:0">Установка на телефон</h2>
  <p class="dim small">Приложение ставится прямо из браузера — без App Store и Google Play, работает в отдельном окне и открывается с домашнего экрана.</p>
  <div class="cols">
    <div class="note"><b>iPhone / iPad</b><br>Safari → «Поделиться» → <b>На экран «Домой»</b>.</div>
    <div class="note"><b>Android</b><br>Chrome → меню ⋮ → <b>Установить приложение</b> (или «Добавить на главный экран»).</div>
  </div>
  <p class="dim small">Файл манифеста: <a href="/manifest.webmanifest" target="_blank">/manifest.webmanifest</a> · офлайн-страница: <a href="/offline">/offline</a></p>
</div>
"""
        return _form("/settings/app", body)

    def _tab_convert(cfg):
        cv = cfg.convert
        body = f"""
<div class="panel">
  <h2 style="margin-top:0">Конвертация</h2>
  {_row(_col("cache_ttl_days", "Хранить результат, дней", cv.cache_ttl_days, typ="number"),
        _col("cache_max_mb", "Предел кэша, МБ", cv.cache_max_mb, typ="number"))}
  <div class="note"><b>Встроенный, локальный, без интернета</b><br>
  Книги конвертируются на этом же компьютере собственным кодом сервиса. Ничего никуда не отправляется, онлайн-сервисы и аккаунты не нужны.</div>
  {_col("ebook_convert", "Внешний конвертер mobi/azw3", cv.ebook_convert or "", hint="Необязательно. Если программа есть, включится mobi/azw3; пусто — только встроенные форматы.")}
  <p class="dim small">Встроенно поддерживается: fb2, epub → epub, kepub, html, txt, md, docx, pdf. PDF получается с кириллицей (встроенный шрифт DejaVu, ISO A5).</p>
</div>
"""
        return _form("/settings/convert", body)

    def _tab_net(cfg):
        n = cfg.network
        body = f"""
<div class="panel">
  <h2 style="margin-top:0">Метаданные из сети</h2>
  <label class="field"><span>Open Library</span>
  {_chip("openlibrary", "1" if n.openlibrary else "0", [("1", "Включено"), ("0", "Выключено")])}</label>
  <label class="field"><span>Google Books</span>
  {_chip("googlebooks", "1" if n.googlebooks else "0", [("1", "Включено"), ("0", "Выключено")])}</label>
  {_col("timeout", "Таймаут запроса, с", n.timeout, typ="number")}
  <p class="dim small">Сеть нужна только для уточнения названий, авторов и обложек. Индексация работает и без неё.</p>
</div>
"""
        return _form("/settings/net", body)

    def _tab_mail(cfg):
        sm = cfg.smtp
        preset = "custom"
        for key, (label, host, port, sec) in PRESETS.items():
            if key != "plain" and sm.host == host and int(sm.port) == int(port):
                preset = key
        opts = "".join(
            f'<option value="{k}"{" selected" if k == preset else ""}>{esc(v[0])}</option>'
            for k, v in PRESETS.items()
        )
        body = f"""
<div class="panel">
  <h2 style="margin-top:0">Отправка книг на читалку</h2>
  <label class="field"><span>Быстрая настройка</span><select name="preset" id="preset">{opts}</select></label>
  {_row(_col("host", "SMTP-сервер", sm.host, placeholder="smtp.gmail.com"),
        _col("port", "Порт", sm.port, typ="number"))}
  <label class="field"><span>Защита</span>
  {_chip("security", sm.mode, [("starttls", "STARTTLS (587)"), ("ssl", "SSL/TLS (465)"), ("plain", "Без шифрования")])}</label>
  {_row(_col("user", "Логин (он же адрес)", sm.user, placeholder="me@example.com"),
        _col("password", "Пароль приложения", "", typ="password", placeholder="••••••"))}
  {_col("sender", "От кого", sm.sender, placeholder="оставьте пустым — как логин")}
  {_row(_col("sender_name", "Имя отправителя", sm.sender_name, placeholder="Книги"),
        _col("max_mb", "Предел вложения, МБ", sm.max_mb, typ="number"),
        _col("timeout", "Таймаут, с", sm.timeout, typ="number"))}
  <p class="dim small">Gmail и Яндекс требуют «пароль приложения», а не обычный пароль от аккаунта.</p>
  <div class="actions"><button class="btn ghost" type="submit" formaction="/settings/test">Отправить проверочное письмо</button></div>
  {_col("to", "Кому отправить проверку", sm.sender or sm.user, placeholder="me@example.com")}
</div>
"""
        return _form("/settings/mail", body)


    def _block(lines):
        """Компактный JSON: короткие пары в одну строку, отступ 2 пробела на уровень."""
        out = ["{"]
        for text, depth in lines:
            out.append("  " * (depth + 1) + text)
        out.append("}")
        return "\n".join(out)

    def _soft(text):
        """Мягкие переносы после слэшей, чтобы длинные пути не рвали слово."""
        return re.sub(r"/(?=[^\s<])", "/<wbr>", text)

    def _tab_mcp(cfg):
        port = cfg.server.port or 8095
        local_url = f"http://127.0.0.1:{port}"
        try:
            base = request.host_url.rstrip("/")
        except Exception:
            base = ""
        remote_url = base + "/mcp"
        py = sys.executable or "python3"
        stdio_json = _block([
            ('"mcpServers": {', 0),
            ('"booksvc": {', 1),
            ('"command": ' + _json.dumps(py, ensure_ascii=False) + ',', 2),
            ('"args": ["-m", "booksvc.mcp"],', 2),
            ('"env": {"BOOKSVC_URL": ' + _json.dumps(local_url, ensure_ascii=False)
             + ', "BOOKSVC_USER": ' + _json.dumps(tr("логин"), ensure_ascii=False)
             + ', "BOOKSVC_PASS": ' + _json.dumps(tr("пароль"), ensure_ascii=False) + '}', 2),
            ('}', 1),
            ('}', 0),
        ])
        http_json = _block([
            ('"mcpServers": {', 0),
            ('"booksvc": {', 1),
            ('"type": "http",', 2),
            ('"url": ' + _json.dumps(remote_url, ensure_ascii=False) + ',', 2),
            ('"headers": {"Authorization": "Basic ' + tr("СТРОКА_ИЗ_ШАГА_2") + '"}', 2),
            ('}', 1),
            ('}', 0),
        ])

        changes = {"books_reindex", "books_intake_scan", "books_download"}
        rows = []
        for name, desc, _params, _req, _fn in MCP_TOOLS:
            short = " ".join(str(desc).split())
            for stop in (". ", " — "):
                if stop in short:
                    short = short.split(stop)[0]
            if len(short) > 90:
                short = short[:87].rstrip(" .,;:—-") + "…"
            mark = (' <span class="tag bad">меняет</span>' if name in changes
                    else "")
            rows.append(
                f'<div class="cmd"><div class="hd"><code>{esc(name)}</code>{mark}</div>'
                f'<div class="dim">{esc(short)}</div></div>'
            )

        body = f"""
<div class="panel">
  <h2>Подключение ИИ-клиента</h2>
  <p class="dim small">Программа-помощник на вашем компьютере (Claude Desktop, Cursor и подобные)
  видит библиотеку так же, как вы в браузере: найти книгу, посмотреть карточку, скачать файл.
  Настраивается один раз — вставкой блока ниже. Сервер уже работает, запускать ничего не нужно
  и наружу он ничего не отправляет: только отвечает тому, кого вы сами подключили.</p>
</div>

<div class="panel">
  <h3>Шаг 1. Выберите, где живёт клиент</h3>
  <p class="dim small"><strong>Клиент на этом же компьютере</strong> — обычный случай.
  Он сам запускает прослойку, сеть и пароли не нужны.</p>
  <pre class="code">{_soft(esc(stdio_json))}</pre>
  <details class="panel2">
    <summary>Клиент на другом устройстве или в облаке</summary>
    <p class="dim small">Соединение по сети. Нужен логин приложения с правами администратора.</p>
    <pre class="code">{_soft(esc(http_json))}</pre>
    <p class="dim small">Строку для заголовка <code>Authorization</code> считают так (macOS и Linux):</p>
    <pre class="code">{tr("printf 'логин:пароль' | base64")}</pre>
    <p class="dim small">Подставьте вместо <code>логин:пароль</code> свои данные — получится строка вида
    <code>amFydXBwYTpBbGV4</code>, её и впишите после слова <code>Basic</code>.</p>
  </details>
</div>

<div class="panel">
  <h3>Шаг 2. Вставьте блок в файл клиента</h3>
  <div class="cmdlist">
    <div class="cmd"><div class="hd"><strong>Claude Desktop</strong></div>
      <div class="dim"><code class="path">~/Library/<wbr>Application Support/<wbr>Claude/<wbr>claude_desktop_config.json</code></div></div>
    <div class="cmd"><div class="hd"><strong>Claude Desktop на Windows</strong></div>
      <div class="dim"><code class="path">%APPDATA%\\<wbr>Claude\\<wbr>claude_desktop_config.json</code></div></div>
    <div class="cmd"><div class="hd"><strong>Cursor</strong></div>
      <div class="dim"><code class="path">.cursor/mcp.json</code> в папке проекта</div></div>
  </div>
  <p class="dim small">После вставки перезапустите клиент. Если в файле уже есть ключ
  <code>mcpServers</code>, добавьте внутрь него только значение <code>booksvc</code>, а не второй
  такой же блок целиком.</p>
</div>

<div class="panel">
  <h3>Шаг 3. Проверьте, что сервер отвечает</h3>
  <p class="dim small">Проверка запускает прослойку так же, как её запустит клиент, и запрашивает
  список команд. Настройки клиента при этом не нужны.</p>
  <form method="post" action="/settings/mcp/test">
    <label class="field"><span>Логин приложения</span>
      <input type="text" name="user" autocomplete="username" placeholder="как вы входите в Books"></label>
    <label class="field"><span>Пароль</span>
      <input type="password" name="password" autocomplete="current-password"></label>
    <p class="dim small">Нужны те же данные, что и в блоке подключения: проверка идёт от имени
    обычного пользователя, пароль нигде не сохраняется.</p>
    <div class="actions"><button class="btn" type="submit">Проверить подключение</button></div>
  </form>
</div>

<div class="panel">
  <h3>Что умеет</h3>
  <p class="dim small">Полный список — <strong>{len(MCP_TOOLS)}</strong> команд. «Меняет» — такие
  затрагивают библиотеку: переиндексация, приём папки, скачивание файла.</p>
  <div class="cmdlist">{''.join(rows)}</div>
</div>
<script>window.BS_COPY = {_json.dumps({"copy": tr("Копировать"), "done": tr("Скопировано"), "manual": tr("Выделите вручную")}, ensure_ascii=False)};</script>
<script>{COPY_JS}</script>
"""
        return body

    def _tab_about(cfg):
        note = ""
        try:
            from . import doctor
            res = doctor.run(cfg)
            rows = "".join(
                f'<tr><td>{esc(name)}</td>'
                f'<td>{"<b>ок</b>" if c.get("ok") else "нет"}</td>'
                f'<td class="dim small">{esc(c.get("detail", ""))}</td></tr>'
                for name, c in (res.get("checks") or {}).items()
            )
            checks = f'<table class="tbl"><tr><th>Проверка</th><th>Итог</th><th>Подробности</th></tr>{rows}</table>'
            note = f'<p class="dim small">{esc(str(res.get("summary", "")))}</p>'
        except Exception as exc:  # noqa: BLE001
            checks = f'<div class="note err">Проверка не запустилась: {esc(str(exc))}</div>'
        body = f"""
<div class="panel">
  <h2 style="margin-top:0">О сервисе</h2>
  <p class="dim small">Версия {__version__} · Python {esc(platform.python_version())} · {esc(platform.system())}</p>
  <table class="tbl">
    <tr><th>Состояние</th><td><code>{esc(str(cfg.paths.state))}</code></td></tr>
    <tr><th>База</th><td><code>{esc(str(cfg.paths.db))}</code></td></tr>
    <tr><th>Конфиг</th><td><code>{esc(str(cfg.paths.config or ''))}</code></td></tr>
    <tr><th>Журнал</th><td><code>{esc(str(cfg.paths.journal))}</code></td></tr>
  </table>
</div>
<div class="panel">
  <h2 style="margin-top:0">Самопроверка</h2>
  {note}{checks}
</div>
"""
        return body

    def _render(tab, ok="", err=""):
        builders = {
            "library": _tab_library, "search": _tab_search, "mail": _tab_mail,
            "server": _tab_server, "app": _tab_app, "convert": _tab_convert,
            "users": _tab_users,
            "net": _tab_net, "mcp": _tab_mcp, "about": _tab_about,
        }
        if tab not in builders:
            tab = "library"
        msg = ""
        if ok:
            msg = f'<div class="note ok">{esc(ok)}</div>'
        elif err:
            msg = f'<div class="note err">{esc(err)}</div>'
        body = f'<div class="hero"><h1>Настройки</h1></div>{_tabs_html(tab)}{msg}{builders[tab](cfg)}'
        return layout("Настройки", body, "/settings", cfg)
    @app.get("/settings")
    def settings_get():
        return _render(
            (request.args.get("tab") or "library").strip(),
            ok=(request.args.get("ok") or "").strip(),
            err=(request.args.get("err") or "").strip(),
        )

    def _form_bool(name, default=True):
        v = (request.form.get(name) or "").strip()
        if not v:
            return default
        return v in ("1", "on", "true", "yes")

    def _form_int(name, default):
        try:
            return int((request.form.get(name) or "").strip())
        except ValueError:
            return default

    def _form_list(name, default, cast=str):
        raw = (request.form.get(name) or "").strip()
        if not raw:
            return list(default or [])
        out = []
        for part in re.split(r"[,;\s]+", raw):
            part = part.strip()
            if not part:
                continue
            try:
                out.append(cast(part))
            except (TypeError, ValueError):
                continue
        return out or list(default or [])

    def _form_sizes(name, default):
        raw = (request.form.get(name) or "").strip()
        if not raw:
            return list(default or [])
        out = []
        for part in re.split(r"[,;\s]+", raw):
            m = re.fullmatch(r"(\d{1,4})\s*[xх*]\s*(\d{1,4})", part.strip().lower())
            if m:
                out.append((int(m.group(1)), int(m.group(2))))
        return out or list(default or [])

    def _save(section_name, sections, ok_msg, top=None):
        try:
            save_sections(cfg, sections, top)
        except Exception as exc:  # noqa: BLE001
            return _bad(section_name, f"Не сохранено: {exc}")
        return _saved(section_name, ok_msg)

    @app.post("/settings/library")
    def settings_library():
        lib = (request.form.get("library") or request.form.get("calibre_library") or "").strip()  # второе — старое имя поля
        extra = (request.form.get("library_extra") or "").strip()
        intake_raw = (request.form.get("intake") or "").strip()
        intake = [x.strip() for x in intake_raw.splitlines() if x.strip()]
        fmts = request.form.getlist("formats") or list(cfg.index.formats)
        fmts = [x for chunk in fmts
                for x in str(chunk).replace(";", ",").split(",") if x.strip()]
        paths = {"library": lib, "library_extra": extra, "intake": intake}
        index = {
            "formats": [f.lower().lstrip(".") for f in fmts],
            "chunk_size": _form_int("chunk_size", cfg.index.chunk_size),
            "chunk_overlap": _form_int("chunk_overlap", cfg.index.chunk_overlap),
            "cover_sizes": _form_sizes("cover_sizes", cfg.index.cover_sizes),
        }
        intake_opts = {
            "stable_seconds": _form_int("stable_seconds", cfg.intake.stable_seconds),
            "recurse": _form_bool("recurse", cfg.intake.recurse),
            "skip_suffixes": _form_list("skip_suffixes", cfg.intake.skip_suffixes, str),
            "delete_source": _form_bool("delete_source", getattr(cfg.intake, "delete_source", True)),
        }
        return _save("library", {"paths": paths, "index": index, "intake": intake_opts}, "Пути и индексация сохранены")

    @app.post("/settings/search")
    def settings_search():
        s, em = cfg.search, cfg.embeddings
        search = {
            "limit": _form_int("limit", s.limit),
            "min_chars": _form_int("min_chars", s.min_chars),
            "fuzzy": _form_bool("fuzzy", s.fuzzy),
            "semantic": _form_bool("semantic", s.semantic),
        }
        emb = {
            "enabled": _form_bool("embeddings_enabled", em.enabled),
            "url": (request.form.get("embeddings_url") or em.url).strip(),
            "model": (request.form.get("embeddings_model") or em.model).strip(),
            "batch": _form_int("embeddings_batch", em.batch),
        }
        return _save("search", {"search": search, "embeddings": emb}, "Поиск сохранён")

    @app.post("/settings/mcp/test")
    def settings_mcp_test():
        """Запускает прослойку так же, как её запустит клиент, и проверяет оба шага."""
        import os

        user = (request.form.get("user") or "").strip()
        password = request.form.get("password") or ""
        if not user:
            return _bad("mcp", tr("Укажите логин приложения — по нему проверяется доступ к данным"))
        port = cfg.server.port or 8095
        base = f"http://127.0.0.1:{port}"
        env = dict(os.environ)
        env.update({
            "BOOKSVC_URL": base,
            "BOOKSVC_USER": user,
            "BOOKSVC_PASS": password,
            "BOOKSVC_LANG": get_language(),
            "PYTHONIOENCODING": "utf-8",
        })
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                        "clientInfo": {"name": "selftest", "version": __version__}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "books_stats", "arguments": {}}},
        ]
        stdin = "\n".join(_json.dumps(m, ensure_ascii=False) for m in msgs) + "\n"
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "booksvc.mcp"],
                input=stdin, capture_output=True, text=True, timeout=30,
                env=env, cwd=root,
            )
        except subprocess.TimeoutExpired:
            return _bad("mcp", tr("Прослойка не ответила за 30 секунд — сервер занят или не запущен"))
        except Exception as exc:  # noqa: BLE001
            return _bad("mcp", tr("Не удалось запустить прослойку: {err}", err=exc))

        out = {}
        for line in (proc.stdout or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                msg = _json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict) and msg.get("id") in (1, 2, 3):
                out[msg["id"]] = msg
        if not out:
            tail = " ".join((proc.stderr or proc.stdout or "пусто").split())[:300]
            return _bad("mcp", tr("Прослойка не ответила: {err}", err=tail or tr("пусто")))
        if 1 not in out:
            return _bad("mcp", tr("Прослойка не прошла рукопожатие initialize — версия протокола не принята"))
        n = len(((out.get(2) or {}).get("result") or {}).get("tools") or [])
        if not n:
            return _bad("mcp", tr("Рукопожатие прошло, но список команд пуст"))
        call = out.get(3) or {}
        err = (call.get("error") or {}).get("message") or ""
        if err:
            if "401" in err or "unauthor" in err.lower() or "авториз" in err.lower():
                return _bad("mcp", tr("Команд {n}, но данные недоступны: неверный логин или пароль ({err})", n=n, err=err[:160]))
            return _bad("mcp", tr("Команд {n}, но проверочный запрос не выполнен: {err}", n=n, err=err[:200]))
        text = ""
        content = (call.get("result") or {}).get("content") or []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                text += part.get("text") or ""
        books = ""
        try:
            payload = _json.loads(text)
            if isinstance(payload, dict) and payload.get("books") is not None:
                books = tr(", книг в индексе: {n}", n=payload.get('books'))
        except ValueError:
            pass
        if (call.get("result") or {}).get("isError"):
            return _bad("mcp", tr("Команд {n}, но проверочный запрос вернул ошибку: {err}",
                                  n=n, err=" ".join(text.split())[:200]))
        return _saved("mcp", tr("Связь есть: клиент получил {n} команд и данные сервера{extra}", n=n, extra=books))


    @app.post("/settings/emb/test")
    def settings_emb_test():
        url = (request.form.get("embeddings_url") or cfg.embeddings.url).strip()
        model = (request.form.get("embeddings_model") or cfg.embeddings.model).strip()
        if not url:
            return _bad("search", "Адрес сервера эмбеддингов пуст")
        import json as _json
        import time as _time
        import urllib.error
        import urllib.request

        payload = _json.dumps({"model": model, "input": ["проверка связи"]}).encode()
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
        started = _time.time()
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = _json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            raw = exc.read()[:4000].decode("utf-8", "replace")
            detail = raw
            try:
                obj = _json.loads(raw)
            except Exception:  # noqa: BLE001
                obj = None
            if isinstance(obj, dict):
                err = obj.get("error")
                if isinstance(err, dict) and err.get("message"):
                    detail = str(err["message"])
                elif isinstance(err, str):
                    detail = err
            if obj is None:
                detail = ""
            detail = " ".join(detail.split())[:300]
            hint = ""
            if exc.code in (404, 405, 501):
                hint = " Похоже, сервер запущен без поддержки эмбеддингов (llama-server без --embeddings, Ollama без модели и т. п.)."
            if not detail:
                hint += " Тело ответа пустое или не JSON — сервер не принял запрос по этому адресу."
            return _bad("search", f"{url} → ответ {exc.code}."
                                 + (f" {detail}" if detail else "") + hint)
        except Exception as exc:  # noqa: BLE001
            return _bad("search", f"Не достучался: {exc}")
        vec = None
        if isinstance(data, dict):
            items = data.get("data")
            if isinstance(items, list) and items:
                vec = items[0].get("embedding") if isinstance(items[0], dict) else None
            if vec is None and isinstance(data.get("embedding"), list):
                vec = data["embedding"]
        ms = int((_time.time() - started) * 1000)
        if not isinstance(vec, list) or not vec:
            return _bad("search", f"Ответ получен за {ms} мс, но вектора в нём нет")
        return _saved("search", f"Связь есть: {ms} мс, вектор размерности {len(vec)}")

    @app.post("/settings/server")
    def settings_server():
        srv = cfg.server
        hosts = [h.strip() for h in (request.form.get("hosts") or "").replace(";", ",").split(",") if h.strip()]
        pwd = (request.form.get("password") or "").strip()
        server = {
            "hosts": hosts or srv.hosts,
            "port": _form_int("port", srv.port),
            "user": (request.form.get("user") or "").strip(),
        }
        if pwd:
            server["password"] = pwd
        msg = _save("server", {"server": server},
                    "Сервер сохранён — сменить адрес или порт можно только перезапуском службы")
        if pwd and server["user"]:
            from .users import set_password
            set_password(dbc(), server["user"], pwd, role="admin", create=True)
        return msg

    @app.post("/settings/users/add")
    def settings_users_add():
        from .users import create_user, UserError
        name = (request.form.get("name") or "").strip()
        pwd = request.form.get("password") or ""
        role = request.form.get("role") or "user"
        try:
            create_user(dbc(), name, pwd, role)
        except UserError as exc:
            return _bad("users", str(exc))
        return _saved("users", f"Пользователь {name} создан")

    @app.post("/settings/users/update")
    def settings_users_update():
        from .users import set_password, set_role, UserError
        name = (request.form.get("name") or "").strip()
        pwd = (request.form.get("password") or "").strip()
        role = request.form.get("role") or "user"
        try:
            set_role(dbc(), name, role)
            if pwd:
                set_password(dbc(), name, pwd)
        except UserError as exc:
            return _bad("users", str(exc))
        return _saved("users", f"Пользователь {name} обновлён")

    @app.post("/settings/users/delete")
    def settings_users_delete():
        from .users import delete_user, UserError
        name = (request.form.get("name") or "").strip()
        try:
            delete_user(dbc(), name)
        except UserError as exc:
            return _bad("users", str(exc))
        return _saved("users", f"Пользователь {name} удалён")

    @app.post("/settings/app")
    def settings_app():
        ui = cfg.ui
        accent = (request.form.get("accent") or ui.accent).strip()
        app_ui = {
            "title": (request.form.get("title") or ui.title).strip(),
            "short_name": (request.form.get("short_name") or ui.short_name).strip(),
            "accent": accent if re.fullmatch(r"#[0-9a-fA-F]{6}", accent) else ui.accent,
            "theme": (request.form.get("theme") or ui.theme).strip(),
            "per_page": _form_int("per_page", ui.per_page),
        }
        lang = (request.form.get("lang") or "").strip()
        from .i18n import CODES
        if lang not in CODES:
            lang = ""
        app_ui["language"] = lang
        res = _save("app", {"ui": app_ui}, "Вид приложения сохранён")
        try:
            if lang:
                res.set_cookie("lang", lang, max_age=365 * 86400, samesite="Lax")
            else:
                res.delete_cookie("lang")
        except Exception:
            pass
        return res

    @app.post("/settings/convert")
    def settings_convert():
        cv = cfg.convert
        conv = {
            "cache_ttl_days": _form_int("cache_ttl_days", cv.cache_ttl_days),
            "cache_max_mb": _form_int("cache_max_mb", cv.cache_max_mb),
            "ebook_convert": (request.form.get("ebook_convert") or "").strip(),
        }
        return _save("convert", {"convert": conv}, "Конвертация сохранена")

    @app.post("/settings/net")
    def settings_net():
        nw = cfg.network
        net = {
            "openlibrary": _form_bool("openlibrary", nw.openlibrary),
            "googlebooks": _form_bool("googlebooks", nw.googlebooks),
            "timeout": _form_int("timeout", nw.timeout),
        }
        return _save("net", {"network": net}, "Сетевые источники сохранены")

    def _persist_mail():
        """Сохраняет поля почты из формы; возвращает текст ошибки или None."""
        preset = (request.form.get("preset") or "custom").strip()
        host = (request.form.get("host") or "").strip()
        port = _form_int("port", cfg.smtp.port)
        mode = (request.form.get("security") or cfg.smtp.mode or "starttls").strip()
        if preset in PRESETS and preset != "custom":
            _, host, port, mode = PRESETS[preset]
        user = (request.form.get("user") or "").strip()
        password = (request.form.get("password") or "").strip()
        sender = (request.form.get("sender") or "").strip() or user
        values = {
            "host": host,
            "port": port,
            "mode": mode,
            "user": user,
            "sender": sender,
            "sender_name": (request.form.get("sender_name") or cfg.smtp.sender_name).strip(),
            "max_mb": _form_int("max_mb", cfg.smtp.max_mb),
            "timeout": _form_int("timeout", cfg.smtp.timeout),
        }
        if password:
            values["password"] = password
        try:
            save_smtp(cfg, values)
        except Exception as exc:  # noqa: BLE001
            return f"Не сохранено: {exc}"
        return None

    @app.post("/settings/mail")
    def settings_mail():
        err = _persist_mail()
        if err:
            return _bad("mail", err)
        return _saved("mail", "Почта сохранена")

    @app.post("/settings/test")
    def settings_test():
        to = (request.form.get("to") or "").strip()
        err = _persist_mail()
        if err:
            return _bad("mail", err)
        if not cfg.smtp.configured:
            return _bad("mail", "SMTP не заполнен — сначала сохраните настройки почты")
        res = mail.send(cfg.smtp, to, "Проверка почты booksvc",
                        body="Это тестовое письмо. Если вы его видите — отправка книг настроена.")
        if res.get("ok"):
            return _saved("mail", f"Письмо ушло на {to}")
        return _bad("mail", f"Ошибка: {res.get('error') or 'неизвестно'}")
def layout_fallback(**kw):  # pragma: no cover - защита от опечаток
    return ""
