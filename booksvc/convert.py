"""Конвертация книг: чтение в общий вид (главы + абзацы) и запись в целевой формат.

Поддерживается без внешних программ:
  чтение:  fb2, epub, txt (+fb2.zip)
  запись:  epub, kepub, html, txt, md, docx, pdf, fb2
mobi/azw3 требует внешнего ebook-convert — если он есть в PATH, используется им.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

READABLE = ("fb2", "epub", "txt")
WRITABLE = ("epub", "kepub", "html", "txt", "md", "docx", "pdf", "fb2")
EXTERNAL_ONLY = ("mobi", "azw3")


class ConvertError(RuntimeError):
    pass


@dataclass
class Chapter:
    title: str = ""
    paras: list[str] = field(default_factory=list)  # простой текст абзацев


@dataclass
class Doc:
    title: str = "без названия"
    authors: list[str] = field(default_factory=list)
    lang: str = "ru"
    annotation: str = ""
    chapters: list[Chapter] = field(default_factory=list)

    @property
    def plain(self) -> str:
        out = []
        for ch in self.chapters:
            if ch.title:
                out.append(ch.title)
            out.extend(ch.paras)
        return "\n\n".join(out)


# ── чтение ────────────────────────────────────────────────────────────────
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def _read_fb2(path: Path) -> Doc:
    with zipfile.ZipFile(path) if path.suffix.lower() == ".zip" else open(path, "rb") as fh:
        raw = fh.read() if hasattr(fh, "read") else fh
    root = ET.fromstring(raw)
    doc = Doc()
    for node in root.iter():
        n = _local(node.tag)
        if n == "book-title" and doc.title == "без названия":
            doc.title = _clean(node.text) or doc.title
        elif n == "lang" and not doc.lang:
            doc.lang = _clean(node.text) or doc.lang
        elif n == "author":
            parts = [_clean(c.text) for c in node if _local(c.tag) in
                     ("first-name", "middle-name", "last-name")]
            name = " ".join(p for p in parts if p)
            if name:
                doc.authors.append(name)
        elif n == "annotation" and not doc.annotation:
            doc.annotation = _clean(" ".join(t for t in node.itertext()))

    body = next((b for b in root.iter() if _local(b.tag) == "body"), None)
    if body is None:
        raise ConvertError("в fb2 нет body")

    def para_text(el) -> str:
        return _clean(" ".join(t for t in el.itertext()))

    for sec in [c for c in body if _local(c.tag) == "section"]:
        ch = Chapter()
        for child in sec:
            tag = _local(child.tag)
            if tag == "title":
                ch.title = _clean(" ".join(t for t in child.itertext()))
            elif tag == "p":
                t = para_text(child)
                if t:
                    ch.paras.append(t)
            elif tag == "subtitle":
                t = para_text(child)
                if t:
                    ch.paras.append(t)
        if ch.paras or ch.title:
            doc.chapters.append(ch)
    if not doc.chapters:
        par = [para_text(p) for p in body.iter() if _local(p.tag) == "p"]
        doc.chapters.append(Chapter("", [p for p in par if p]))
    return doc


def _read_epub(path: Path) -> Doc:
    doc = Doc()
    try:
        zf = zipfile.ZipFile(path)
    except Exception as exc:
        raise ConvertError(f"epub не открывается: {exc}") from exc
    with zf:
        opf_name = next((n for n in zf.namelist() if n.lower().endswith(".opf")), None)
        if not opf_name:
            raise ConvertError("в epub нет opf")
        opf = ET.fromstring(zf.read(opf_name))
        ns = {"o": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}
        t = opf.find(".//dc:title", ns)
        if t is not None and _clean(t.text):
            doc.title = _clean(t.text)
        doc.authors = [_clean(a.text) for a in opf.findall(".//dc:creator", ns) if _clean(a.text)]
        lang = opf.find(".//dc:language", ns)
        if lang is not None and _clean(lang.text):
            doc.lang = _clean(lang.text)
        desc = opf.find(".//dc:description", ns)
        if desc is not None:
            doc.annotation = re.sub(r"<[^>]+>", "", desc.text or "").strip()

        manifest = {m.get("id"): m.get("href") for m in opf.iter()
                    if _local(m.tag) == "item"}
        spine = [r.get("idref") for r in opf.iter() if _local(r.tag) == "itemref"]
        base = Path(opf_name).parent

        for idref in spine:
            href = manifest.get(idref)
            if not href:
                continue
            name = str((base / href).as_posix())
            try:
                raw = zf.read(name)
            except KeyError:
                continue
            text = raw.decode("utf-8", "replace")
            ch = Chapter()
            h = re.search(r"<h[12][^>]*>(.*?)</h[12]>", text, re.S | re.I)
            if h:
                ch.title = _clean(re.sub(r"<[^>]+>", "", h.group(1)))
            for m in re.finditer(r"<p[^>]*>(.*?)</p>", text, re.S | re.I):
                ptxt = _clean(html.unescape(re.sub(r"<[^>]+>", "", m.group(1))))
                if ptxt:
                    ch.paras.append(ptxt)
            if ch.paras:
                doc.chapters.append(ch)
    if not doc.chapters:
        raise ConvertError("из epub не извлечено ни одного абзаца")
    return doc


_CHAP_RE = re.compile(
    r"^\s*(глава|часть|пролог|эпилог|chapter|part|prologue|epilogue)\b.{0,80}$", re.I)


def _read_txt(path: Path) -> Doc:
    raw = path.read_bytes()
    for enc in ("utf-8", "cp1251"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", "replace")
    doc = Doc(title=path.stem)
    ch = Chapter()
    for block in re.split(r"\n\s*\n", text):
        b = _clean(block)
        if not b:
            continue
        if _CHAP_RE.match(b) and len(b) < 100:
            if ch.paras:
                doc.chapters.append(ch)
            ch = Chapter(b)
        else:
            ch.paras.append(b)
    if ch.paras:
        doc.chapters.append(ch)
    return doc


READERS = {"fb2": _read_fb2, "epub": _read_epub, "txt": _read_txt}


def read_book(path: Path) -> Doc:
    fmt = path.suffix.lower().lstrip(".")
    fn = READERS.get(fmt)
    if fn is None:
        raise ConvertError(
            f"чтение {fmt} не поддерживается (доступно: {', '.join(READABLE)}); "
            "конвертация возможна из fb2/epub/txt")
    return fn(path)


# ── запись ────────────────────────────────────────────────────────────────
def _xesc(s: str) -> str:
    return html.escape(s, quote=True)


def _chapters_html(doc: Doc) -> list[tuple[str, str]]:
    out = []
    for i, ch in enumerate(doc.chapters, 1):
        title = ch.title or f"Раздел {i}"
        ps = "".join(f"<p>{_xesc(p)}</p>\n" for p in ch.paras)
        out.append((title, f"<h2>{_xesc(title)}</h2>\n{ps}"))
    return out


def write_html(doc: Doc, out: Path) -> Path:
    body = "\n".join(f'<section id="ch{i}">{h}</section>'
                     for i, (_, h) in enumerate(_chapters_html(doc), 1))
    meta = ", ".join(doc.authors) or "автор неизвестен"
    page = f"""<!doctype html><html lang="{_xesc(doc.lang)}"><head><meta charset="utf-8">
