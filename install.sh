#!/bin/sh
# Установка «Книги онлайн» из GitHub: clone → venv → зависимости → автозапуск.
# macOS: пользовательский LaunchAgent. Linux: systemd (системный юнит от root,
# иначе пользовательский).
#
#   sh install.sh                 # установить и запустить
#   sh install.sh --no-service    # только файлы и venv
#   sh install.sh --port 8091 --dir ~/booksvc-app
#
# Переменные: BOOKSVC_REPO, BOOKSVC_DIR, BOOKSVC_PORT, BOOKSVC_BRANCH.
set -eu

REPO="${BOOKSVC_REPO:-https://github.com/agaruppa/booksvc.git}"
BRANCH="${BOOKSVC_BRANCH:-main}"
DIR="${BOOKSVC_DIR:-$HOME/booksvc-app}"
PORT="${BOOKSVC_PORT:-8095}"
PORT_SET=0
if [ -n "${BOOKSVC_PORT:-}" ]; then PORT_SET=1; fi
SERVICE=1

while [ $# -gt 0 ]; do
    case "$1" in
        --no-service) SERVICE=0 ;;
        --port) shift; PORT="$1"; PORT_SET=1 ;;
        --dir) shift; DIR="$1" ;;
        --repo) shift; REPO="$1" ;;
        -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
        *) echo "неизвестный параметр: $1" >&2; exit 2 ;;
    esac
    shift
done

say() { printf '\033[1m%s\033[0m\n' "$*"; }
die() { printf '\033[31mошибка:\033[0m %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null 2>&1 || die "нужен git"
command -v python3 >/dev/null 2>&1 || die "нужен python3 3.11+"

PYV=$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')
python3 -c 'import sys;sys.exit(0 if sys.version_info>=(3,11) else 1)' \
    || die "Python $PYV старше 3.11"

CONFIG="$HOME/.booksvc/config.toml"

# Порядок важен: порт проверяем до клонирования и установки зависимостей,
# чтобы при занятом порте не тратить время и не портить существующий конфиг.
if [ "$PORT_SET" -eq 0 ] && [ -f "$CONFIG" ]; then
    P=$(grep -m1 '^port[[:space:]]*=' "$CONFIG" 2>/dev/null | tr -dc '0-9' || true)
    if [ -n "$P" ]; then
        PORT="$P"
        say "порт из существующего конфига: $PORT"
    fi
fi

say "проверяю порт $PORT"
if python3 - "$PORT" <<'PYFREE'
import socket, sys
p = int(sys.argv[1])
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    s.bind(("127.0.0.1", p))
except OSError:
    sys.exit(1)
finally:
    s.close()
PYFREE
then
    :
else
    BODY=$(curl -fsS --max-time 3 "http://127.0.0.1:$PORT/health" 2>/dev/null || true)
    case "$BODY" in
        *booksvc*)
            say "порт $PORT занят уже запущенным booksvc — обновляю поверх" ;;
        *)
            printf 'ответ на /health: %s\n' "${BODY:-нет}" >&2
            die "порт $PORT занят другим процессом (не booksvc); выберите другой: --port 8096" ;;
    esac
fi

OS=$(uname -s)
say "платформа: $OS $PYV, каталог: $DIR"

mkdir -p "$DIR"
if [ -d "$DIR/app/.git" ]; then
    say "обновляю код"
    git -C "$DIR/app" fetch --depth 1 origin "$BRANCH"
    git -C "$DIR/app" reset --hard "origin/$BRANCH"
else
    say "клонирую $REPO"
    git clone --depth 1 --branch "$BRANCH" "$REPO" "$DIR/app"
fi

[ -d "$DIR/venv" ] || python3 -m venv "$DIR/venv"
VENV_PY="$DIR/venv/bin/python"
[ -x "$VENV_PY" ] || die "venv не создался: $DIR/venv"

say "ставлю зависимости"
"$VENV_PY" -m pip install --quiet --upgrade pip
"$VENV_PY" -m pip install --quiet -e "$DIR/app"

CONFIG="$HOME/.booksvc/config.toml"

if [ ! -f "$CONFIG" ]; then
    say "создаю конфиг $CONFIG"
    mkdir -p "$(dirname "$CONFIG")"
    sed -e "s|^port = 8095|port = $PORT|" "$DIR/app/config.example.toml" > "$CONFIG"
    # пути вида ~/.booksvc заменяем на абсолютные: под systemd/launchd свой HOME
    sed -i -e "s|~/.booksvc|$HOME/.booksvc|g" "$CONFIG"
elif [ "$PORT_SET" -eq 1 ]; then
    say "конфиг уже есть: $CONFIG, меняю порт на $PORT"
    cp "$CONFIG" "$CONFIG.bak-$(date +%Y%m%d%H%M%S)"
    # меняем только первый `port =` (это [server]); порт SMTP трогать нельзя
    "$VENV_PY" -c 'import re,sys
