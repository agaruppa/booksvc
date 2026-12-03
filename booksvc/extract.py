"""Извлечение метаданных и текста из файлов книг. Только чтение исходников."""
from __future__ import annotations

import base64
import html
import io
import re
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

TEXT_FORMATS = {"fb2", "epub", "pdf", "txt"}


@dataclass
class Meta:
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    series: str | None = None
    series_num: str | None = None
    lang: str | None = None
    year: str | None = None
    genres: list[str] = field(default_factory=list)
    annotation: str | None = None
    isbn: str | None = None
    cover: bytes | None = None


@dataclass
class Extracted:
    meta: Meta
    text: str = ""
    source: str = "none"
    note: str | None = None


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _norm(s: str | None) -> str | None:
    if not s:
        return None
    s = re.sub(r"[ \t\r\f\v]+", " ", s.replace("\xa0", " "))
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s or None


class _TextOnly(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in ("p", "div", "br", "h1", "h2", "h3", "h4", "li", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(raw: str) -> str:
    p = _TextOnly()
    try:
        p.feed(raw)
    except Exception:
        return _norm(html.unescape(re.sub(r"<[^>]+>", " ", raw))) or ""
    return _norm(html.unescape("".join(p.parts))) or ""


def _collect_text(node: ET.Element, chunks: list[str], skip: set[str]) -> None:
    if local(node.tag) in skip:
        return
    if node.text:
        chunks.append(node.text)
    for child in node:
        _collect_text(child, chunks, skip)
        if child.tail:
            chunks.append(child.tail)


# ---------------------------------------------------------------- FB2
FB2_SKIP = {"binary", "coverpage", "stylesheet"}


def _fb2_root(path: Path) -> ET.Element:
    try:
        return ET.parse(str(path)).getroot()
    except ET.ParseError:
        pass
    data = path.read_bytes()
    for enc in ("utf-8", "cp1251", "koi8-r", "utf-16"):
        try:
            txt = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        txt = data.decode("utf-8", "replace")
    txt = re.sub(r'encoding="[^"]*"', 'encoding="utf-8"', txt, count=1)
    txt = re.sub(r"^<\?xml[^>]*\?>", "", txt, count=1).strip()
    cleaned = re.sub(r"&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", txt)
    return ET.fromstring(cleaned)


def parse_fb2(path: Path) -> Extracted:
    meta = Meta()
    try:
        root = _fb2_root(path)
    except Exception as exc:  # битый XML — карточка без текста, файл не правим
        return Extracted(Meta(), "", "none", f"fb2 parse error: {exc}")

    ti = None
    for node in root.iter():
        if local(node.tag) == "title-info":
            ti = node
            break
    if ti is not None:
        for ch in ti:
            name = local(ch.tag)
            if name == "book-title":
                meta.title = _norm(ch.text)
            elif name == "author":
                fio = " ".join(
                    filter(None, [_norm(c.text) for c in ch if local(c.tag) in ("first-name", "middle-name", "last-name")])
                )
                if fio:
                    meta.authors.append(fio)
            elif name == "sequence":
                meta.series = _norm(ch.get("name"))
                meta.series_num = _norm(ch.get("number"))
            elif name == "genre":
                g = _norm(ch.text)
                if g:
                    meta.genres.append(g)
            elif name == "lang":
                meta.lang = _norm(ch.text)
            elif name == "annotation":
                parts: list[str] = []
                _collect_text(ch, parts, set())
                meta.annotation = _norm(" ".join(parts))
            elif name == "date":
                meta.year = _norm((ch.get("value") or ch.text or "")[:4]) or None
            elif name == "isbn":
                meta.isbn = _norm(ch.text)

    # обложка: <coverpage><image l:href="#cover.jpg"/>
    cover_ref = None
    for node in root.iter():
        if local(node.tag) == "coverpage":
            for im in node.iter():
                if "image" in local(im.tag):
                    for k, v in im.attrib.items():
                        if k.endswith("href"):
                            cover_ref = v.lstrip("#")
            break
    if cover_ref:
        for b in root.iter():
            if local(b.tag) == "binary" and b.get("id") == cover_ref:
                try:
                    meta.cover = base64.b64decode((b.text or "").strip())
                except Exception:
                    meta.cover = None
                break

    parts = []
    for b in root.iter():
        if local(b.tag) == "body":
            _collect_text(b, parts, FB2_SKIP)
    text = _norm(" ".join(parts)) or ""
    text = text.replace("\n ", "\n")
    return Extracted(meta, text, "fb2")


# ---------------------------------------------------------------- EPUB
def _opf_from_epub(zf: zipfile.ZipFile) -> str | None:
    try:
        data = zf.read("META-INF/container.xml")
    except KeyError:
        return None
    m = re.search(rb'full-path="([^"]+)"', data)
    return m.group(1).decode("utf-8") if m else None


def parse_epub(path: Path) -> Extracted:
    meta = Meta()
    try:
        zf = zipfile.ZipFile(path)
    except Exception as exc:
        return Extracted(Meta(), "", "none", f"epub not a zip: {exc}")
    with zf:
        opf_path = _opf_from_epub(zf)
        if not opf_path:
            return Extracted(Meta(), "", "none", "epub: no container.xml")
        base = opf_path.rsplit("/", 1)[0] + "/" if "/" in opf_path else ""
        try:
            opf = ET.fromstring(zf.read(opf_path))
        except Exception as exc:
            return Extracted(Meta(), "", "none", f"epub opf: {exc}")

        manifest: dict[str, tuple[str, str]] = {}
        spine: list[str] = []
        cover_id = None
        for node in opf.iter():
            name = local(node.tag)
            if name == "item":
                iid = node.get("id") or ""
                manifest[iid] = (node.get("href") or "", node.get("media-type") or "")
                if "cover-image" in (node.get("properties") or ""):
                    cover_id = iid
            elif name == "meta" and (node.get("name") or "").lower() == "cover":
                cover_id = node.get("content") or cover_id
            elif name == "itemref":
                spine.append(node.get("idref") or "")

        for node in opf.iter():
            name = local(node.tag)
            txt = _norm(node.text)
            if name == "title" and not meta.title:
                meta.title = txt
            elif name == "creator" and txt:
                meta.authors.append(txt)
            elif name == "language" and not meta.lang:
                meta.lang = txt
            elif name == "description" and not meta.annotation:
                meta.annotation = html_to_text(node.text or "") or txt
            elif name == "date" and not meta.year:
                meta.year = _norm((node.text or "")[:4])
            elif name == "identifier" and not meta.isbn and txt and re.search(r"97[89]", txt):
                meta.isbn = re.sub(r"[^0-9X]", "", txt)[:13]
            elif name == "subject":
                if txt:
                    meta.genres.append(txt)
            elif name == "meta":
                mname = (node.get("name") or "").lower()
                content = _norm(node.get("content"))
                if mname.endswith(":series"):        # распространённый в epub ключ серии
                    meta.series = content
                elif mname.endswith(":series_index"):
                    meta.series_num = content

        if cover_id and cover_id in manifest:
            href = manifest[cover_id][0]
            try:
                meta.cover = zf.read(base + href)
            except KeyError:
                meta.cover = None
        if meta.cover is None:  # запасной путь: первый image/* из манифеста
            for iid, (href, mtype) in manifest.items():
                if mtype.startswith("image/"):
                    try:
                        meta.cover = zf.read(base + href)
                    except KeyError:
                        continue
                    break

        parts: list[str] = []
        for idref in spine[:1500]:
            item = manifest.get(idref)
            if not item:
                continue
            href = item[0]
            try:
                raw = zf.read(base + href).decode("utf-8", "replace")
            except KeyError:
                continue
            parts.append(html_to_text(raw))
        text = _norm("\n\n".join(parts)) or ""
    return Extracted(meta, text, "epub-opf")


# ---------------------------------------------------------------- PDF
def parse_pdf(path: Path, max_pages: int = 600) -> Extracted:
    meta = Meta()
    try:
        from pypdf import PdfReader
    except ImportError:
        return Extracted(Meta(), "", "none", "pypdf не установлен")
    try:
        reader = PdfReader(str(path))
        info = reader.metadata or {}
    except Exception as exc:
        return Extracted(Meta(), "", "none", f"pdf open: {exc}")
    meta.title = _norm(getattr(info, "title", None))
    author = _norm(getattr(info, "author", None))
    if author:
        meta.authors = [a.strip() for a in re.split(r"[;,]| and ", author) if a.strip()]
    parts: list[str] = []
    note = None
    try:
        n = min(len(reader.pages), max_pages)
        for i in range(n):
            try:
                parts.append(reader.pages[i].extract_text() or "")
            except Exception:
                continue
    except Exception as exc:
        note = f"pdf pages: {exc}"
    text = _norm("\n".join(parts)) or ""
    if not text:
        note = (note + "; " if note else "") + "нет текстового слоя"
    return Extracted(meta, text, "pdf", note)


# ---------------------------------------------------------------- TXT / CBZ
def parse_txt(path: Path) -> Extracted:
    data = path.read_bytes()
    for enc in ("utf-8", "cp1251", "koi8-r", "utf-16"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("utf-8", "replace")
    if text.lstrip().startswith("<"):
        text = html_to_text(text)
    return Extracted(Meta(), _norm(text) or "", "txt")


def parse_cbz(path: Path) -> Extracted:
    meta = Meta()
    try:
        with zipfile.ZipFile(path) as zf:
            images = [n for n in zf.namelist() if n.lower().endswith((".jpg", ".jpeg", ".png"))]
            if images:
                meta.cover = zf.read(sorted(images)[0])
    except Exception:
        pass
    return Extracted(meta, "", "cbz")


# ---------------------------------------------------------------- MOBI/AZW3
def parse_mobi(path: Path) -> Extracted:
    """Минимум: заголовок и автор из EXTH. Текст не тянем — только карточка."""
    meta = Meta()
    try:
        data = path.read_bytes()[:400000]
    except Exception:
        return Extracted(meta, "", "none")
    try:
        name = data[:32].split(b"\x00")[0].decode("cp1252", "replace").strip()
        rec0 = int.from_bytes(data[78:86], "big")
        magic = data[rec0 + 16 : rec0 + 20]
        if magic not in (b"MOBI", b"EXTH"):
            return Extracted(meta, "", "none", "mobi: no MOBI header")
        if name:
            meta.title = _norm(name)
        title_off = int.from_bytes(data[rec0 + 84 : rec0 + 88], "big")
        title_len = int.from_bytes(data[rec0 + 88 : rec0 + 92], "big")
        if title_len and rec0 + title_off + title_len <= len(data):
            t = data[rec0 + title_off : rec0 + title_off + title_len].decode("utf-8", "replace")
            meta.title = _norm(t) or meta.title
    except Exception as exc:
        return Extracted(meta, "", "none", f"mobi: {exc}")
    return Extracted(meta, "", "mobi", "текст mobi не извлекается")


# ---------------------------------------------------------------- dispatch
def extract(path: Path) -> Extracted:
    fmt = path.suffix.lower().lstrip(".")
    if fmt == "fb2":
        return parse_fb2(path)
    if fmt == "epub":
        return parse_epub(path)
    if fmt == "pdf":
        return parse_pdf(path)
    if fmt == "txt":
        return parse_txt(path)
    if fmt == "cbz":
        return parse_cbz(path)
    if fmt in ("mobi", "azw3", "azw"):
        return parse_mobi(path)
    # djvu, cbr и прочее — карточка без текста
    return Extracted(Meta(), "", "none", f"{fmt}: только карточка")


# ---------------------------------------------------------------- имя файла
NAME_RE = [
    # Автор - Название (Серия #3)
    re.compile(r"^(?P<author>[^-]{2,80}?)\s+-\s+(?P<title>.+?)\s*\((?P<series>[^()#]+?)\s*#\s*(?P<num>\d+)\)\s*$"),
    # Автор - Название (1987)
    re.compile(r"^(?P<author>[^-]{2,80}?)\s+-\s+(?P<title>.+?)\s*\((?P<year>1[89]\d\d|20\d\d)\)\s*$"),
    # Автор - Название
    re.compile(r"^(?P<author>[^-]{2,80}?)\s+-\s+(?P<title>.+)$"),
]


def from_filename(path: Path) -> Meta:
    stem = re.sub(r"\s*\(\s*\d+\s*\)$", "", path.stem).strip()
    meta = Meta()
    for rx in NAME_RE:
        m = rx.match(stem)
        if m:
            author = _norm(m.group("author"))
            meta.title = _norm(m.group("title"))
            if author:
                meta.authors = [author]
            if m.groupdict().get("series"):
                meta.series = _norm(m.group("series"))
                meta.series_num = m.group("num")
            if m.groupdict().get("year"):
                meta.year = m.group("year")
            return meta
    meta.title = _norm(stem)
    return meta
