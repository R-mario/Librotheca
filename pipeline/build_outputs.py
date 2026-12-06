import json
import os
import sqlite3
from datetime import datetime
from typing import Dict, List

from utils import (
    COLOR_MAP_HEX,
    DATA_DIR,
    VAULT_BOOKS_DIR,
    VAULT_DIR,
    load_json,
    save_json,
    slugify_filename,
)

MANUAL_EDITS_PATH = os.path.join(DATA_DIR, "manual_edits.json")
HIGHLIGHT_META_PATH = os.path.join(DATA_DIR, "highlight_meta.json")
DB_PATH = os.path.join(DATA_DIR, "library.db")
JSON_PATH = os.path.join(DATA_DIR, "library.json")

COLOR_LABEL_ES = {
    "yellow": "Amarillo",
    "green": "Verde",
    "blue": "Azul",
    "red": "Rojo",
    "pink": "Rosa",
    "none": "Sin color",
}


def apply_manual_edits(books: List[Dict]) -> List[Dict]:
    """Overlay user's manual physical-book highlights, notes, reviews, and platform edits."""
    edits = load_json(MANUAL_EDITS_PATH, {"book_overrides": {}, "manual_highlights": []})
    overrides = edits.get("book_overrides", {})
    man_hls = edits.get("manual_highlights", [])

    by_id = {b["id"]: b for b in books}
    for bid, ov in overrides.items():
        if bid not in by_id:
            continue
        b = by_id[bid]
        for field in ("platform", "my_review", "private_notes", "decimal_rating", "primary_genre", "synopsis", "date_read", "shelf", "language", "pages", "cover_path"):
            if field in ov and ov[field] is not None:
                if field == "cover_path":
                    rel_cov = str(ov[field]).replace("\\", "/")
                    abs_cov = os.path.join(os.path.dirname(DATA_DIR), rel_cov)
                    if os.path.isfile(abs_cov):
                        b["cover_path"] = rel_cov
                    continue
                b[field] = int(ov[field]) if field == "pages" else ov[field]
                if field == "language":
                    b["language_source"] = "manual"
                if field == "primary_genre":
                    nf_set = {"Filosofía", "Psicología y Ciencia Cognitiva", "Ciencia y Divulgación", "Política, Economía y Sociedad", "Historia y Memorias"}
                    b["is_fiction"] = 0 if ov[field] in nf_set else 1
        if "custom_shelves" in ov and isinstance(ov["custom_shelves"], list):
            b["custom_shelves"] = ov["custom_shelves"]
        if b.get("decimal_rating") and b.get("average_rating"):
            b["rating_delta"] = round(float(b["decimal_rating"]) - float(b["average_rating"]), 2)

    for h in man_hls:
        bid = h.get("book_id")
        if bid not in by_id:
            continue
        b = by_id[bid]
        existing_ids = {x["id"] for x in b["highlights"]}
        if h["id"] not in existing_ids:
            h_copy = dict(h)
            h_copy.setdefault("source", "manual")
            h_copy.setdefault("color", "yellow")
            h_copy.setdefault("color_hex", COLOR_MAP_HEX.get(h_copy["color"], "#fde096"))
            if h_copy.get("page_number") and b.get("pages"):
                h_copy["book_progress"] = round(min(1.0, max(0.0, h_copy["page_number"] / max(1, b["pages"]))), 4)
            b["highlights"].append(h_copy)
            if "manual" not in b["sources"]:
                b["sources"].append("manual")

    hl_meta = load_json(HIGHLIGHT_META_PATH, {"favorites": {}, "tags": {}})
    fav_map = hl_meta.get("favorites") or {}
    tag_map = hl_meta.get("tags") or {}

    for b in books:
        for h in b.get("highlights") or []:
            h["is_favorite"] = 1 if (fav_map.get(h["id"]) or h.get("is_favorite")) else 0
            h["tags"] = tag_map.get(h["id"]) or h.get("tags") or []
        b["highlights"].sort(
            key=lambda h: (
                h["book_progress"] if h.get("book_progress") is not None else 2.0,
                h.get("page_number") if h.get("page_number") is not None else 99999,
                h.get("created_at") or "",
            )
        )
        b["highlight_count"] = len(b["highlights"])
        b["note_count"] = sum(1 for h in b["highlights"] if (h.get("note") or "").strip())
        if b.get("pages") and b["pages"] > 0:
            b["highlight_density"] = round(b["highlight_count"] / (b["pages"] / 100.0), 2)
            for h in b["highlights"]:
                if h.get("source") == "kobo" and h.get("book_progress") is not None:
                    h["page_number"] = max(1, round(h["book_progress"] * b["pages"]))
                    h["page_is_estimated"] = 1
                elif h.get("source") == "gpb" and h.get("page_number"):
                    h["book_progress"] = round(min(1.0, max(0.0, h["page_number"] / max(1, b["pages"]))), 4)
            if b.get("reading_seconds") and b["reading_seconds"] >= 600:
                hours = b["reading_seconds"] / 3600.0
                pct = (b.get("kobo_percent_read") or 100.0) / 100.0
                pph = round((b["pages"] * max(0.1, pct)) / hours, 1)
                b["pages_per_hour"] = pph if 5.0 <= pph <= 180.0 else None
        else:
            b["highlight_density"] = 0.0
        b["progress_count"] = len(b.get("progress_updates") or [])

    return books


