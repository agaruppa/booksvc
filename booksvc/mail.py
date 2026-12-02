"""Отправка книг по почте: SMTP с TLS, вложения, профили устройств, журнал.

Правила:
  * размер вложения ограничен настройкой (по умолчанию 20 МБ — безопасно для Gmail);
  * большая книга отправляется ссылкой на скачивание, а не вложением;
  * отправка пишется в журнал (таблица mail в journal.db) со статусом и ошибкой.
"""
from __future__ import annotations

import mimetypes
import smtplib
import ssl
import time
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

PRESETS = {
    "kindle": {
        "label": "Kindle",
        "hint": "Адрес вида …@kindle.com. Отправитель должен быть в списке "
                "одобренных в Amazon (Manage Your Content and Devices → Preferences).",
        "target": "",
    },
    "kobo": {"label": "Kobo", "hint": "Адрес вида …@kobo.com", "target": ""},
    "pocketbook": {"label": "PocketBook", "hint": "Адрес вида …@pbsync.com", "target": ""},
    "custom": {"label": "Другой", "hint": "Любой адрес", "target": ""},
}


class MailError(RuntimeError):
    pass


@dataclass
class Smtp:
    host: str = ""
    port: int = 587
    user: str = ""
    password: str = ""
    sender: str = ""
    sender_name: str = "Книги"
    mode: str = "starttls"      # starttls | ssl | plain
    max_mb: int = 20
    timeout: int = 45
    defaults: dict = field(default_factory=dict)

    @property
    def configured(self) -> bool:
        return bool(self.host and self.sender)

    def _login(self):
        ctx = ssl.create_default_context()
        if self.mode == "ssl":
            s = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=ctx)
        else:
            s = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
            s.ehlo()
            if self.mode == "starttls":
                s.starttls(context=ctx)
                s.ehlo()
        if self.user:
            s.login(self.user, self.password)
        return s

    def check(self) -> str:
        """Проверка соединения и входа без отправки письма."""
        if not self.configured:
            raise MailError("SMTP не настроен: нужны host и sender")
        try:
            s = self._login()
        except Exception as exc:
            raise MailError(f"не удалось подключиться к {self.host}:{self.port} — {exc}") from exc
        try:
            code, msg = s.noop()
        finally:
            try:
                s.quit()
            except Exception:
                pass
        return f"подключение и вход успешны ({code})"


def send(smtp: Smtp, to: str, subject: str, body: str,
         attachments: list[Path] | None = None, link: str | None = None) -> dict:
    """Отправить письмо. Возвращает {ok, ts, to, subject, size, error}."""
    started = time.time()
    res = {"ok": False, "to": to, "subject": subject, "size": 0, "error": None,
           "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
    if not smtp.configured:
        res["error"] = "SMTP не настроен"
        return res
    if not to or "@" not in to:
        res["error"] = f"некорректный адрес: {to!r}"
        return res

    msg = EmailMessage()
    msg["From"] = f"{smtp.sender_name} <{smtp.sender}>" if smtp.sender_name else smtp.sender
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=(smtp.sender.split("@")[-1] or "booksvc.local"))
    msg.set_content(body + (f"\n\nСкачать: {link}" if link else ""))

    total = 0
    for p in attachments or []:
        p = Path(p)
        if not p.exists():
            res["error"] = f"файл не найден: {p}"
            return res
        data = p.read_bytes()
        total += len(data)
        if total > smtp.max_mb * 1024 * 1024:
            res["error"] = (f"вложение больше {smtp.max_mb} МБ — отправка отклонена, "
                            "используйте ссылку на скачивание")
            return res
        ctype, _ = mimetypes.guess_type(p.name)
        maintype, _, subtype = (ctype or "application/octet-stream").partition("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=p.name)
    res["size"] = total

    try:
        s = smtp._login()
        try:
            s.send_message(msg)
        finally:
            try:
                s.quit()
            except Exception:
                pass
        res["ok"] = True
    except Exception as exc:
        res["error"] = str(exc)
    res["took"] = round(time.time() - started, 2)
    return res


def log_mail(jconn, res: dict, book_id: int | None = None, fmt: str = "", note: str = "") -> None:
    jconn.execute(
        "INSERT INTO mail (ts, book_id, fmt, to_addr, subject, size, ok, error, note) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (res.get("ts"), book_id, fmt, res.get("to"), res.get("subject"),
         res.get("size", 0), 1 if res.get("ok") else 0, res.get("error"), note),
    )
    jconn.commit()