<title>{_xesc(doc.title)}</title>
<style>body{{max-width:38em;margin:2em auto;padding:0 1em;font:18px/1.6 Georgia,serif;color:#1a1a1a}}
h1{{font-size:1.8em}}h2{{margin-top:2em;font-size:1.25em}}.a{{color:#666;margin-top:-.4em}}
p{{text-align:justify;text-indent:1.4em;margin:0 0 .55em}}</style></head><body>
<h1>{_xesc(doc.title)}</h1><p class="a">{_xesc(meta)}</p>
{f'<p class="a">{_xesc(doc.annotation)}</p>' if doc.annotation else ''}
{body}</body></html>"""
    out.write_text(page, encoding="utf-8")
    return out


def write_txt(doc: Doc, out: Path) -> Path:
    parts = [doc.title, ", ".join(doc.authors), ""]
    for ch in doc.chapters:
        if ch.title:
            parts += ["", ch.title, ""]
        parts += ch.paras
    out.write_text("\n\n".join(p for p in parts if p is not None), encoding="utf-8")
    return out


def write_md(doc: Doc, out: Path) -> Path:
    parts = [f"# {doc.title}", "", "*" + (", ".join(doc.authors) or "автор неизвестен") + "*", ""]
    if doc.annotation:
        parts += [f"> {doc.annotation}", ""]
    for ch in doc.chapters:
        if ch.title:
            parts += [f"## {ch.title}", ""]
        parts += [p + "\n" for p in ch.paras]
    out.write_text("\n".join(parts), encoding="utf-8")
    return out


def write_docx(doc: Doc, out: Path) -> Path:
    try:
        from docx import Document as Docx
        from docx.shared import Pt
    except ImportError as exc:
        raise ConvertError("python-docx не установлен: pip install python-docx") from exc
    d = Docx()
    d.add_heading(doc.title, level=0)
    if doc.authors:
        d.add_paragraph(", ".join(doc.authors))
    if doc.annotation:
        d.add_paragraph(doc.annotation)
    for ch in doc.chapters:
        if ch.title:
            d.add_heading(ch.title, level=1)
        for p in ch.paras:
            par = d.add_paragraph(p)
            par.paragraph_format.first_line_indent = Pt(24)
    d.save(str(out))
    return out


def _font_candidates() -> list[str]:
    """Шрифты с кириллицей для PDF: Linux, macOS и Windows. Собирается один раз при импорте."""
    out = [
        # Linux
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf",
        # macOS, системные
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Verdana.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
        "/Library/Fonts/Arial.ttf",
    ]
    # Windows: C:\Windows\Fonts и шрифты, поставленные для одного пользователя
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    for name in ("segoeui.ttf", "arial.ttf", "tahoma.ttf", "calibri.ttf", "verdana.ttf"):
        out.append(str(Path(windir) / "Fonts" / name))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        for name in ("segoeui.ttf", "arial.ttf"):
            out.append(str(Path(local) / "Microsoft" / "Windows" / "Fonts" / name))
    # Пользовательские каталоги шрифтов на macOS и Linux
    home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
    if home:
        out.append(str(Path(home) / "Library" / "Fonts" / "Arial Unicode.ttf"))
        out.append(str(Path(home) / ".fonts" / "DejaVuSans.ttf"))
        out.append(str(Path(home) / ".local" / "share" / "fonts" / "DejaVuSans.ttf"))
    return out


FONT_CANDIDATES = _font_candidates()


def find_unicode_font() -> Path | None:
    """Первый найденный TTF с кириллицей. Нужен для PDF: встроенные шрифты fpdf — latin-1."""
    env = os.environ.get("BOOKSVC_PDF_FONT")
    if env and Path(env).is_file():
        return Path(env)
    for c in FONT_CANDIDATES:
        p = Path(c)
        if p.is_file():
            return p
    return None


def _pdf_font(pdf) -> str:
    """Регистрирует Unicode-шрифт и возвращает имя семейства. Без него russian текст роняет fpdf."""
    font = find_unicode_font()
    if font is None:
        raise ConvertError(
            "не найден шрифт с кириллицей для PDF — укажите путь в BOOKSVC_PDF_FONT "
            "(например /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf)"
        )
    pdf.add_font("book", "", str(font))
    bold = font.with_name(font.stem.replace("Regular", "Bold") + font.suffix)
    pdf.add_font("book", "B", str(bold if bold.is_file() else font))
    return "book"


def write_pdf(doc: Doc, out: Path) -> Path:
    try:
        from fpdf import FPDF
    except ImportError as exc:
        raise ConvertError("fpdf2 не установлен: pip install fpdf2") from exc
    pdf = FPDF(unit="mm", format=(148, 210))  # ISO A5, без предупреждения fpdf2 2.8
    pdf.set_auto_page_break(True, margin=15)
    family = _pdf_font(pdf)
    def mc(h: float, text: str) -> None:
        # fpdf2 2.8+ по умолчанию ставит курсор в правый край — следующий w=0 упирается в ноль
        pdf.multi_cell(0, h, text, new_x="LMARGIN", new_y="NEXT")

    pdf.add_page()
    pdf.set_font(family, "B", 20)
    mc(10, doc.title)
    pdf.set_font(family, "", 11)
    if doc.authors:
        mc(6, ", ".join(doc.authors))
    pdf.ln(6)
    for ch in doc.chapters:
        pdf.add_page()
        if ch.title:
            pdf.set_font(family, "B", 14)
            mc(8, ch.title)
            pdf.ln(3)
        pdf.set_font(family, "", 10)
        for para in ch.paras:
            mc(5, para)
            pdf.ln(2)
    pdf.output(str(out))
    return out


_EPUB_CSS = """body{font-family:Georgia,serif;line-height:1.55;margin:1em}
h1,h2{font-weight:600;line-height:1.25}p{text-indent:1.3em;margin:0 0 .5em;text-align:justify}
.cover img{max-width:100%}"""


def _epub_meta(doc: Doc) -> str:
    ident = f"urn:uuid:{uuid.uuid4()}"
    creators = "".join(f"<dc:creator>{_xesc(a)}</dc:creator>" for a in doc.authors)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="bookid">{ident}</dc:identifier>
<dc:title>{_xesc(doc.title)}</dc:title>{creators}
<dc:language>{_xesc(doc.lang)}</dc:language>
<meta property="dcterms:modified">2024-01-01T00:00:00Z</meta>
</metadata><manifest>
<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="css" href="style.css" media-type="text/css"/>
{{items}}
</manifest><spine>{{spine}}</spine></package>"""


def write_epub(doc: Doc, out: Path, kepub: bool = False) -> Path:
    chapters = _chapters_html(doc)
    items, spine = [], []
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
</rootfiles></container>""")
        zf.writestr("OEBPS/style.css", _EPUB_CSS)
        for i, (title, h) in enumerate(chapters, 1):
            body = h
            if kepub:
                body = _kepub_spans(body)
            zf.writestr(f"OEBPS/ch{i}.xhtml", f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml" lang="{_xesc(doc.lang)}">
<head><meta charset="utf-8"/><title>{_xesc(title)}</title>
<link rel="stylesheet" href="style.css"/></head><body>{body}</body></html>""")
            items.append(f'<item id="ch{i}" href="ch{i}.xhtml" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="ch{i}"/>')
        nav = "".join(f'<li><a href="ch{i}.xhtml">{_xesc(t)}</a></li>'
                      for i, (t, _) in enumerate(chapters, 1))
        zf.writestr("OEBPS/nav.xhtml", f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><meta charset="utf-8"/><title>Содержание</title></head><body>
<nav epub:type="toc" id="toc"><h1>Содержание</h1><ol>{nav}</ol></nav></body></html>""")
        zf.writestr("OEBPS/content.opf",
                    _epub_meta(doc).replace("{items}", "\n".join(items))
                    .replace("{spine}", "".join(spine)))
    if kepub:
        _kepub_post(out)
    return out


_SENT_RE = re.compile(r"([^.!?…]+[.!?…]+(?:[\"'»)]+)?\s*)")


def _kepub_spans(html_body: str) -> str:
    n = [0]

    def repl(m):
        n[0] += 1
        return f'<span class="koboSpan" id="kobo.1.{n[0]}">{m.group(1)}</span>'

    return _SENT_RE.sub(repl, html_body)


def _kepub_post(path: Path) -> None:
    """Переписать архив: mimetype первым без сжатия (требование EPUB)."""
    tmp = path.with_suffix(".kepub.tmp")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "mimetype":
                dst.writestr("mimetype", data, zipfile.ZIP_STORED)
            else:
                dst.writestr(item.filename, data, zipfile.ZIP_DEFLATED)
    shutil.move(str(tmp), str(path))


def write_fb2(doc: Doc, out: Path) -> Path:
    sections = []
    for ch in doc.chapters:
        title = f"<title><p>{_xesc(ch.title)}</p></title>" if ch.title else ""
        ps = "".join(f"<p>{_xesc(p)}</p>" for p in ch.paras)
        sections.append(f"<section>{title}{ps}</section>")
    authors = "".join(f"<author><nickname>{_xesc(a)}</nickname>"
                      f"<first-name>{_xesc(a.split()[0])}</first-name></author>"
                      for a in doc.authors)
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">
<description><title-info><genre>prose</genre>{authors}
<book-title>{_xesc(doc.title)}</book-title>
<lang>{_xesc(doc.lang)}</lang>
{f'<annotation><p>{_xesc(doc.annotation)}</p></annotation>' if doc.annotation else ''}
</title-info></description>
<body>{''.join(sections)}</body></FictionBook>"""
    out.write_text(xml, encoding="utf-8")
    return out


WRITERS = {
    "epub": write_epub,
    "kepub": lambda d, p: write_epub(d, p, kepub=True),
    "html": write_html,
    "txt": write_txt,
    "md": write_md,
    "docx": write_docx,
    "pdf": write_pdf,
    "fb2": write_fb2,
}


def external_converter() -> str | None:
    return shutil.which("ebook-convert")


def convert(src: Path, target: str, out_dir: Path | None = None) -> Path:
    """Конвертировать src в target. Возвращает путь к готовому файлу."""
    target = target.lower().lstrip(".")
    src = Path(src)
    src_fmt = src.suffix.lower().lstrip(".")
    if src_fmt == target:
        return src
    out_dir = Path(out_dir or tempfile.gettempdir() / "booksvc-convert")
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w\-. ]+", "_", src.stem)[:80] or "book"
    out = out_dir / f"{stem}.{target}"

    if target in WRITABLE:
        writer = WRITERS[target]
        return writer(read_book(src), out)

    if target in EXTERNAL_ONLY:
        exe = external_converter()
        if not exe:
            raise ConvertError(
                f"формат {target} требует внешнего конвертера ebook-convert; "
                "он не найден в PATH (доступные форматы: " + ", ".join(WRITABLE) + ")")
        r = subprocess.run([exe, str(src), str(out)], capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            raise ConvertError(f"ebook-convert завершился с ошибкой: {r.stderr[-500:]}")
        return out

    raise ConvertError(f"неизвестный целевой формат: {target} "
                       f"(доступно: {', '.join(WRITABLE + EXTERNAL_ONLY)})")


def available_targets(src_fmt: str) -> list[str]:
    """Какие форматы реально доступны для данного источника на этой машине."""
    out = []
    for t in WRITABLE:
        if t == src_fmt:
            continue
        if src_fmt not in READABLE:
            continue
        if t in ("docx", "pdf") and not _importable("docx" if t == "docx" else "fpdf"):
            continue
        out.append(t)
    if external_converter():
        out += [t for t in EXTERNAL_ONLY if t != src_fmt]
    return out


def _importable(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except Exception:
        return False


# --- обвязка для веб-интерфейса -------------------------------------------

PREFER = {"fb2": 0, "epub": 1, "txt": 2, "pdf": 3}


def targets(formats: str) -> list[str]:
    """Доступные цели для книги по строке форматов (через запятую)."""
    fmts = [f.strip().lower() for f in (formats or "").split(",") if f.strip()]
    best = sorted((f for f in fmts if f in READABLE), key=lambda f: PREFER.get(f, 9))
    if not best:
        return []
    return available_targets(best[0])


def pick_source(dir_: Path, formats: str) -> Path | None:
    """Выбрать файл-источник в каталоге книги: fb2, затем epub, затем прочее."""
    fmts = [f.strip().lower() for f in (formats or "").split(",") if f.strip()]
    files = [p for p in Path(dir_).iterdir() if p.is_file()] if Path(dir_).is_dir() else []
    cands = [p for p in files if p.suffix.lower().lstrip(".") in READABLE]
    cands.sort(key=lambda p: PREFER.get(p.suffix.lower().lstrip("."), 9))
    return cands[0] if cands else None


def convert_book(row: dict, target: str, cache_dir: Path) -> Path:
    """Конвертировать книгу из индекса в target, с кэшем по mtime источника."""
    src = pick_source(Path(row.get("dir") or ""), row.get("formats") or "")
    if src is None:
        raise ConvertError("в каталоге книги нет файла, из которого можно конвертировать")
    target = (target or "").lower().lstrip(".")
    if target in ("", "auto"):
        target = "epub" if src.suffix.lower() != ".epub" else "kepub"
    cache = Path(cache_dir or tempfile.gettempdir()) / "convert"
    cache.mkdir(parents=True, exist_ok=True)
    stamp = int(src.stat().st_mtime)
    name = f"{row['id']}-{stamp}-{target}"
    out = cache / f"{_safe(src.stem)}.{target}"
    marker = cache / f"{name}.ok"
    if marker.exists() and out.exists():
        return out
    tmp_dir = cache / name
    tmp_dir.mkdir(exist_ok=True)
    res = convert(src, target, out_dir=tmp_dir)
    if res != out:
        shutil.copyfile(res, out)
    marker.write_text(target, encoding="utf-8")
    return out


def _safe(s: str) -> str:
    s = re.sub(r"[^\w\-. ]+", "_", s).strip() or "book"
    return s[:90]
