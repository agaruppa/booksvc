"""Страницы настроек и почты: форма пишет в config.toml атомарно."""
from __future__ import annotations

import time
from pathlib import Path

from flask import redirect, request, url_for

from . import mail
from .config import save_smtp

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
        tr = []
        for r in rows:
            ts = time.strftime("%d.%m %H:%M", time.localtime(r["ts_epoch"])) if "ts_epoch" in r.keys() else (r["ts"] or "")[:16]
            state = ('<span class="tag ok">отправлено</span>' if r["ok"]
                     else f'<span class="tag err">{esc((r["error"] or "ошибка")[:70])}</span>')
            title = f'книга #{r["book_id"]}' if r["book_id"] else (r["subject"] or "письмо")
            tr.append(f'<tr><td class="mono small">{esc(ts)}</td><td>{esc(title)}</td>'
                      f'<td class="mono small">{esc(r["to_addr"] or "")}</td>'
                      f'<td class="mono small">{(r["fmt"] or "").upper()}</td><td>{state}</td></tr>')
        sm = cfg.smtp
        state_box = (
            f'<div class="note ok">SMTP настроен: {esc(sm.host)}:{sm.port} · отправитель {esc(sm.sender or sm.user)}</div>'
            if sm.configured else
            '<div class="note">SMTP не настроен. Заполните данные на странице <a href="/settings">Настройки</a>.</div>'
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
<tbody>{''.join(tr) or '<tr><td colspan="5" class="dim small">пока пусто</td></tr>'}</tbody></table>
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
            note = f"файл {attach.stat().st_size // 1048576} МБ больше лимита {cfg.smtp.max_mb} МБ — отправлена ссылка"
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

    def settings_page(msg: str = "", kind: str = "ok"):
        sm = cfg.smtp
        rows = "".join(
            f'<option value="{k}"{" selected" if (sm.host == v[1] and sm.port == v[2]) or (k == "custom" and not sm.host) else ""}>{v[0]}</option>'
            for k, v in PRESETS.items())
        body = f"""
<h1>Настройки</h1>
{flash(msg, kind) if msg else ""}
<form method="post" action="/settings">
<div class="card">
  <h2 style="margin-top:0">Почта (SMTP)</h2>
  <p class="dim small">Отправка книг себе или другим. Пароли приложений: Gmail и Яндекс требуют именно пароль приложения, не пароль аккаунта.</p>
  <label class="f"><span>Сервис</span><select name="preset" id="preset">{rows}</select></label>
  <div class="row">
    <label class="f"><span>Сервер</span><input name="host" value="{esc(sm.host)}" placeholder="smtp.gmail.com" autocomplete="off"></label>
    <label class="f"><span>Порт</span><input name="port" type="number" value="{sm.port}" min="1" max="65535"></label>
    <label class="f"><span>Шифрование</span><select name="mode">
      <option value="starttls"{" selected" if sm.mode == "starttls" else ""}>STARTTLS (587)</option>
      <option value="ssl"{" selected" if sm.mode == "ssl" else ""}>SSL/TLS (465)</option>
    </select></label>
  </div>
  <div class="row">
    <label class="f"><span>Логин</span><input name="user" value="{esc(sm.user)}" autocomplete="username"></label>
    <label class="f"><span>Пароль приложения</span><input type="password" name="password" placeholder="{'сохранён' if sm.password else 'не задан'}" autocomplete="new-password"></label>
  </div>
  <div class="row">
    <label class="f"><span>Адрес отправителя</span><input name="sender" value="{esc(sm.sender)}" placeholder="me@example.com"></label>
    <label class="f"><span>Имя отправителя</span><input name="sender_name" value="{esc(sm.sender_name)}"></label>
    <label class="f"><span>Лимит вложения, МБ</span><input name="max_mb" type="number" value="{sm.max_mb}" min="1" max="50"></label>
  </div>
  <div class="actions">
    <button class="btn" type="submit">Сохранить</button>
  </div>
</div>
</form>
<form method="post" action="/settings/test" class="card">
  <h2 style="margin-top:0">Проверка почты</h2>
  <p class="dim small">Отправляет короткое письмо с текущими настройками. Сначала сохраните их.</p>
  <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end">
    <label class="f" style="flex:1;min-width:220px"><span>Куда</span><input name="to" type="email" value="{esc(sm.sender or sm.user)}" required></label>
    <button class="btn ghost" type="submit">Отправить тест</button>
  </div>
</form>
<div class="card">
  <h2 style="margin-top:0">Библиотека</h2>
  <p class="small">Каталог: <span class="mono">{esc(str(cfg.paths.calibre_library or cfg.paths.state))}</span></p>
  <p class="small">Индекс: <span class="mono">{esc(str(cfg.paths.db))}</span></p>
  <p class="small">Обложки: <span class="mono">{esc(str(cfg.paths.covers))}</span></p>
  <p class="dim small">Пути задаются в config.toml при установке — через веб их менять нельзя, чтобы не разошлись индекс и файлы.</p>
</div>
<div class="card">
  <h2 style="margin-top:0">О сервисе</h2>
  <p class="small">Конвертация: fb2/epub → epub, kepub, html, txt, md, docx, pdf.<br>
  MOBI и AZW3 не поддерживаются без внешнего конвертера — формат закрытый.</p>
</div>
"""
        return layout("Настройки", body, "/settings", cfg)

    @app.get("/settings")
    def settings_get():
        return settings_page(request.args.get("msg") or "", request.args.get("kind") or "ok")

    @app.post("/settings")
    def settings_post():
        vals = {
            "host": (request.form.get("host") or "").strip(),
            "port": int(request.form.get("port") or 587),
            "mode": (request.form.get("mode") or "starttls").strip(),
            "user": (request.form.get("user") or "").strip(),
            "password": (request.form.get("password") or "").strip(),
            "sender": (request.form.get("sender") or "").strip(),
            "sender_name": (request.form.get("sender_name") or "Книги").strip(),
            "max_mb": int(request.form.get("max_mb") or 20),
        }
        preset = (request.form.get("preset") or "custom").strip()
        if preset in PRESETS and preset != "custom":
            _, h, p, m = PRESETS[preset]
            vals.update(host=h, port=p, mode=m)
            if not vals["user"]:
                vals["user"] = vals["sender"]
        try:
            save_smtp(cfg, vals)
        except Exception as e:  # noqa: BLE001
            return settings_page(f"Не сохранено: {e}", "err")
        return redirect(url_for("settings_get", msg="Настройки сохранены", kind="ok"))

    @app.post("/settings/test")
    def settings_test():
        to = (request.form.get("to") or "").strip()
        if not cfg.smtp.configured:
            return settings_page("SMTP не заполнен", "err")
        ok, info = mail.send(cfg.smtp, to, "Проверка почты booksvc",
                             body="Это тестовое письмо. Если вы его видите — отправка книг настроена.")
        return settings_page(f"Письмо ушло на {to}" if ok else f"Ошибка: {info}",
                             "ok" if ok else "err")


def layout_fallback(**kw):  # pragma: no cover - защита от опечаток
    return ""
