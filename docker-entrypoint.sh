#!/bin/sh
# Первый запуск: собрать /data/config.toml из образца и проиндексировать библиотеку.
set -e

CONFIG="${BOOKSVC_CONFIG:-/data/config.toml}"
PORT="${BOOKSVC_PORT:-8095}"

if [ ! -f "$CONFIG" ]; then
    echo "[booksvc] создаю $CONFIG"
    mkdir -p "$(dirname "$CONFIG")"
    python - "$CONFIG" "$PORT" <<'PY'
import os, re, sys
out, port = sys.argv[1], sys.argv[2]
src = open("/app/config.example.toml", encoding="utf-8").read()
src = src.replace("~/.booksvc", "/data")
src = re.sub(r'(?m)^port = \d+', "port = %s" % port, src, count=1)
src = re.sub(r'(?m)^hosts = \[.*\]', 'hosts = ["0.0.0.0"]', src, count=1)
lib = os.environ.get("BOOKSVC_LIBRARY", "")
if lib:
    src = re.sub(r'(?m)^calibre_library = .*$', 'calibre_library = "%s"' % lib, src, count=1)
open(out, "w", encoding="utf-8").write(src)
PY
fi

python -m booksvc.cli -c "$CONFIG" init

if [ "$1" = "serve" ]; then
    if [ -n "$BOOKSVC_USER" ] || [ -n "$BOOKSVC_PASSWORD" ]; then
        python - "$CONFIG" <<'PY'
import os, re, sys
path = sys.argv[1]
src = open(path, encoding="utf-8").read()
def setkey(src, key, value):
    return re.sub(r'(?m)^%s = "[^"]*"' % key, '%s = "%s"' % (key, value.replace('"', '\\"')), src, count=1)
src = setkey(src, "user", os.environ.get("BOOKSVC_USER", ""))
src = setkey(src, "password", os.environ.get("BOOKSVC_PASSWORD", ""))
open(path, "w", encoding="utf-8").write(src)
PY
    fi
    python -m booksvc.cli -c "$CONFIG" index || true
    exec python -m booksvc.cli -c "$CONFIG" serve
fi

exec python -m booksvc.cli -c "$CONFIG" "$@"
