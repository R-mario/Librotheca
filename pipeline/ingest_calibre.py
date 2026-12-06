import os
import re
import shutil
import sqlite3
from typing import Dict, List

from utils import ASSETS_COVERS_DIR, LECTURAS_DIR, clean_isbn, slugify_filename


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    txt = re.sub(r"<br\s*/?>", "\n", raw, flags=re.IGNORECASE)
    txt = re.sub(r"</p>\s*<p[^>]*>", "\n\n", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def ingest_calibre(base_dir: str = LECTURAS_DIR) -> List[Dict]:
    cal_dir = os.path.join(base_dir, "Libros_calibre")
    db_path = os.path.join(cal_dir, "metadata.db")
    if not os.path.exists(db_path):
        return []

    os.makedirs(ASSETS_COVERS_DIR, exist_ok=True)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    cur = conn.cursor()

    books_raw = cur.execute("""
        SELECT b.id, b.title, b.author_sort, b.path, b.pubdate, b.has_cover,
               c.text AS synopsis
        FROM books b
        LEFT JOIN comments c ON c.book = b.id
    """).fetchall()

    # Authors
    authors_by_book: Dict[int, List[str]] = {}
    for bid, aname in cur.execute("""
        SELECT l.book, a.name
        FROM books_authors_link l JOIN authors a ON a.id = l.author
    """).fetchall():
        authors_by_book.setdefault(bid, []).append(aname)

    # Tags
    tags_by_book: Dict[int, List[str]] = {}
    for bid, tname in cur.execute("""
        SELECT l.book, t.name
        FROM books_tags_link l JOIN tags t ON t.id = l.tag
    """).fetchall():
        tags_by_book.setdefault(bid, []).append(tname)

    # Identifiers
    idents_by_book: Dict[int, Dict[str, str]] = {}
    for bid, itype, val in cur.execute("SELECT book, type, val FROM identifiers").fetchall():
        idents_by_book.setdefault(bid, {})[itype.lower()] = val

    # Languages
    lang_by_book: Dict[int, str] = {}
    for bid, lcode in cur.execute("""
        SELECT l.book, lang.lang_code
        FROM books_languages_link l JOIN languages lang ON lang.id = l.lang_code
    """).fetchall():
        lang_by_book[bid] = lcode

    conn.close()

    lang_iso3_to_2 = {"spa": "es", "eng": "en", "cat": "ca", "fra": "fr", "por": "pt", "ita": "it", "deu": "de", "lat": "la"}

    results: List[Dict] = []
    for bid, title, author_sort, rel_path, pubdate, has_cover, synopsis in books_raw:
        if not title or title == "Quick Start Guide":
            continue
        authors = authors_by_book.get(bid, [])
        author = ", ".join(authors) if authors else (author_sort or "")
        idents = idents_by_book.get(bid, {})
        isbn = clean_isbn(idents.get("isbn") or idents.get("ean") or "")

        cover_rel = None
        if has_cover and rel_path:
            src_cover = os.path.join(cal_dir, rel_path, "cover.jpg")
            if os.path.exists(src_cover):
                fname = f"cal_{bid}_{slugify_filename(title, 40)}.jpg"
                dst_cover = os.path.join(ASSETS_COVERS_DIR, fname)
                if not os.path.exists(dst_cover):
                    shutil.copy2(src_cover, dst_cover)
                cover_rel = f"assets/covers/{fname}"

        raw_lang = (lang_by_book.get(bid) or "").lower()
        lang = lang_iso3_to_2.get(raw_lang, raw_lang[:2] if raw_lang else None)

        results.append({
            "calibre_id": bid,
            "title": title.strip(),
            "author": author.strip(),
            "isbn": isbn,
            "goodreads_id": idents.get("goodreads"),
            "google_id": idents.get("google"),
            "synopsis": _strip_html(synopsis or ""),
            "tags": tags_by_book.get(bid, []),
            "language": lang,
            "cover_path": cover_rel,
        })

    return results
