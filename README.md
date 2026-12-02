# Books Online — booksvc

Локальный книжный сервер для домашней библиотеки: индексирует файлы на диске,
ищет по названиям, авторам и **полному тексту**, отдаёт книги в браузер, читалку
(OPDS) и по почте, конвертирует форматы. Один Python-процесс, один файл SQLite,
никакой внешней СУБД и Docker.

Заменяет Calibre Content Server: существующее дерево библиотеки не перестраивается,
файлы не перемещаются, `metadata.db` читается только при первой индексации.

## Возможности

- **Индексация** папок с fb2, epub, pdf, mobi, azw3, djvu, cbz/cbr, txt: метаданные,
  аннотация, обложки (две ширины), текст чанками для полнотекстового поиска.
  Повторный проход пропускает неизменённые файлы, прерывание не теряет прогресс.
- **Поиск**: FTS5 с триграммами — подстрочный поиск без учёта морфологии,
  фильтры по автору, серии, формату, языку; подсветка совпадений.
- **Веб-интерфейс**: библиотека, карточка книги, поиск, настройки, почта.
  Basic Auth, адаптивная вёрстка, тёмная тема по системной настройке.
- **OPDS 1.2**: лента, поиск, разделы — для KOReader, Moon+ Reader, Thorium, Calibre.
- **JSON API** для внешних клиентов и MCP-сервера.
- **Конвертация**: fb2 → epub/kepub/html/txt/md/docx/pdf, epub → html/txt/md/kepub и
  другие разумные пары; без внешних бинарников. mobi/azw3 — только при наличии
  `ebook-convert` (Calibre); по умолчанию этих целей нет.
- **Отправка книг**: SMTP с TLS, профили Kindle/Kobo/PocketBook, вложение или ссылка
  на скачивание для больших файлов, журнал отправок.
- **Приём книг**: папки-приёмники, ожидание «файл дописан», перенос в библиотеку,
  журнал с возможностью отката (`booksvc restore`).
- **Самопроверка** `booksvc doctor`: Python, SQLite/FTS5, права на каталоги,
  библиотека, внешние зависимости.

## Установка

Требуется Python 3.11+.

| Система | Как ставить | Автозапуск |
|---|---|---|
| macOS (Apple Silicon / Intel) | `sh install.sh` | LaunchAgent `~/Library/LaunchAgents/com.agaruppa.booksvc.plist` |
| Linux (x86_64 / aarch64) | `sh install.sh` | systemd: `booksvc.service` |
| Windows 10/11 | `powershell -ExecutionPolicy Bypass -File install.ps1` | Планировщик заданий, при входе пользователя |
| Docker (любая система) | `docker compose up -d` | `restart: unless-stopped` |

```sh
git clone https://github.com/agaruppa/booksvc.git
cd booksvc
sh install.sh          # macOS, Linux
```
```powershell
git clone https://github.com/agaruppa/booksvc.git
cd booksvc
powershell -ExecutionPolicy Bypass -File install.ps1   # Windows
```
```sh
docker compose up -d   # Docker, библиотека монтируется в ./library
```

`install.sh` создаёт каталог `~/booksvc-app` с клоном и venv, ставит зависимости,
готовит `~/.booksvc/config.toml` и включает автозапуск:

Повторный запуск `install.sh` — это обновление: код подтягивается из git,
конфиг и библиотека сохраняются, служба перезапускается. Порт по умолчанию —
**8095**; если он занят чужим процессом, установщик остановится до записи
конфига и попросит `--port`. Уже занятый порт с нашим `/health` считается
нормой (обновление поверх работающего сервиса).

Параметры: `--port`, `--dir`, `--no-service`, `--repo`. Переменные `BOOKSVC_DIR`,
`BOOKSVC_PORT`, `BOOKSVC_REPO`.

После установки откройте <http://127.0.0.1:8095/>.

### Без автоустановки

```sh
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/booksvc -c ~/.booksvc/config.toml init
.venv/bin/booksvc -c ~/.booksvc/config.toml index
.venv/bin/booksvc -c ~/.booksvc/config.toml serve
```

## Настройка

Конфиг — TOML, по умолчанию `~/.booksvc/config.toml` (другой путь: `-c` или
`BOOKSVC_CONFIG`). Образец со всеми ключами и комментариями — [`config.example.toml`](config.example.toml).

Самое важное:

```toml
[server]
hosts = ["127.0.0.1"]   # "0.0.0.0" — доступ из локальной сети
port = 8095
user = ""               # Basic Auth; пусто только для localhost
password = ""

[paths]
calibre_library = ""    # папка с metadata.db и книгами
intake = []             # папки-приёмники
```

Пароли лучше не писать в файл, а задавать переменными окружения:
`BOOKSVC_PASSWORD` (веб) и `BOOKSVC_SMTP_PASSWORD` (почта). SMTP также
настраивается в веб-интерфейсе: страница «Настройки» пишет `[smtp]` в конфиг
атомарно и проверяет соединение тестовым письмом.

## Команды

```
booksvc init                 создать конфиг и каталоги состояния
booksvc doctor [--json]      самопроверка
booksvc index [--only calibre|extra] [--full] [--limit N]
booksvc serve [--host H] [--port P]
booksvc search <слова>       поиск из терминала
booksvc stats                состояние индекса
booksvc intake [--index]     разовый обход папок приёма
booksvc journal [--limit N]  журнал приёма
booksvc restore <id> [--dry] вернуть файл по журналу
```

## Состояние

Всё в `~/.booksvc/`:

| Путь | Что |
|---|---|
| `index.db` | каталог, файлы, чанки, FTS5-индексы |
| `journal.db` | журнал приёма и отправок |
| `covers/` | обложки `200x300`, `400x600` |
| `cache/` | результаты конвертации (с TTL и лимитом размера) |
| `logs/` | логи сервиса |
| `config.toml` | настройки |

Резервная копия — `index.db` + `journal.db` + `config.toml`; книги остаются там,
где лежат.

## MCP

`booksvc_mcp.py` — MCP-сервер (stdio) с доступом к поиску, карточкам, статистике.
Требует пакет `mcp`: `.venv/bin/pip install -e ".[mcp]"`.

## Ограничения

- Нет `ebook-convert` — нет mobi/azw3 на выходе и нет конвертации из mobi/azw3.
- Семантический поиск (эмбеддинги) выключен по умолчанию: нужен совместимый
  сервер эмбеддингов по `[embeddings].url`.
- OCR для сканов PDF отсутствует: текст сканированных страниц не индексируется.
- Поиск по триграммам чувствителен к длине запроса: куски короче трёх символов
  работают как фильтр по названию.

## Лицензия

MIT — см. [`LICENSE`](LICENSE). Сторонние библиотеки и их лицензии — [`THIRD-PARTY.md`](THIRD-PARTY.md).

## Языки интерфейса

При первом открытии сервис показывает выбор языка (русский, английский, немецкий,
французский, испанский, португальский, китайский). Выбор запоминается в cookie,
язык по умолчанию пишется в конфиг (`[ui] language`), сменить можно в
«Настройки → Вид приложения». Словари лежат в `booksvc/locales/<код>.json`.
