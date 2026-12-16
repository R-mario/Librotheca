"""Read selected exports in memory, without connecting to the owner's devices or Drive."""
import csv
import html
import io
import json
import re
import sqlite3
import time
import zipfile
import zlib
from collections import defaultdict
from datetime import datetime

from catalog import plain
from ingest_goodreads_gdpr import _clean_utc_ts, _extract_book_title_from_activity, _parse_progress_marker
from ingest_gpb import GPBHtmlParser
from library_import import csv_rows
from utils import (COLOR_MAP_HEX, KOBO_COLOR_MAP, clean_isbn, norm_text,
                   norm_title_core, parse_human_date, stable_id, update_json)

MAX_UPLOAD = 48 * 1024 * 1024
MAX_EXPANDED = 128 * 1024 * 1024
MAX_ROWS = 50000


def _member(raw, names, max_size=MAX_UPLOAD):
    """Read one known file, never extract paths. Also handles Google Docs' web ZIP."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.filelist) > 5000:
            raise ValueError("El ZIP contiene demasiados archivos.")
        if "koboreader.sqlite" in names and any(
                f.filename.lower().endswith("koboreader.sqlite-wal") and f.file_size > 32 for f in z.filelist):
            raise ValueError("Esta copia de Kobo tiene cambios pendientes. Cierra el lector y vuelve a copiar la base de datos.")
        for name in names:
            for info in z.infolist():
                leaf = info.filename.split("/")[-1].lower()
                if leaf == name or (name.startswith(".") and leaf.endswith(name)):
                    if info.file_size > max_size or info.flag_bits & 1:
                        raise ValueError("Archivo comprimido demasiado grande o protegido.")
                    with z.open(info) as f:
                        data = f.read(max_size + 1)
                    if len(data) > max_size:
                        raise ValueError("Archivo demasiado grande.")
                    return data
    raise ValueError("No se encontró el archivo esperado en el ZIP.")


def _text(raw):
    try:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            return raw.decode("utf-16")
        return raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError("El archivo debe ser texto UTF-8.") from exc


def _kobo_rows(raw):
    if raw.startswith(b"PK"):
        raw = _member(raw, ["koboreader.sqlite"], MAX_EXPANDED)
    if not raw.startswith(b"SQLite format 3\0"):
        raise ValueError("Elige KoboReader.sqlite o un ZIP que lo contenga.")
    if raw[18:20] == b"\x02\x02":
        # A closed, checkpointed Kobo backup may still declare WAL. Switch only
        # the in-memory copy, as documented at sqlite.org/c3ref/deserialize.html.
        raw = raw[:18] + b"\x01\x01" + raw[20:]
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize(raw)
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("PRAGMA query_only = ON")
        db.execute("PRAGMA temp_store = MEMORY")
        end = time.monotonic() + 6
        db.set_progress_handler(lambda: int(time.monotonic() > end), 10000)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2 * 1024 * 1024)
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 1024 * 1024)
        # Only read the columns needed to associate annotations. Device account
        # details and other tables never become part of the library.
        tables = {r[1].lower() for r in db.execute("PRAGMA main.table_list") if r[2] == "table"}
        if not {"bookmark", "content"}.issubset(tables):
            raise ValueError("No se encontraron las tablas de anotaciones de Kobo.")
        keys = {r[1].lower() for r in db.execute("PRAGMA table_info(Bookmark)")}
        optional = [name if name.lower() in keys else "NULL" for name in ("DateCreated", "Color", "Hidden", "BookmarkID", "DateModified")]
        sql = f"""SELECT VolumeID, Text, Annotation, {','.join(optional)}
                  FROM Bookmark WHERE coalesce(Text, '') <> '' OR coalesce(Annotation, '') <> ''"""
        titles = {r[0]: (r[1], r[2]) for r in db.execute(
            "SELECT ContentID, Title, Attribution FROM content WHERE ContentType = 6 LIMIT 100000"
        )}
        for vol, quote, note, stamp, color, hidden, bookmark, modified in db.execute(sql):
            if str(hidden).lower() in ("true", "1"):
                continue
            title, author = titles.get(vol, ("", ""))
            yield {"title": title, "author": author, "quote": quote, "note": note, "volume": vol,
                   "bookmark": bookmark, "created_at": stamp or modified, "color": KOBO_COLOR_MAP.get(color, ("yellow", ""))[0]}
    except (sqlite3.Error, AttributeError) as exc:
        raise ValueError("No se pudo leer la copia de Kobo. Prueba a exportar las anotaciones en CSV.") from exc
    finally:
        db.close()


def _rows(source, raw):
    if source == "kobo":
        yield from _kobo_rows(raw)
    elif source == "gpb":
        if raw.startswith(b"PK"):
            raw = _member(raw, [".html", ".htm"])
        parser = GPBHtmlParser()
        text = _text(raw)
        # The Docs ZIP uses CSS classes, whereas Drive's HTML export uses inline styles.
        rules = dict(re.findall(r"\.([\w-]+)\s*\{([^{}]{1,2048})\}", text))
        if rules:
            def style(m):
                return 'style="' + ";".join(rules.get(k, "") for k in m[1].split()).replace('"', '') + '"'
            text = re.sub(r'class="([\w -]{1,180})"', style, text)
        parser.feed(text)
        parser.close()
        for row in parser.highlights:
            yield {**row, "title": parser.title, "author": parser.author}
    elif source == "goodreads":
        if raw.startswith(b"PK"):
            raw = _member(raw, ["notes.json", "notes.zip"])
        if raw.startswith(b"PK"):
            raw = _member(raw, ["notes.json"])
        data = json.loads(_text(raw))
        if isinstance(data, list) and len(data) > 1 and isinstance(data[1], dict) and "notes" in data[1]:
            data = data[1]
        entries = data.get("notes", []) if isinstance(data, dict) else data
        if not isinstance(entries, list):
            raise ValueError("El archivo de Goodreads no contiene una lista de notas.")
        for row in entries:
            if str(row.get("is_deleted")).lower() in ("yes", "true", "1"):
                continue
            note = html.unescape(row.get("note_text") or "").strip()
            if note and note != "(not provided)":
                title = (row.get("product") or "").strip()
                if title == "(not provided)":
                    title = ""
                alt = _extract_book_title_from_activity(row.get("activity"))
                page, percent = _parse_progress_marker(row.get("activity_name"))
                yield {"title": title or alt, "alt_title": alt, "page_number": page, "percent": percent,
                       "note": note, "created_at": _clean_utc_ts(row.get("created_at"))}
    elif source == "kindle":
        for block in re.split(r"(?m)^={5,}\s*$", _text(raw).replace("\r", "")):
            lines = block.strip().lstrip("\ufeff").splitlines()
            if len(lines) < 3:
                continue
            author = re.search(r"\s+\(([^()]+)\)\s*$", lines[0])
            title = lines[0][:author.start()] if author else lines[0]
            p = re.search(r"(?:page|página|pág\.)\s*(\d+)", lines[1], re.I)
            key = "note" if re.search(r"\b(nota|note)\b", lines[1], re.I) else "quote"
            yield {"title": title, "author": author[1] if author else "", key: "\n".join(lines[2:]), "page_number": p[1] if p else None,
                   "created_at": lines[1].split("|")[-1]}
    elif source == "ebook":
        for row in csv_rows(_text(raw)):
            cells = {norm_text(k): (v or "").strip() for k, v in row.items() if k}

            def first(*names):
                return next((cells[n] for n in names if cells.get(n)), "")

            yield {"title": first("title", "titulo", "libro", "book", "book title"),
                   "author": first("author", "autor"), "goodreads_id": first("book id", "goodreads id"),
                   "quote": first("quote", "text", "highlight", "cita", "texto", "subrayado"),
                   "note": first("note", "annotation", "nota", "comentario", "notes"),
                   "page_number": first("page", "page number", "pagina"), "color": first("color"),
                   "chapter": first("chapter", "capitulo"), "created_at": first("created at", "fecha", "date")}
    else:
        raise ValueError("Elige un formato de anotaciones.")


def _stamp(value):
    parsed = parse_human_date(str(value or ""))
    try:
        datetime.fromisoformat(parsed)
        return parsed
    except ValueError:
        return ""


def _same_author(author, other):
    a, b = plain(author).split(), plain(other).split()
    if not a or not b:
        return True
    if set(a) == set(b) or (len(a) == 1 and a[0] == b[-1]):
        return True
    return a[-1] == b[-1] and a[0][0] == b[0][0]


def build_book_index(conn):
    lookup = defaultdict(set)
    books = {}
    for book in conn.execute("SELECT id, title, original_title, author, goodreads_id, isbn, isbn13, pages, shelf, kobo_percent_read, reading_seconds, date_started, date_read, sources FROM books"):
        books[book["id"]] = book
        for field in ("title", "original_title"):
            for key in (plain(book[field]), norm_text(book[field]), norm_title_core(book[field])):
                if key:
                    lookup[key].add(book["id"])
        if book["goodreads_id"]:
            lookup["gr:" + str(book["goodreads_id"])].add(book["id"])
        for field in ("isbn", "isbn13"):
            key = clean_isbn(book[field] or "")
            if key:
                lookup["isbn:" + key].add(book["id"])
    return lookup, books


def resolve_book(row, lookup, books):
    gr_id = row.get("goodreads_id")
    if gr_id:
        candidates = lookup.get("gr:" + gr_id, set())
        if candidates:
            return next(iter(candidates)) if len(candidates) == 1 else None
    isbn = clean_isbn(row.get("isbn") or "")
    if isbn:
        candidates = lookup.get("isbn:" + isbn, set())
        if len(candidates) == 1:
            return next(iter(candidates))
    for title in (row.get("title"), row.get("alt_title")):
        for key in (plain(title), norm_text(title), norm_title_core(title)):
            candidates = {bid for bid in lookup.get(key, ())
                          if _same_author(row.get("author"), books[bid]["author"])}
            if len(candidates) == 1:
                return next(iter(candidates))
    return None


def import_annotations(conn, ctx, raw, source, book_id="", preview=False, allow_empty=False):
    if not raw:
        raise ValueError("El archivo está vacío.")
    lookup, books = build_book_index(conn)
    if book_id and book_id not in books:
        raise ValueError("Elige un libro de tu biblioteca.")
    if not books:
        raise ValueError("Añade primero los libros a tu biblioteca.")
    diary = source == "goodreads"
    table = "progress_updates" if diary else "highlights"
    unmatched = set()
    skipped = count = 0
    candidates = []
    volumes = set()
    # Parse file and resolve book matches BEFORE acquiring BEGIN IMMEDIATE write lock
    try:
        for i, row in enumerate(_rows(source, raw)):
            if i >= MAX_ROWS:
                raise ValueError("El archivo tiene demasiadas entradas.")
            quote, note = (row.get("quote") or "").strip(), (row.get("note") or "").strip()
            if not (quote or note):
                continue
            count += 1
            if book_id:
                # Never assign all the notes of a device or archive to a single book.
                key = row.get("volume") or row.get("goodreads_id") or plain(row.get("title"))
                if key:
                    volumes.add(key)
                if len(volumes) > 1:
                    raise ValueError("El archivo incluye varios libros. Elige «Detectar por título».")
            bid = book_id or resolve_book(row, lookup, books)
            if not bid:
                skipped += 1
                if len(unmatched) < 5:
                    unmatched.add((row.get("title") or "Sin título")[:120])
                continue
            book = books[bid]
            page = str(row.get("page_number") or "")
            page = int(page) if re.fullmatch(r"[1-9][0-9]{0,6}", page) else None
            stamp = _stamp(row.get("created_at"))
            uid = stable_id("import", source, bid, quote, note, page, stamp)
            # Match the identifiers used by the local pipeline, even when a
            # backup is imported before its next sync or from a second device.
            if diary and row.get("title"):
                uid = stable_id("gr_prog", norm_title_core(row["title"]), stamp[:16], note[:80])
            elif source == "gpb" and row.get("title"):
                uid = stable_id("gpb_hl", row["title"], quote[:60], str(page), stamp)
            elif source == "kobo" and row.get("bookmark"):
                uid = stable_id("kobo_hl", row["bookmark"])
            entry = {"id": uid, "book_id": bid, "source": source, "created_at": stamp}
            if diary:
                percent = row.get("percent")
                entry.update(source="goodreads_gdpr", note_text=note, page=page,
                             percent=percent if percent is not None and 0 <= percent <= 100 else None)
            else:
                color = row.get("color")
                if color not in COLOR_MAP_HEX:
                    color = "yellow"
                fraction = min(1.0, page / book["pages"]) if page and book["pages"] else None
                entry.update(quote=quote or "[Apunte personal]", note=note, chapter=row.get("chapter") or "",
                             color=color, color_hex=COLOR_MAP_HEX[color], page_number=page, page_is_estimated=0,
                             book_progress=fraction, source_url=None)
            candidates.append(entry)
    except (zipfile.BadZipFile, zlib.error, EOFError, csv.Error, json.JSONDecodeError, AttributeError, TypeError, RecursionError, RuntimeError) as exc:
        raise ValueError("No se pudo leer el archivo. Comprueba el formato seleccionado.") from exc
    if not count:
        if allow_empty:
            return {"imported": 0, "skipped": skipped, "duplicates": 0, "unmatched": sorted(unmatched),
                    "books": 0, "book_ids": [], "total": 0, "diary": diary}
        raise ValueError("No encontramos anotaciones en este archivo. Comprueba el formato.")
    if not preview:
        conn.execute("BEGIN IMMEDIATE")
    known = {r[0] for r in conn.execute(f"SELECT id FROM {table}")}
    duplicates = 0
    additions = []
    touched = set()
    for entry in candidates:
        uid = entry["id"]
        if uid in known:
            duplicates += 1
            continue
        known.add(uid)
        touched.add(entry["book_id"])
        additions.append(entry)
    if additions and not preview:
        fields = list(additions[0])
        conn.executemany(f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join(':'+k for k in fields)})", additions)
        if not diary:
            conn.executemany("""INSERT INTO highlights_fts
                (highlight_id, book_id, book_title, author, quote, note, chapter) VALUES (?,?,?,?,?,?,?)""",
                [(h["id"], h["book_id"], books[h["book_id"]]["title"], books[h["book_id"]]["author"],
                  h["quote"], h["note"], h["chapter"]) for h in additions])
        for bid in touched:
            sources = sorted(set(json.loads(books[bid]["sources"] or "[]")) | {source})
            conn.execute("""UPDATE books SET sources = ?,
                progress_count = (SELECT COUNT(*) FROM progress_updates WHERE book_id = books.id),
                highlight_count = (SELECT COUNT(*) FROM highlights WHERE book_id = books.id),
                note_count = (SELECT COUNT(*) FROM highlights WHERE book_id = books.id AND TRIM(note) <> '')
                WHERE id = ?""", (json.dumps(sources), bid))
            conn.execute("UPDATE books SET highlight_density = COALESCE(ROUND(100.0 * highlight_count / pages, 2), 0) WHERE id = ?", (bid,))
        conn.commit()
        if ctx["is_primary"]:
            key_name = "manual_progress" if diary else "manual_highlights"
            update_json(ctx["manual_edits_path"], dict, lambda e: e.setdefault(key_name, []).extend(additions))
    elif not preview:
        conn.commit()
    return {"imported": len(additions), "skipped": skipped, "duplicates": duplicates, "unmatched": sorted(unmatched),
            "books": len(touched), "book_ids": sorted(touched), "total": count, "diary": diary}
