"""Imports are scoped to one open library. The source files are never archived."""
import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache

from catalog import catalog, plain
from ingest_goodreads import parse_goodreads_row
from utils import get_nonfiction_genres, load_json, load_taxonomy, norm_text, parse_human_date, stable_id, update_json


def valid_date(value):
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value).date().isoformat()
    except (ValueError, TypeError):
        return ""


@lru_cache(maxsize=1)
def _shelf_genres():
    return {norm_text(tag): genre for genre, tags in load_taxonomy()["macro_genres"].items()
            for tag in [genre, *tags]}


def csv_rows(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("El archivo está vacío.")
    text = text.lstrip("\ufeff")
    header = text.split("\n", 1)[0]
    delimiter = max((",", ";", "\t"), key=header.count)
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    reader.fieldnames = [(col or "").strip() for col in reader.fieldnames or []]
    return reader


def _parse_export(text, reviews, notes):
    reader = csv_rows(text)
    if not {"Title", "Author"}.issubset(reader.fieldnames):
        raise ValueError("Elige el CSV de Goodreads con las columnas Title y Author.")
    books = {}
    skipped = 0
    non_fiction = get_nonfiction_genres()
    tags = _shelf_genres()
    for row in reader:
        if None in row:
            raise ValueError(f"Hay columnas de más en la línea {reader.line_num}. Revisa el CSV.")
        if not reviews:
            row["My Review"] = ""
        if not notes:
            row["Private Notes"] = ""
        book = parse_goodreads_row(row, assume_defaults=False)
        gr_id = book["goodreads_id"]
        if not book["title"] or not book["author"] or (gr_id and not re.fullmatch(r"[0-9]{1,20}", gr_id)):
            skipped += 1
            continue
        if not gr_id:
            book["id"] = stable_id("gr_csv", book["title"].lower(), book["author"].lower())
        if book["id"] in books:
            skipped += 1
            continue
        if book["shelf"] not in ("read", "to-read", "currently-reading", "forgotten"):
            book["custom_shelves"].append(book["shelf"])
            book["shelf"] = "forgotten" if norm_text(book["shelf"]) in {
                "abandoned", "abandonados", "abandonado", "dnf", "did not finish"
            } else "to-read"
        book["date_read"] = valid_date(book["date_read"])
        book["date_added"] = valid_date(book["date_added"])
        book["date_started"] = valid_date(parse_human_date(row.get("Date Started") or ""))
        book["language_source"] = "edition" if book.get("language") else None
        book["consensus_rating"] = book["average_rating"]
        book["genres"] = list(dict.fromkeys(tags[norm_text(s)] for s in book.pop("raw_tags") if norm_text(s) in tags))
        book.pop("highlights")
        if book["genres"]:
            book["primary_genre"] = book["genres"][0]
            book["is_fiction"] = int(book["primary_genre"] not in non_fiction)
        books[book["id"]] = book
    if not books:
        raise ValueError("No hay libros con título y autor válidos en el archivo.")
    return books.values(), skipped, set(reader.fieldnames)


def _for_db(data):
    return {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
            for k, v in data.items()}


def insert_book(conn, book):
    """Insert a server-built record by name, also on migrated libraries."""
    data = _for_db(book)
    fields = ", ".join(data)
    placeholders = ", ".join("?" for _ in data)
    conn.execute(f"INSERT INTO books ({fields}) VALUES ({placeholders})", tuple(data.values()))


def _merge_book(old, new, overrides, columns):
    # Missing columns, disabled text imports and locally edited fields never erase data.
    changes = {}
    for key in ("goodreads_id", "isbn", "isbn13", "date_added", "date_read", "date_started",
                "pages", "original_pub_year", "year_published", "average_rating", "my_review", "private_notes"):
        if new.get(key) and key not in overrides:
            changes[key] = new[key]
    for key, column in (("shelf", "Exclusive Shelf"), ("custom_shelves", "Bookshelves"),
                        ("read_count", "Read Count"), ("my_rating", "My Rating"), ("decimal_rating", "My Rating")):
        if (key == "decimal_rating" and not new.get("my_review") and old.get("my_review") and
                old.get("my_rating") == new.get("my_rating") and old.get("decimal_rating")):
            continue
        if column in columns and key not in overrides:
            changes[key] = new[key]
    for key in ("language", "language_source"):
        if key not in overrides and new.get(key) and (not old.get(key) or old.get("language_source") == "catalog"):
            changes[key] = new[key]
    for key in ("publisher", "platform", "binding", "additional_authors"):
        if key not in overrides and new.get(key) and not old.get(key):
            changes[key] = new[key]
    if not old["primary_genre"] and new["primary_genre"] and "primary_genre" not in overrides:
        for key in ("genres", "primary_genre", "is_fiction"):
            changes[key] = new[key]
    changes["sources"] = sorted(set(old.get("sources") or []) | {"goodreads"})
    merged = {**old, **changes}
    dec, avg = merged["decimal_rating"], merged["average_rating"]
    changes["rating_delta"] = round(dec - avg, 2) if dec and avg else None
    if not any(old.get(k) for k in ("hc_rating", "gb_rating", "ol_rating")):
        changes["consensus_rating"] = avg
    if merged.get("pages"):
        changes["highlight_density"] = round(100 * (old.get("highlight_count") or 0) / merged["pages"], 2)
    return changes


def import_goodreads(conn, ctx, text, *, include_reviews=True, include_private_notes=False, preview=False):
    try:
        books, skipped, columns = _parse_export(text, include_reviews, include_private_notes)
    except csv.Error as exc:
        raise ValueError("El CSV está dañado o tiene un campo demasiado largo.") from exc
    if not preview:
        conn.execute("BEGIN IMMEDIATE")
    edits = load_json(ctx["manual_edits_path"], {})
    overrides = edits.get("book_overrides", {})
    # Keep browser imports separate from hand edits so the next upload is free
    # to update them. A rebuild from the same local CSV must not undo changes.
    local_source = ""
    if ctx["is_primary"] and not preview:
        meta = conn.execute("SELECT value FROM app_meta WHERE key = 'pipeline_meta'").fetchone()
        if meta:
            local_source = json.loads(meta[0] or "{}").get("goodreads_source") or ""
    web = edits.get("web_goodreads", {})
    deltas = web.get("changes", {}) if local_source and web.get("gr_source") == local_source else {}
    by_id, by_gr, manual, by_work = {}, {}, defaultdict(list), defaultdict(list)
    for row in conn.execute("SELECT * FROM books"):
        book = dict(row)
        book["sources"] = json.loads(book.get("sources") or "[]")
        by_id[book["id"]] = book
        if book.get("goodreads_id"):
            by_gr[str(book["goodreads_id"])] = book
        if "goodreads" not in book["sources"] or not book.get("goodreads_id"):
            manual[(plain(book["title"]), plain(book["author"]))].append(book)
            work = catalog().match(book)
            if work:
                by_work[work["key"]].append(book)
    imported = updated = 0
    shelves = Counter()
    seen = set()
    retained = {b["id"]: b for b in edits.get("manual_books", []) if b.get("id")}
    for b in books:
        old = by_id.get(b["id"]) or by_gr.get(b["goodreads_id"])
        if not old:
            matches = manual.get((plain(b["title"]), plain(b["author"])), [])
            if not matches and by_work:
                work = catalog().match(b)
                if work:
                    matches = by_work.get(work["key"], [])
            if len(matches) == 1:
                old = matches[0]
        bid = old["id"] if old else b["id"]
        if bid in seen:
            skipped += 1
            continue
        seen.add(bid)
        shelves[b["shelf"]] += 1
        if old:
            updated += 1
        else:
            imported += 1
        if preview:
            continue
        if old:
            changes = _merge_book(old, b, overrides.get(bid, {}), columns)
            db = _for_db(changes)
            setters = ", ".join(f"{key} = ?" for key in db)
            conn.execute(f"UPDATE books SET {setters} WHERE id = ?", (*db.values(), bid))
            if bid in retained:
                retained[bid].update(changes)
            elif local_source:
                # Derived fields and the list of sources are rebuilt by the pipeline.
                delta = {key: changes[key] for key, value in db.items() if old.get(key) != value
                         and key not in {"sources", "highlight_density", "consensus_rating", "rating_delta"}}
                if delta:
                    deltas.setdefault(bid, {}).update(delta)
        else:
            insert_book(conn, b)
            # The primary library can be rebuilt from disk. Retain web-only rows
            # alongside manual additions, for the existing pipeline reconciler.
            if ctx["is_primary"]:
                retained[bid] = b
    if not preview and ctx["is_primary"] and (retained or deltas):
        conn.commit()
        def _apply_edits(cur_edits):
            cur_retained = {b["id"]: b for b in cur_edits.get("manual_books", []) if b.get("id")}
            cur_retained.update(retained)
            cur_edits["manual_books"] = list(cur_retained.values())
            if deltas:
                cur_web = cur_edits.get("web_goodreads", {})
                cur_deltas = cur_web.get("changes", {}) if local_source and cur_web.get("gr_source") == local_source else {}
                for bid_k, delta_v in deltas.items():
                    cur_deltas.setdefault(bid_k, {}).update(delta_v)
                cur_edits["web_goodreads"] = {"gr_source": local_source, "changes": cur_deltas}
        update_json(ctx["manual_edits_path"], dict, _apply_edits)
    return {
        "imported": imported, "updated": updated, "skipped": skipped, "total": imported + updated,
        "shelves": dict(shelves), "reviews": sum(bool(b["my_review"]) for b in books),
        "private_notes": sum(bool(b["private_notes"]) for b in books),
        "undated": sum(b["shelf"] == "read" and not b["date_read"] for b in books),
    }
