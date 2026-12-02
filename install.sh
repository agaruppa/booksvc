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
PORT="${BOOKSVC_PORT:-8090}"
SERVICE=1

while [ $# -gt 0 ]; do
    case "$1" in
        --no-service) SERVICE=0 ;;
        --port) shift; PORT="$1" ;;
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
    sed -e "s|^port = 8090|port = $PORT|" "$DIR/app/config.example.toml" > "$CONFIG"
fi

say "инициализация состояния"
(cd "$DIR/app" && "$VENV_PY" -m booksvc.cli -c "$CONFIG" init)
(cd "$DIR/app" && "$VENV_PY" -m booksvc.cli -c "$CONFIG" doctor) || true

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
WorkingDirectory=$DIR/app
ExecStart=$VENV_PY -m booksvc.cli -c $CONFIG serve
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT_END
        systemctl daemon-reload
        systemctl enable --now booksvc.service
        say "systemd: booksvc.service запущен"
    else
        ADIR="$HOME/.config/systemd/user"
        mkdir -p "$ADIR"
        cat > "$ADIR/booksvc.service" <<UNIT_END
[Unit]
Description=Книга онлайн (booksvc)
After=network.target

[Service]
Type=simple
WorkingDirectory=$DIR/app
ExecStart=$VENV_PY -m booksvc.cli -c $CONFIG serve
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
UNIT_END
        systemctl --user daemon-reload
        systemctl --user enable --now booksvc.service
        say "systemd (user): booksvc.service запущен"
    fi
fi

sleep 2
set +e
curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1
RC=$?
set -e
if [ "$RC" -eq 0 ]; then
    say "сервис отвечает: http://127.0.0.1:$PORT/"
else
    printf 'сервис пока не отвечает на /health; смотрите логи в %s/logs\n' "$HOME/.booksvc"
fi
