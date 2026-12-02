# -*- coding: utf-8 -*-
import json, os

BASE = "booksvc/locales"

T = {
 "Пользователи": {
   "en": "Users", "de": "Benutzer", "es": "Usuarios", "fr": "Utilisateurs",
   "pt": "Usuários", "zh": "用户"},
 "Выбор папки": {
   "en": "Choose folder", "de": "Ordner wählen", "es": "Elegir carpeta",
   "fr": "Choisir un dossier", "pt": "Escolher pasta", "zh": "选择文件夹"},
 "Вверх": {"en": "Up", "de": "Nach oben", "es": "Arriba", "fr": "Monter",
   "pt": "Acima", "zh": "上一级"},
 "Выбрать эту папку": {
   "en": "Use this folder", "de": "Diesen Ordner wählen",
   "es": "Usar esta carpeta", "fr": "Utiliser ce dossier",
   "pt": "Usar esta pasta", "zh": "使用此文件夹"},
 "Загрузка…": {"en": "Loading…", "de": "Lädt…", "es": "Cargando…",
   "fr": "Chargement…", "pt": "Carregando…", "zh": "加载中…"},
 "Подпапок нет": {"en": "No subfolders", "de": "Keine Unterordner",
   "es": "Sin subcarpetas", "fr": "Aucun sous-dossier",
   "pt": "Sem subpastas", "zh": "没有子文件夹"},
 "Не удалось прочитать каталог": {
   "en": "Could not read directory", "de": "Verzeichnis nicht lesbar",
   "es": "No se pudo leer el directorio", "fr": "Dossier illisible",
   "pt": "Não foi possível ler o diretório", "zh": "无法读取目录"},
 "Встроенный, локальный, без интернета": {
   "en": "Built-in, local, no internet", "de": "Eingebaut, lokal, ohne Internet",
   "es": "Integrado, local, sin internet", "fr": "Intégré, local, sans internet",
   "pt": "Integrado, local, sem internet", "zh": "内置、本地、无需联网"},
 "Книги конвертируются на этом же компьютере собственным кодом сервиса. Ничего никуда не отправляется, онлайн-сервисы и аккаунты не нужны.": {
   "en": "Books are converted on this same computer by the service's own code. Nothing is sent anywhere; no online services or accounts are needed.",
   "de": "Bücher werden auf diesem Rechner mit eigenem Code des Dienstes konvertiert. Nichts wird gesendet, keine Online-Dienste oder Konten nötig.",
   "es": "Los libros se convierten en este mismo equipo con el código propio del servicio. Nada se envía; no hacen falta servicios en línea ni cuentas.",
   "fr": "Les livres sont convertis sur cet ordinateur par le code du service. Rien n'est envoyé, aucun service en ligne ni compte n'est nécessaire.",
   "pt": "Os livros são convertidos neste mesmo computador pelo código do próprio serviço. Nada é enviado; nenhum serviço on-line ou conta é necessário.",
   "zh": "图书在本机由服务自身的代码转换。不会发送到任何地方，无需在线服务或账号。"},
 "Необязательно. Сторонняя программа Calibre — только если нужны mobi/azw3. Пусто — работает встроенный конвертер.": {
   "en": "Optional. External Calibre — only if you need mobi/azw3. Empty — the built-in converter is used.",
   "de": "Optional. Externes Calibre — nur wenn mobi/azw3 benötigt wird. Leer — der eingebaute Konverter arbeitet.",
   "es": "Opcional. Calibre externo — solo si necesita mobi/azw3. Vacío — se usa el convertidor integrado.",
   "fr": "Facultatif. Calibre externe — uniquement pour mobi/azw3. Vide — le convertisseur intégré est utilisé.",
   "pt": "Opcional. Calibre externo — apenas se precisar de mobi/azw3. Vazio — usa o conversor integrado.",
   "zh": "可选。外部 Calibre — 仅在需要 mobi/azw3 时使用。留空则使用内置转换器。"},
 "Встроенно поддерживается: fb2, epub → epub, kepub, html, txt, md, docx, pdf. PDF получается с кириллицей (встроенный шрифт DejaVu, ISO A5).": {
   "en": "Built-in support: fb2, epub → epub, kepub, html, txt, md, docx, pdf. PDF keeps Cyrillic (embedded DejaVu font, ISO A5).",
   "de": "Eingebaut: fb2, epub → epub, kepub, html, txt, md, docx, pdf. PDF behält Kyrillisch (eingebettete DejaVu-Schrift, ISO A5).",
   "es": "Integrado: fb2, epub → epub, kepub, html, txt, md, docx, pdf. El PDF conserva el cirílico (fuente DejaVu incluida, ISO A5).",
   "fr": "Intégré : fb2, epub → epub, kepub, html, txt, md, docx, pdf. Le PDF conserve le cyrillique (police DejaVu intégrée, ISO A5).",
   "pt": "Integrado: fb2, epub → epub, kepub, html, txt, md, docx, pdf. O PDF mantém o cirílico (fonte DejaVu embutida, ISO A5).",
   "zh": "内置支持：fb2、epub → epub、kepub、html、txt、md、docx、pdf。PDF 保留西里尔字母（内置 DejaVu 字体，ISO A5）。"},
 "OpenAI-совместимый /v1/embeddings, например http://127.0.0.1:11434/v1/embeddings": {
   "en": "OpenAI-compatible /v1/embeddings, e.g. http://127.0.0.1:11434/v1/embeddings",
   "de": "OpenAI-kompatibel /v1/embeddings, z. B. http://127.0.0.1:11434/v1/embeddings",
   "es": "Compatible con OpenAI /v1/embeddings, p. ej. http://127.0.0.1:11434/v1/embeddings",
   "fr": "Compatible OpenAI /v1/embeddings, par ex. http://127.0.0.1:11434/v1/embeddings",
   "pt": "Compatível com OpenAI /v1/embeddings, ex. http://127.0.0.1:11434/v1/embeddings",
   "zh": "兼容 OpenAI 的 /v1/embeddings，例如 http://127.0.0.1:11434/v1/embeddings"},
 "Обзор…": {"en": "Browse…", "de": "Durchsuchen…", "es": "Examinar…",
   "fr": "Parcourir…", "pt": "Procurar…", "zh": "浏览…"},
 "Всё, что сюда положить, попадёт в очередь принятия. «Обзор…» дописывает строку.": {
   "en": "Anything placed here goes into the intake queue. “Browse…” appends a line.",
   "de": "Alles, was hier abgelegt wird, kommt in die Eingangs-Warteschlange. „Durchsuchen…“ ergänzt eine Zeile.",
   "es": "Todo lo que se ponga aquí entra en la cola de admisión. «Examinar…» añade una línea.",
   "fr": "Tout ce qui est déposé ici entre dans la file d'admission. « Parcourir… » ajoute une ligne.",
   "pt": "Tudo o que for colocado aqui entra na fila de admissão. “Procurar…” acrescenta uma linha.",
   "zh": "放在这里的任何内容都会进入入库队列。“浏览…”会追加一行。"},
 "Источник после приёма": {
   "en": "Source after intake", "de": "Quelle nach Übernahme",
   "es": "Origen tras la admisión", "fr": "Source après réception",
   "pt": "Origem após admissão", "zh": "入库后的来源"},
 "Забрать и удалить (перемещение)": {
   "en": "Take and delete (move)", "de": "Übernehmen und löschen (verschieben)",
   "es": "Tomar y borrar (mover)", "fr": "Prendre et supprimer (déplacer)",
   "pt": "Levar e apagar (mover)", "zh": "取走并删除（移动）"},
 "Скопировать, оригинал оставить": {
   "en": "Copy, keep original", "de": "Kopieren, Original behalten",
   "es": "Copiar, conservar el original", "fr": "Copier, garder l'original",
   "pt": "Copiar, manter o original", "zh": "复制，保留原件"},
 "Пользователи и права": {
   "en": "Users and permissions", "de": "Benutzer und Rechte",
   "es": "Usuarios y permisos", "fr": "Utilisateurs et droits",
   "pt": "Usuários e permissões", "zh": "用户与权限"},
 "Администратор видит и меняет все настройки. Читатель — только библиотека, поиск, книга и почта. Логин из вкладки «Сервер» всегда остаётся администратором.": {
   "en": "An administrator sees and changes all settings. A reader gets only the library, search, book and mail. The login from the “Server” tab always stays an administrator.",
   "de": "Ein Administrator sieht und ändert alle Einstellungen. Ein Leser erhält nur Bibliothek, Suche, Buch und Mail. Das Konto aus dem Reiter „Server“ bleibt immer Administrator.",
   "es": "El administrador ve y cambia todos los ajustes. Un lector solo tiene biblioteca, búsqueda, libro y correo. El usuario de la pestaña «Servidor» siempre es administrador.",
   "fr": "Un administrateur voit et modifie tous les réglages. Un lecteur n'a que la bibliothèque, la recherche, le livre et le courrier. Le compte de l'onglet « Serveur » reste toujours administrateur.",
   "pt": "O administrador vê e altera todos os ajustes. O leitor tem apenas biblioteca, busca, livro e correio. O login da aba “Servidor” permanece sempre administrador.",
   "zh": "管理员可查看和修改全部设置。读者仅可使用书库、搜索、图书和邮件。“服务器”选项卡中的账号始终为管理员。"},
 "Права": {"en": "Role", "de": "Rechte", "es": "Rol", "fr": "Rôle",
   "pt": "Permissão", "zh": "权限"},
 "Действие": {"en": "Action", "de": "Aktion", "es": "Acción",
   "fr": "Action", "pt": "Ação", "zh": "操作"},
 "Читатель": {"en": "Reader", "de": "Leser", "es": "Lector",
   "fr": "Lecteur", "pt": "Leitor", "zh": "读者"},
 "Администратор": {"en": "Administrator", "de": "Administrator",
   "es": "Administrador", "fr": "Administrateur", "pt": "Administrador",
   "zh": "管理员"},
 "Применить": {"en": "Apply", "de": "Anwenden", "es": "Aplicar",
   "fr": "Appliquer", "pt": "Aplicar", "zh": "应用"},
 "Удалить": {"en": "Delete", "de": "Löschen", "es": "Eliminar",
   "fr": "Supprimer", "pt": "Remover", "zh": "删除"},
 "Добавить пользователя": {
   "en": "Add user", "de": "Benutzer hinzufügen", "es": "Añadir usuario",
   "fr": "Ajouter un utilisateur", "pt": "Adicionar usuário", "zh": "添加用户"},
 "Создать": {"en": "Create", "de": "Erstellen", "es": "Crear",
   "fr": "Créer", "pt": "Criar", "zh": "创建"},
}

added = {}
for code in ("en", "de", "es", "fr", "pt", "zh"):
    p = os.path.join(BASE, code + ".json")
    d = json.load(open(p, encoding="utf-8"))
    n = 0
    for src, tr in T.items():
        val = tr[code]
        if d.get(src) != val:
            d[src] = val
            n += 1
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    added[code] = (n, len(d))
for k, v in added.items():
    print(k, "added", v[0], "total", v[1])
