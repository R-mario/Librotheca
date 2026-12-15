"""Imports are scoped to one open library. The source files are never archived."""
import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache

from catalog import catalog, plain
from ingest_goodreads import (bounded_number, clean_review_html, infer_initial_language, normalize_shelf_name,
                              parse_goodreads_row)
from utils import (clean_isbn, get_nonfiction_genres, load_json, load_taxonomy, norm_text, parse_human_date,
                   stable_id, update_json)

# CSV column that feeds each list/status field, per export. A missing column never erases data.
SOURCE_COLUMNS = {
    "goodreads": {"shelf": "Exclusive Shelf", "custom_shelves": "Bookshelves", "read_count": "Read Count",
                  "my_rating": "My Rating", "decimal_rating": "My Rating"},
    "storygraph": {"shelf": "Read Status", "custom_shelves": "Tags", "read_count": "Read Count",
                   "my_rating": "Star Rating", "decimal_rating": "Star Rating"},
}
STORYGRAPH_STATUS = {"read": "read", "to-read": "to-read", "currently-reading": "currently-reading",
                     "did-not-finish": "forgotten", "paused": "paused"}
STORYGRAPH_PACE = {"slow": "lento", "medium": "medio", "fast": "rapido"}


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


def detect_source(fieldnames):
    cols = set(fieldnames)
    if {"Title", "Authors", "Read Status"}.issubset(cols):
        return "storygraph"
    if {"Title", "Author"}.issubset(cols):
        return "goodreads"
    raise ValueError("Elige el CSV exportado de Goodreads o de StoryGraph.")


_DAY = r"\d{4}[/-]\d{1,2}[/-]\d{1,2}"
_DATE_RANGE = re.compile(rf"({_DAY})?\s*-\s*({_DAY})?")


def _storygraph_dates(row):
    """Return (date_started, date_read) for the reading that ends on Last Date Read.

    StoryGraph writes "Dates Read" as comma-separated "start-end" ranges or single dates."""
    last = valid_date(parse_human_date(row.get("Last Date Read") or ""))
    ranges = []
    for chunk in (row.get("Dates Read") or "").split(","):
        span = _DATE_RANGE.fullmatch(chunk.strip())
        start, end = span.groups("") if span else ("", chunk.strip())
        start, end = valid_date(parse_human_date(start)), valid_date(parse_human_date(end))
        if start or end:
            ranges.append((start, end))
    if not ranges:
        return "", last
    # The reading that ended on Last Date Read, else an unfinished one, else the latest.
    start, end = next((r for r in ranges if last and r[1] == last), None) or \
        next((r for r in ranges if not r[1]), None) or max(ranges, key=lambda r: r[1])
    return start, last or end


def parse_storygraph_row(row):
    """Map a StoryGraph export row onto the same record a Goodreads row produces."""
    title = (row.get("Title") or "").strip()
    authors = [re.sub(r"\s+", " ", a).strip() for a in (row.get("Authors") or "").split(",") if a.strip()]
    author = authors[0] if authors else ""
    isbn = clean_isbn(row.get("ISBN/UID") or "")
    stars = bounded_number(row.get("Star Rating")) or 0
    fmt = (row.get("Format") or "").strip().lower()
    platform = None
    if fmt:
        platform = "Audiolibro" if "audio" in fmt else "Digital" if fmt in ("digital", "ebook", "kindle") else "Físico"
    status = (row.get("Read Status") or "").strip().lower()
    tags = [normalize_shelf_name(t) for t in (row.get("Tags") or "").split(",") if t.strip()]
    pace = STORYGRAPH_PACE.get((row.get("Pace") or "").strip().lower())
    custom = sorted(set(tags + ([f"ritmo-{pace}"] if pace else [])))
    if status not in STORYGRAPH_STATUS and status:
        custom = sorted(set(custom + [status]))
    started, read = _storygraph_dates(row)
    moods = [m.strip().lower() for m in (row.get("Moods") or "").split(",") if m.strip()]
    return {
        "id": stable_id("storygraph", title.lower(), author.lower()),
        "goodreads_id": "", "title": title, "original_title": None, "author": author,
        "additional_authors": ", ".join(authors[1:]),
        "author_country": None, "author_country_code": None, "author_gender": None,
        "language": infer_initial_language(title, "", fallback=None),
        "isbn": isbn if len(isbn) == 10 else "", "isbn13": isbn if len(isbn) == 13 else "",
        "publisher": "", "binding": fmt.capitalize(), "platform": platform,
        "shelf": STORYGRAPH_STATUS.get(status, "to-read"), "custom_shelves": custom,
        "my_rating": int(round(stars)), "decimal_rating": stars or None,
        "average_rating": None, "rating_delta": None, "pages": None,
        "year_published": None, "original_pub_year": None,
        "date_read": read, "date_added": parse_human_date(row.get("Date Added") or ""), "date_started": started,
        "read_count": int(bounded_number(row.get("Read Count"), maximum=1000000) or 0),
        "my_review": clean_review_html(row.get("Review") or ""), "private_notes": "",
        "synopsis": "", "primary_genre": None, "genres": [], "is_fiction": None, "cover_path": None,
        "kobo_percent_read": None, "reading_seconds": 0, "pages_per_hour": None,
        "hc_moods": list(dict.fromkeys(moods)),
        "sources": ["storygraph"], "raw_tags": tags, "highlights": [],
    }


