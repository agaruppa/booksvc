#!/usr/bin/env python3
"""Собирает тестовую библиотеку в стиле Calibre: Автор/Название (id)/файлы + metadata.db."""
import sqlite3, shutil, sys
from pathlib import Path

SRC = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/dl")
DST = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/callib")

BOOKS = [
    (38, "Скляров Андрей", "Кровля. Современные материалы", "Кровельное дело", 1, ["fb2"]),
    (25667, "Скляров Андрей", "Кровельные работы", "Кровельное дело", 2, ["epub"]),
    (25677, "Скляров Андрей", "Монтаж кровли", "", 0, ["epub"]),
    (25663, "Скляров Андрей", "Ремонт плоских кровель", "Кровельное дело", 3, ["epub"]),
    (25662, "Иванов Пётр", "Гидроизоляция зданий", "", 0, ["epub"]),
    (25684, "Иванов Пётр", "Строительные конструкции", "Строитель", 5, ["epub"]),
    (25683, "Петров Сергей", "Дефекты кровли и их устранение", "", 0, ["epub"]),
    (90001, "Сидоров Иван", "Водосточные системы", "Кровля", 7, ["txt"]),
    (90002, "Сидоров Иван", "Снеговая нагрузка на кровлю", "", 0, ["txt"]),
]


def main():
    if DST.exists():
        shutil.rmtree(DST)
    DST.mkdir(parents=True)
    conn = sqlite3.connect(DST / "metadata.db")
    conn.executescript("""
        CREATE TABLE books(id INTEGER PRIMARY KEY, title TEXT, series_index REAL,
            author_sort TEXT, timestamp TEXT, pubdate TEXT, path TEXT);
        CREATE TABLE authors(id INTEGER PRIMARY KEY, name TEXT, sort TEXT);
        CREATE TABLE books_authors_link(book INTEGER, author INTEGER);
        CREATE TABLE series(id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE books_series_link(book INTEGER, series INTEGER);
        CREATE TABLE comments(book INTEGER, text TEXT);
        CREATE TABLE data(id INTEGER PRIMARY KEY, book INTEGER, format TEXT,
            uncompressed_size INTEGER, name TEXT);
        CREATE TABLE tags(id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE books_tags_link(book INTEGER, tag INTEGER);
    """)
    authors = {}
    for i, (bid, author, title, series, snum, fmts) in enumerate(BOOKS):
        if author not in authors:
            authors[author] = len(authors) + 1
            conn.execute("INSERT INTO authors VALUES(?,?,?)", (authors[author], author, author))
        rel = f"{author.replace(',', '')}/{title} ({bid})"
        conn.execute("INSERT INTO books VALUES(?,?,?,?,?,?,?)",
                     (bid, title, snum, author, "2020-01-01", "2019-05-05", rel))
        conn.execute("INSERT INTO books_authors_link VALUES(?,?)", (bid, authors[author]))
        if series:
            conn.execute("INSERT OR IGNORE INTO series VALUES(?,?)", (abs(hash(series)) % 100000, series))
            sid = conn.execute("SELECT id FROM series WHERE name=?", (series,)).fetchone()[0]
            conn.execute("INSERT INTO books_series_link VALUES(?,?)", (bid, sid))
        conn.execute("INSERT INTO comments VALUES(?,?)", (bid, f"Аннотация к книге «{title}». Про кровлю, материалы и монтаж."))

        folder = DST / author.replace(",", "") / f"{title} ({bid})"
        folder.mkdir(parents=True, exist_ok=True)
        for n, fmt in enumerate(fmts):
            src = SRC / f"{bid}.{fmt}"
            dst = folder / f"{title}.{fmt}"
            if src.exists():
                shutil.copy2(src, dst)
                conn.execute("INSERT INTO data(book,format,uncompressed_size,name) VALUES(?,?,?,?)",
                             (bid, fmt.upper(), dst.stat().st_size, title))
            else:
                text = (f"{title}\n\nГлава 1. Кровля и её элементы.\n\n"
                        f"В этой главе описано устройство кровли, мембраны, воронки, "
                        f"примыкания и узлы. Автор {author} разбирает типовые дефекты, "
                        f"протечки и способы их устранения на плоских кровлях.\n") * 20
                dst = folder / f"{title}.txt"
                dst.write_text(text, encoding="utf-8")
                conn.execute("INSERT INTO data(book,format,uncompressed_size,name) VALUES(?,?,?,?)",
                             (bid, "TXT", dst.stat().st_size, title))
    conn.commit()
    conn.close()
    n = sum(1 for _ in DST.rglob("*") if _.is_file())
    print(f"готово: {DST}, файлов {n}")


if __name__ == "__main__":
    main()