p,s=sys.argv[1],sys.argv[2]
t=open(p,encoding="utf-8").read()
t=re.sub(r"(?m)^port = \d+", "port = "+s, t, count=1)
open(p,"w",encoding="utf-8").write(t)' "$CONFIG" "$PORT"
fi

say "инициализация состояния"
(cd "$DIR/app" && "$VENV_PY" -m booksvc.cli -c "$CONFIG" init)
set +e
(cd "$DIR/app" && "$VENV_PY" -m booksvc.cli -c "$CONFIG" doctor)
DOC=$?
set -e
if [ "$DOC" -ne 0 ]; then
    die "самопроверка нашла неисправности (код $DOC); исправьте и запустите установку снова"
fi

if [ "$SERVICE" -eq 0 ]; then
    say "готово. Запуск вручную:"
    echo "  cd \"$DIR/app\" && \"$VENV_PY\" -m booksvc.cli -c \"$CONFIG\" serve"
    exit 0
fi

if [ "$OS" = "Darwin" ]; then
    PLIST="$HOME/Library/LaunchAgents/com.agaruppa.booksvc.plist"
    mkdir -p "$(dirname "$PLIST")"
    cat > "$PLIST" <<PLIST_END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.agaruppa.booksvc</string>
  <key>ProgramArguments</key>
  <array>
    <string>$VENV_PY</string><string>-m</string><string>booksvc.cli</string>
    <string>-c</string><string>$CONFIG</string><string>serve</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR/app</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/.booksvc/logs/launchd.out.log</string>
  <key>StandardErrorPath</key><string>$HOME/.booksvc/logs/launchd.err.log</string>
</dict></plist>
PLIST_END
    mkdir -p "$HOME/.booksvc/logs"
    launchctl unload "$PLIST" 2>/dev/null || true
    launchctl load "$PLIST"
    say "LaunchAgent установлен: $PLIST"
else
    UNIT=/etc/systemd/system/booksvc.service
    if [ "$(id -u)" -eq 0 ]; then
        cat > "$UNIT" <<UNIT_END
[Unit]
Description=Книга онлайн (booksvc)
After=network.target

[Service]
Type=simple
Environment=HOME=$HOME
WorkingDirectory=$DIR/app
ExecStart=$VENV_PY -m booksvc.cli -c $CONFIG serve
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT_END
        systemctl daemon-reload
        systemctl enable booksvc.service >/dev/null 2>&1
        systemctl restart booksvc.service
        say "systemd: booksvc.service перезапущен"
    else
        ADIR="$HOME/.config/systemd/user"
        mkdir -p "$ADIR"
        cat > "$ADIR/booksvc.service" <<UNIT_END
[Unit]
Description=Книга онлайн (booksvc)
After=network.target

[Service]
Type=simple
Environment=HOME=$HOME
WorkingDirectory=$DIR/app
ExecStart=$VENV_PY -m booksvc.cli -c $CONFIG serve
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
UNIT_END
        systemctl --user daemon-reload
        systemctl --user enable booksvc.service >/dev/null 2>&1
        systemctl --user restart booksvc.service
        say "systemd (user): booksvc.service перезапущен"
    fi
fi

sleep 2
# адрес для проверки берём из конфига: сервис может слушать не 127.0.0.1
CHECK_HOST=$("$VENV_PY" -c 'import re,sys
t=open(sys.argv[1],encoding="utf-8").read()
m=re.search(r"(?ms)^\[server\].*?^hosts\s*=\s*\[([^\]]*)\]", t)
hs=[h.strip().strip("\"'"'"'") for h in m.group(1).split(",")] if m else []
hs=[h for h in hs if h]
print(next((h for h in hs if h not in ("0.0.0.0", "127.0.0.1")), "127.0.0.1"))' "$CONFIG" 2>/dev/null || echo 127.0.0.1)
[ -n "$CHECK_HOST" ] || CHECK_HOST=127.0.0.1
set +e
BODY=$(curl -fsS --max-time 5 "http://$CHECK_HOST:$PORT/health" 2>/dev/null)
RC=$?
set -e
case "$BODY" in
    *\"service\":\ \"booksvc\"*|*booksvc*)
        say "сервис отвечает: http://$CHECK_HOST:$PORT/  ($BODY)" ;;
    *)
        printf 'сервис не ответил как booksvc (http rc=%s, тело: %s)\n' "$RC" "${BODY:-пусто}" >&2
        if [ "$OS" = "Darwin" ]; then
            printf 'смотрите логи: %s/logs/launchd.err.log\n' "$HOME/.booksvc" >&2
        else
            printf 'смотрите: systemctl status booksvc; journalctl -u booksvc -n 40\n' >&2
        fi
        exit 1 ;;
esac