def _parse_export(text, reviews, notes):
    reader = csv_rows(text)
    source = detect_source(reader.fieldnames)
    books = {}
    skipped = 0
    non_fiction = get_nonfiction_genres()
    tags = _shelf_genres()
    for row in reader:
        if None in row:
            raise ValueError(f"Hay columnas de más en la línea {reader.line_num}. Revisa el CSV.")
        if not reviews:
            row["My Review"] = row["Review"] = ""
        if not notes:
            row["Private Notes"] = ""
        book = parse_storygraph_row(row) if source == "storygraph" else parse_goodreads_row(row, assume_defaults=False)
        gr_id = book["goodreads_id"]
        if not book["title"] or not book["author"] or (gr_id and not re.fullmatch(r"[0-9]{1,20}", gr_id)):
            skipped += 1
            continue
        if not gr_id and source == "goodreads":
            book["id"] = stable_id("gr_csv", book["title"].lower(), book["author"].lower())
        if book["id"] in books:
            skipped += 1
            continue
        if book["shelf"] not in ("read", "to-read", "currently-reading", "forgotten", "paused"):
            book["custom_shelves"].append(book["shelf"])
            book["shelf"] = "forgotten" if norm_text(book["shelf"]) in {
                "abandoned", "abandonados", "abandonado", "dnf", "did not finish"
            } else "to-read"
        book["date_read"] = valid_date(book["date_read"])
        book["date_added"] = valid_date(book["date_added"])
        if source == "goodreads":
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
    return books.values(), skipped, set(reader.fieldnames), source


def _for_db(data):
    return {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
            for k, v in data.items()}


def insert_book(conn, book):
    """Insert a server-built record by name, also on migrated libraries."""
    data = _for_db(book)
    fields = ", ".join(data)
    placeholders = ", ".join("?" for _ in data)
    conn.execute(f"INSERT INTO books ({fields}) VALUES ({placeholders})", tuple(data.values()))


def _merge_book(old, new, overrides, columns, source="goodreads"):
    # Missing columns, disabled text imports and locally edited fields never erase data.
    changes = {}
    for key in ("goodreads_id", "isbn", "isbn13", "date_added", "date_read", "date_started",
                "pages", "original_pub_year", "year_published", "average_rating", "my_review", "private_notes"):
        if new.get(key) and key not in overrides:
            changes[key] = new[key]
    for key, column in SOURCE_COLUMNS[source].items():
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
    old_moods = old.get("hc_moods")
    if isinstance(old_moods, str):
        old_moods = json.loads(old_moods or "[]")
    if new.get("hc_moods") and not old_moods and "hc_moods" not in overrides:
        changes["hc_moods"] = new["hc_moods"]
    if not old["primary_genre"] and new["primary_genre"] and "primary_genre" not in overrides:
        for key in ("genres", "primary_genre", "is_fiction"):
            changes[key] = new[key]
    changes["sources"] = sorted(set(old.get("sources") or []) | {source})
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
        books, skipped, columns, source = _parse_export(text, include_reviews, include_private_notes)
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
    by_id, by_gr, by_isbn, manual, by_work = {}, {}, {}, defaultdict(list), defaultdict(list)
    for row in conn.execute("SELECT * FROM books"):
        book = dict(row)
        book["sources"] = json.loads(book.get("sources") or "[]")
        by_id[book["id"]] = book
        if book.get("goodreads_id"):
            by_gr[str(book["goodreads_id"])] = book
        for key in ("isbn13", "isbn"):
            if book.get(key):
                by_isbn.setdefault(str(book[key]), book)
        # Goodreads rows carry their own id; StoryGraph rows only have title, author and ISBN.
        if source == "storygraph" or "goodreads" not in book["sources"] or not book.get("goodreads_id"):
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
        if not old and source == "storygraph":
            old = by_isbn.get(b["isbn13"]) or by_isbn.get(b["isbn"])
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
            changes = _merge_book(old, b, overrides.get(bid, {}), columns, source)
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
        "source": source,
        "imported": imported, "updated": updated, "skipped": skipped, "total": imported + updated,
        "shelves": dict(shelves), "reviews": sum(bool(b["my_review"]) for b in books),
        "private_notes": sum(bool(b["private_notes"]) for b in books),
        "undated": sum(b["shelf"] == "read" and not b["date_read"] for b in books),
    }
