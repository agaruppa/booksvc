"""Пользователи и роли Books Online.

Пароли хранятся только как PBKDF2-SHA256 с солью: ``pbkdf2$итерации$соль$хеш``.
Роли: ``admin`` — полный доступ (настройки, приём, почта, конвертация);
``user`` — чтение, поиск, скачивание, OPDS.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
import time

ITERATIONS = 180_000
ROLES = ("admin", "user")
MIN_PASSWORD = 6

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id      INTEGER PRIMARY KEY,
    name    TEXT UNIQUE NOT NULL,
    pw      TEXT NOT NULL,
    role    TEXT NOT NULL DEFAULT 'user',
    created TEXT NOT NULL
);
"""


class UserError(ValueError):
    """Понятная человеку ошибка управления пользователями."""


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2$%d$%s$%s" % (
        iterations,
        base64.b64encode(salt).decode(),
        base64.b64encode(dk).decode(),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt, digest = stored.split("$")
        if algo != "pbkdf2":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), base64.b64decode(salt), int(it)
        )
        return hmac.compare_digest(dk, base64.b64decode(digest))
    except Exception:
        return False


def init(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def _row(r) -> dict:
    return {"id": r["id"], "name": r["name"], "role": r["role"], "created": r["created"]}


def list_users(conn: sqlite3.Connection) -> list[dict]:
    init(conn)
    rows = [_row(r) for r in conn.execute("SELECT * FROM users ORDER BY role, name")]
    for r in rows:
        r["is_self"] = False
    return rows


def get_user(conn: sqlite3.Connection, name: str) -> dict | None:
    init(conn)
    r = conn.execute("SELECT * FROM users WHERE name = ?", (name,)).fetchone()
    return dict(r) if r else None


def count(conn: sqlite3.Connection) -> int:
    init(conn)
    return conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]


def has_users(conn: sqlite3.Connection) -> bool:
    return count(conn) > 0


def _check_role(role: str) -> str:
    role = (role or "user").strip()
    if role not in ROLES:
        raise UserError("роль должна быть admin или user")
    return role


def _check_password(password: str) -> str:
    if len(password or "") < MIN_PASSWORD:
        raise UserError(f"пароль короче {MIN_PASSWORD} символов")
    return password


def create_user(conn: sqlite3.Connection, name: str, password: str, role: str = "user") -> dict:
    init(conn)
    name = (name or "").strip()
    if not name:
        raise UserError("пустое имя пользователя")
    if not name.replace("-", "").replace("_", "").replace(".", "").isalnum():
        raise UserError("в логине допустимы буквы, цифры, точка, дефис и подчёркивание")
    if get_user(conn, name):
        raise UserError("такой пользователь уже есть")
    role = _check_role(role)
    if count(conn) == 0:  # первый пользователь всегда администратор
        role = "admin"
    _check_password(password)
    conn.execute(
        "INSERT INTO users(name, pw, role, created) VALUES(?,?,?,?)",
        (name, hash_password(password), role, time.strftime("%Y-%m-%d %H:%M:%S")),
    )
    conn.commit()
    return get_user(conn, name)


add_user = create_user


def set_password(conn: sqlite3.Connection, name: str, password: str,
                 role: str | None = None, create: bool = False) -> None:
    """Сменить пароль; при create=True завести пользователя, если его нет."""
    init(conn)
    _check_password(password)
    cur = conn.execute("UPDATE users SET pw = ? WHERE name = ?",
                       (hash_password(password), name))
    conn.commit()
    if not cur.rowcount:
        if create:
            create_user(conn, name, password, role or "admin")
        else:
            raise UserError("нет такого пользователя")


def set_role(conn: sqlite3.Connection, name: str, role: str) -> None:
    init(conn)
    role = _check_role(role)
    u = get_user(conn, name)
    if not u:
        raise UserError("нет такого пользователя")
    if u["role"] == "admin" and role != "admin":
        admins = conn.execute(
            "SELECT COUNT(*) c FROM users WHERE role='admin'").fetchone()["c"]
        if admins <= 1:
            raise UserError("нельзя разжаловать последнего администратора")
    conn.execute("UPDATE users SET role = ? WHERE name = ?", (role, name))
    conn.commit()


def delete_user(conn: sqlite3.Connection, name: str) -> None:
    init(conn)
    u = get_user(conn, name)
    if not u:
        raise UserError("нет такого пользователя")
    if u["role"] == "admin":
        admins = conn.execute(
            "SELECT COUNT(*) c FROM users WHERE role='admin'").fetchone()["c"]
        if admins <= 1:
            raise UserError("нельзя удалить последнего администратора")
    conn.execute("DELETE FROM users WHERE name = ?", (name,))
    conn.commit()


def authenticate(conn: sqlite3.Connection, name: str, password: str) -> dict | None:
    u = get_user(conn, name)
    if not u or not verify_password(password or "", u["pw"]):
        return None
    return {"name": u["name"], "role": u["role"], "pw": u["pw"]}


def token_for(user: dict) -> str:
    """Метка сессии: имя + HMAC от хеша пароля. Смена пароля аннулирует сессии."""
    key = (user.get("pw") or "").encode()
    msg = ("%s|%s" % (user["name"], user["role"])).encode()
    return base64.urlsafe_b64encode(hmac.new(key, msg, hashlib.sha256).digest()[:24]).decode()


def check_token(conn: sqlite3.Connection, name: str, token: str) -> dict | None:
    u = get_user(conn, name)
    if not u:
        return None
    if token and hmac.compare_digest(token_for(u), token):
        return {"name": u["name"], "role": u["role"]}
    return None


def ensure_default_admin(conn: sqlite3.Connection, name: str, password: str) -> None:
    """Одиночный логин из config.toml превращается в администратора."""
    init(conn)
    if count(conn) or not name:
        return
    create_user(conn, name, password or random_password(), "admin")
    conn.commit()


def random_password() -> str:
    return secrets.token_urlsafe(9)