def build_sqlite(books: List[Dict], db_path: str = DB_PATH):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    tmp_db = db_path + ".tmp"
    if os.path.exists(tmp_db):
        os.remove(tmp_db)

    conn = sqlite3.connect(tmp_db)
    cur = conn.cursor()

    cur.executescript("""
        CREATE TABLE books (
            id TEXT PRIMARY KEY,
            goodreads_id TEXT,
            title TEXT NOT NULL,
            original_title TEXT,
            author TEXT NOT NULL,
            additional_authors TEXT,
            author_country TEXT,
            author_country_code TEXT,
            author_gender TEXT,
            language TEXT,
            language_source TEXT,
            isbn TEXT,
            isbn13 TEXT,
            publisher TEXT,
            binding TEXT,
            platform TEXT,
            shelf TEXT NOT NULL,
            custom_shelves TEXT,
            my_rating INTEGER DEFAULT 0,
            decimal_rating REAL,
            average_rating REAL,
            rating_delta REAL,
            pages INTEGER,
            year_published INTEGER,
            original_pub_year INTEGER,
            date_read TEXT,
            date_added TEXT,
            date_started TEXT,
            read_count INTEGER DEFAULT 0,
            my_review TEXT,
            private_notes TEXT,
            synopsis TEXT,
            primary_genre TEXT,
            genres TEXT,
            is_fiction INTEGER,
            cover_path TEXT,
            kobo_percent_read REAL,
            reading_seconds INTEGER DEFAULT 0,
            pages_per_hour REAL,
            highlight_count INTEGER DEFAULT 0,
            note_count INTEGER DEFAULT 0,
            highlight_density REAL DEFAULT 0,
            sources TEXT,
            -- Multi-platform community ratings & Hardcover sync
            hc_book_id INTEGER,
            hc_slug TEXT,
            hc_rating REAL,
            hc_ratings_count INTEGER DEFAULT 0,
            hc_user_book_id INTEGER,
            hc_user_rating REAL,
            hc_user_status TEXT,
            hc_moods TEXT,
            ol_rating REAL,
            ol_ratings_count INTEGER DEFAULT 0,
            gb_rating REAL,
            gb_ratings_count INTEGER DEFAULT 0,
            consensus_rating REAL,
            progress_count INTEGER DEFAULT 0
        );

        CREATE TABLE highlights (
            id TEXT PRIMARY KEY,
            book_id TEXT NOT NULL REFERENCES books(id),
            source TEXT NOT NULL,
            quote TEXT NOT NULL,
            note TEXT,
            color TEXT,
            color_hex TEXT,
            chapter TEXT,
            page_number INTEGER,
            page_is_estimated INTEGER DEFAULT 0,
            book_progress REAL,
            created_at TEXT,
            source_url TEXT,
            is_favorite INTEGER DEFAULT 0,
            tags TEXT DEFAULT '[]'
        );

        CREATE TABLE progress_updates (
            id TEXT PRIMARY KEY,
            book_id TEXT NOT NULL REFERENCES books(id),
            source TEXT NOT NULL,
            page INTEGER,
            percent INTEGER,
            note_text TEXT,
            created_at TEXT
        );

        CREATE INDEX idx_books_shelf ON books(shelf);
        CREATE INDEX idx_books_genre ON books(primary_genre);
        CREATE INDEX idx_books_date_read ON books(date_read);
        CREATE INDEX idx_hl_book ON highlights(book_id);
        CREATE INDEX idx_hl_color ON highlights(color);
        CREATE INDEX idx_hl_source ON highlights(source);
        CREATE INDEX idx_prog_book ON progress_updates(book_id);

        CREATE VIRTUAL TABLE highlights_fts USING fts5(
            highlight_id UNINDEXED,
            book_id UNINDEXED,
            book_title,
            author,
            quote,
            note,
            chapter
        );
    """)

    hl_meta = load_json(HIGHLIGHT_META_PATH, {"favorites": {}, "tags": {}})
    fav_map = hl_meta.get("favorites") or {}
    tag_map = hl_meta.get("tags") or {}

    for b in books:
        cur.execute("""
            INSERT INTO books VALUES (
                ?,?,?,?,?,?,?,?,?,?,
                ?,?,?,?,?,?,?,?,?,?,
                ?,?,?,?,?,?,?,?,?,?,
                ?,?,?,?,?,?,?,?,?,?,
                ?,?,?,?,?,?,?,?,?,?,
                ?,?,?,?,?,?,?
            )
        """, (
            b["id"], b.get("goodreads_id"), b["title"], b.get("original_title"),
            b["author"], b.get("additional_authors"), b.get("author_country"),
            b.get("author_country_code"), b.get("author_gender"), b.get("language"),
            b.get("language_source") or "edition",
            b.get("isbn"), b.get("isbn13"), b.get("publisher"), b.get("binding"),
            b.get("platform"), b["shelf"], json.dumps(b.get("custom_shelves") or [], ensure_ascii=False),
            b.get("my_rating", 0), b.get("decimal_rating"), b.get("average_rating"),
            b.get("rating_delta"), b.get("pages"), b.get("year_published"),
            b.get("original_pub_year"), b.get("date_read"), b.get("date_added"),
            b.get("date_started"), b.get("read_count", 0), b.get("my_review"),
            b.get("private_notes"), b.get("synopsis"), b.get("primary_genre"),
            json.dumps(b.get("genres") or [], ensure_ascii=False), b.get("is_fiction"),
            b.get("cover_path"), b.get("kobo_percent_read"), b.get("reading_seconds", 0),
            b.get("pages_per_hour"), b.get("highlight_count", 0), b.get("note_count", 0),
            b.get("highlight_density", 0.0), json.dumps(b.get("sources") or [], ensure_ascii=False),
            b.get("hc_book_id"), b.get("hc_slug"), b.get("hc_rating"), b.get("hc_ratings_count", 0),
            b.get("hc_user_book_id"), b.get("hc_user_rating"), b.get("hc_user_status"),
            json.dumps(b.get("hc_moods") or [], ensure_ascii=False),
            b.get("ol_rating"), b.get("ol_ratings_count", 0),
            b.get("gb_rating"), b.get("gb_ratings_count", 0),
            b.get("consensus_rating"), b.get("progress_count", 0),
        ))

        for h in b.get("highlights") or []:
            is_fav = 1 if (fav_map.get(h["id"]) or h.get("is_favorite")) else 0
            htags = tag_map.get(h["id"]) or h.get("tags") or []
            cur.execute("""
                INSERT OR IGNORE INTO highlights VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                h["id"], b["id"], h["source"], h["quote"], h.get("note") or "",
                h.get("color") or "yellow", h.get("color_hex") or "#fde096",
                h.get("chapter") or "", h.get("page_number"), h.get("page_is_estimated", 0),
                h.get("book_progress"), h.get("created_at") or "", h.get("source_url"),
                is_fav, json.dumps(htags, ensure_ascii=False),
            ))
            cur.execute("""
                INSERT INTO highlights_fts (highlight_id, book_id, book_title, author, quote, note, chapter)
                VALUES (?,?,?,?,?,?,?)
            """, (
                h["id"], b["id"], b["title"], b["author"], h["quote"],
                h.get("note") or "", h.get("chapter") or "",
            ))

        for p in b.get("progress_updates") or []:
            cur.execute("""
                INSERT OR IGNORE INTO progress_updates VALUES (?,?,?,?,?,?,?)
            """, (
                p["id"], b["id"], p.get("source", "goodreads_gdpr"),
                p.get("page"), p.get("percent"), p.get("note_text") or "",
                p.get("created_at") or "",
            ))

    conn.commit()
    conn.close()
    os.replace(tmp_db, db_path)


def _yaml_escape(val) -> str:
    if val is None or val == "":
        return '""'
    s = str(val).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{s}"'


def write_book_markdown(b: Dict) -> str:
    os.makedirs(VAULT_BOOKS_DIR, exist_ok=True)
    fname = slugify_filename(f"{b['title']} - {b['author']}", max_len=95) + ".md"
    out_path = os.path.join(VAULT_BOOKS_DIR, fname)

    tags_yaml = ", ".join(_yaml_escape(t) for t in (b.get("genres") or []))
    shelves_yaml = ", ".join(_yaml_escape(s) for s in (b.get("custom_shelves") or []))
    moods_yaml = ", ".join(_yaml_escape(m) for m in (b.get("hc_moods") or []))
    hours = round((b.get("reading_seconds") or 0) / 3600.0, 2) if b.get("reading_seconds") else ""

    lines = [
        "---",
        f"id: {_yaml_escape(b['id'])}",
        f"title: {_yaml_escape(b['title'])}",
        f"author: {_yaml_escape(b['author'])}",
        f"author_country: {_yaml_escape(b.get('author_country') or '')}",
        f"shelf: {_yaml_escape(b['shelf'])}",
        f"platform: {_yaml_escape(b.get('platform') or '')}",
        f"my_rating: {b.get('my_rating') or 0}",
        f"decimal_rating: {b['decimal_rating'] if b.get('decimal_rating') is not None else ''}",
        f"goodreads_avg: {b['average_rating'] if b.get('average_rating') is not None else ''}",
        f"hardcover_avg: {b['hc_rating'] if b.get('hc_rating') is not None else ''}",
        f"openlibrary_avg: {b['ol_rating'] if b.get('ol_rating') is not None else ''}",
        f"googlebooks_avg: {b['gb_rating'] if b.get('gb_rating') is not None else ''}",
        f"consensus_rating: {b['consensus_rating'] if b.get('consensus_rating') is not None else ''}",
        f"pages: {b['pages'] if b.get('pages') else ''}",
        f"original_pub_year: {b['original_pub_year'] if b.get('original_pub_year') else ''}",
        f"date_started: {_yaml_escape(b.get('date_started') or '')}",
        f"date_read: {_yaml_escape(b.get('date_read') or '')}",
        f"primary_genre: {_yaml_escape(b.get('primary_genre') or '')}",
        f"is_fiction: {'true' if b.get('is_fiction') == 1 else 'false'}",
        f"language: {_yaml_escape(b.get('language') or '')}",
        f"reading_hours: {hours}",
        f"highlights_count: {b.get('highlight_count', 0)}",
        f"notes_count: {b.get('note_count', 0)}",
        f"progress_updates_count: {b.get('progress_count', 0)}",
        f"genres: [{tags_yaml}]",
        f"moods: [{moods_yaml}]",
        f"custom_shelves: [{shelves_yaml}]",
        "---",
        "",
        f"# {b['title']}",
        f"**Autor:** {b['author']}" + (f" ({b['author_country']})" if b.get("author_country") else ""),
        "",
    ]

    if b.get("cover_path"):
        rel_cover = "../../" + b["cover_path"].replace("\\", "/")
        lines.append(f"![Portada]({rel_cover})")
        lines.append("")

    stars = "★" * (b.get("my_rating") or 0) + "☆" * (5 - (b.get("my_rating") or 0)) if b.get("my_rating") else "Sin puntuar"
    dec_str = f" ({b['decimal_rating']}/5)" if b.get("decimal_rating") and b["decimal_rating"] != b.get("my_rating") else ""
    comm_bits = []
    if b.get("average_rating"):
        comm_bits.append(f"Goodreads: {b['average_rating']}")
    if b.get("hc_rating"):
        comm_bits.append(f"Hardcover: {b['hc_rating']} ({b.get('hc_ratings_count', 0)} votos)")
    if b.get("ol_rating"):
        comm_bits.append(f"Open Library: {b['ol_rating']}")
    if b.get("gb_rating"):
        comm_bits.append(f"Google Books: {b['gb_rating']}")

    lines.extend([
        "| Campo | Detalle |",
        "| :--- | :--- |",
        f"| **Estado** | `{b['shelf']}` |",
        f"| **Tu Puntuación** | {stars}{dec_str} |",
        f"| **Puntuaciones Comunidad** | {' · '.join(comm_bits) if comm_bits else '—'} |",
        f"| **Formato / Plataforma** | {b.get('platform') or '—'} ({b.get('binding') or '—'}) |",
        f"| **Temática** | {b.get('primary_genre') or '—'} ({'Ficción' if b.get('is_fiction') == 1 else 'No ficción'}) |",
    ])
    if b.get("hc_moods"):
        lines.append(f"| **Atmósfera (Hardcover)** | {', '.join(b['hc_moods'])} |")
    lines.extend([
        f"| **Extensión** | {b.get('pages') or '—'} págs · Año original: {b.get('original_pub_year') or '—'} |",
        f"| **Fechas** | Inicio: {b.get('date_started') or '—'} · Fin: {b.get('date_read') or '—'}" + (f" · Tiempo Kobo: {hours} h" if hours else "") + " |",
        f"| **Subrayados / Notas / Diario** | {b.get('highlight_count', 0)} subrayados · {b.get('note_count', 0)} apuntes · {b.get('progress_count', 0)} updates |",
        "",
    ])

    links = []
    if b.get("goodreads_id"):
        links.append(f"[Goodreads](https://www.goodreads.com/book/show/{b['goodreads_id']})")
    if b.get("hc_slug"):
        links.append(f"[Hardcover](https://hardcover.app/books/{b['hc_slug']})")
    if links:
        lines.append(" · ".join(links))
        lines.append("")

    if b.get("synopsis"):
        lines.extend(["## Sinopsis", "", b["synopsis"], ""])

    if b.get("my_review"):
        lines.extend(["## Mi Reseña", "", b["my_review"], ""])

    if b.get("private_notes"):
        lines.extend(["## Notas Privadas", "", b["private_notes"], ""])

    progs = b.get("progress_updates") or []
    if progs:
        lines.extend([f"## Diario de Lectura · Progress Updates ({len(progs)})", ""])
        for p in progs:
            bits = []
            if p.get("created_at"):
                bits.append(p["created_at"].replace("T", " ")[:16])
            if p.get("page") is not None:
                bits.append(f"Pág. {p['page']}")
            if p.get("percent") is not None:
                bits.append(f"{p['percent']}%")
            head = " · ".join(bits)
            if (p.get("note_text") or "").strip():
                lines.append(f"- **{head}:** {p['note_text'].strip()}")
            else:
                lines.append(f"- *{head}*")
        lines.append("")

    hls = b.get("highlights") or []
    if hls:
        lines.extend([f"## Subrayados y Apuntes ({len(hls)})", ""])
        for h in hls:
            meta_bits = []
            col_lbl = COLOR_LABEL_ES.get(h.get("color", "yellow"), "Amarillo")
            meta_bits.append(f"Color: {col_lbl}")
            if h.get("chapter"):
                meta_bits.append(f"Cap.: {h['chapter']}")
            if h.get("page_number"):
                est = " (est.)" if h.get("page_is_estimated") else ""
                meta_bits.append(f"Pág. {h['page_number']}{est}")
            if h.get("created_at"):
                meta_bits.append(h["created_at"].replace("T", " "))
            meta_bits.append(h.get("source", "").upper())

            quote_lines = "\n".join(f"> {ql}" for ql in h["quote"].splitlines())
            lines.append(quote_lines)
            if (h.get("note") or "").strip():
                lines.append(f"\n**Apunte:** {h['note'].strip()}")
            link_part = f" · [Abrir en Play Libros]({h['source_url']})" if h.get("source_url") else ""
            lines.append(f"\n*{' · '.join(meta_bits)}{link_part}*")
            lines.append("")
            lines.append("---")
            lines.append("")

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return fname


def build_markdown_vault(books: List[Dict]):
    os.makedirs(VAULT_BOOKS_DIR, exist_ok=True)
    file_map = {}

    for b in books:
        fname = write_book_markdown(b)
        file_map[b["id"]] = fname

    read_books = [b for b in books if b["shelf"] == "read"]
    total_pages = sum(b.get("pages") or 0 for b in read_books)
    total_hl = sum(b.get("highlight_count") or 0 for b in books)
    total_notes = sum(b.get("note_count") or 0 for b in books)
    total_prog = sum(b.get("progress_count") or 0 for b in books)

    idx_lines = [
        "# Índice de Mi Biblioteca de Lecturas",
        "",
        f"*Generado automáticamente el {datetime.now().strftime('%Y-%m-%d %H:%M')}*",
        "",
        f"- **Total libros registrados:** {len(books)} ({len(read_books)} leídos)",
        f"- **Páginas totales leídas:** {total_pages:,}".replace(",", "."),
        f"- **Total subrayados:** {total_hl:,} · **Apuntes:** {total_notes:,} · **Progress updates:** {total_prog:,}".replace(",", "."),
        "",
        "## Libros más subrayados",
        "",
    ]
    for b in sorted(books, key=lambda x: x.get("highlight_count", 0), reverse=True)[:15]:
        if b.get("highlight_count", 0) == 0:
            break
        fn = file_map[b["id"]][:-3]
        idx_lines.append(f"- [[Libros/{fn}|{b['title']}]] — {b['author']} (**{b['highlight_count']}** subrayados, **{b['note_count']}** notas)")

    idx_lines.extend(["", "## Favoritos (5★)", ""])
    for b in sorted([x for x in read_books if x.get("my_rating") == 5], key=lambda x: x.get("date_read") or "", reverse=True):
        fn = file_map[b["id"]][:-3]
        idx_lines.append(f"- [[Libros/{fn}|{b['title']}]] — {b['author']} ({b.get('primary_genre') or '—'})")

    idx_lines.extend(["", "## Todos los Libros Leídos (por fecha)", ""])
    for b in sorted(read_books, key=lambda x: x.get("date_read") or "0000-00-00", reverse=True):
        fn = file_map[b["id"]][:-3]
        r_str = f"{b['decimal_rating']}/5" if b.get("decimal_rating") else "—"
        idx_lines.append(f"- `{b.get('date_read') or 'Sin fecha '}` · [[Libros/{fn}|{b['title']}]] — {b['author']} · **{r_str}** · {b.get('platform')}")

    with open(os.path.join(VAULT_DIR, "Índice_Biblioteca.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(idx_lines))


def build_all_outputs(books: List[Dict], meta: Dict):
    books = apply_manual_edits(books)
    build_sqlite(books, DB_PATH)
    export_books = []
    for b in books:
        c = dict(b)
        c.pop("raw_tags", None)
        export_books.append(c)
    save_json(JSON_PATH, {"generated_at": datetime.now().isoformat(timespec="seconds"), "meta": meta, "books": export_books})
    build_markdown_vault(books)
    return books
