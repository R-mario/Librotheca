import json
import os
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional

from match_books import _build_aliases, _find_matching_book
from utils import (
    COLOR_MAP_HEX,
    DATA_DIR,
    VAULT_BOOKS_DIR,
    VAULT_DIR,
    get_nonfiction_genres,
    load_json,
    save_json,
    slugify_filename,
)

MANUAL_EDITS_PATH = os.path.join(DATA_DIR, "manual_edits.json")
HIGHLIGHT_META_PATH = os.path.join(DATA_DIR, "highlight_meta.json")
DB_PATH = os.path.join(DATA_DIR, "library.db")
JSON_PATH = os.path.join(DATA_DIR, "library.json")

# Source-of-truth policy when reconciling manual web edits against newer Goodreads exports.
# Currently Goodreads prevails on core reading state; flipping to "web" later reverses precedence.
DEFAULT_SOURCE_OF_TRUTH = "goodreads"
GR_OWNED_FIELDS = ("shelf", "date_read", "my_review", "custom_shelves", "decimal_rating")
WEB_COMPLEMENTARY_FIELDS = ("platform", "private_notes", "primary_genre", "synopsis", "date_started", "language", "pages", "cover_path")

COLOR_LABEL_ES = {
    "yellow": "Amarillo",
    "green": "Verde",
    "blue": "Azul",
    "red": "Rojo",
    "pink": "Rosa",
    "none": "Sin color",
}


def _merge_private_notes(gr_notes: str, web_notes: str) -> str:
    gr_s = (gr_notes or "").strip()
    web_s = (web_notes or "").strip()
    if not web_s:
        return gr_s
    if not gr_s:
        return web_s
    if web_s in gr_s:
        return gr_s
    if gr_s in web_s:
        return web_s
    return f"{gr_s}\n\n---\n\n{web_s}"


def _valid_local_cover(rel_cover: str) -> Optional[str]:
    if not rel_cover:
        return None
    rel_norm = str(rel_cover).replace("\\", "/")
    abs_cov = os.path.join(os.path.dirname(DATA_DIR), rel_norm)
    return rel_norm if os.path.isfile(abs_cov) else None


def _is_same_gr_export(field_meta: Dict, gr_source: str) -> bool:
    """True when a web edit was made against the exact same Goodreads CSV currently being rebuilt."""
    return bool(gr_source and isinstance(field_meta, dict) and field_meta.get("gr_source") == gr_source)


def apply_manual_edits(
    books: List[Dict],
    *,
    gr_source: str = "",
    id_aliases: Optional[Dict[str, str]] = None,
    source_of_truth: str = DEFAULT_SOURCE_OF_TRUTH,
    report_out: Optional[Dict] = None,
) -> List[Dict]:
    """
    Reconcile user's manual books, web overrides, physical-book highlights, and reading-diary progress.

    When source_of_truth == "goodreads" (default):
      - Manual books that now exist in Goodreads are merged into the canonical Goodreads book (no duplicates),
        carrying over complementary fields, manual highlights, and reading-diary progress entries.
      - Former synthetic IDs (gpb:*, kobo:*, manual:*) are remapped via id_aliases so overrides/covers/notes
        are never orphaned when a book is later added to Goodreads.
      - On Goodreads books, Goodreads prevails on core state (shelf, date_read, custom_shelves, rating, non-empty
        review) whenever a newer Goodreads CSV is loaded, while preserving web-only complementary layers
        (covers, synopsis, private_notes, genre, language, platform, date_started, highlights, diary progress)
        and nuanced decimal refinements within 0.5★ of Goodreads' integer rating.
    """
    edits = load_json(MANUAL_EDITS_PATH, {"book_overrides": {}, "book_overrides_meta": {}, "manual_highlights": [], "manual_books": [], "manual_progress": []})
    overrides = edits.get("book_overrides", {}) or {}
    overrides_meta = edits.get("book_overrides_meta", {}) or {}
    man_hls = edits.get("manual_highlights", []) or []
    man_books = edits.get("manual_books", []) or []
    man_progs = edits.get("manual_progress", []) or []
    nf_set = get_nonfiction_genres()
    aliases = _build_aliases()

    reconcile_report = {
        "source_of_truth": source_of_truth,
        "manual_books_merged": [],
        "id_aliases_applied": [],
        "gr_prevailed": [],
        "orphaned_overrides": [],
    }

    by_id = {b["id"]: b for b in books}
    id_remap: Dict[str, str] = dict(id_aliases or {})

    # --- 1. Reconcile manual_books (match against Goodreads/Kobo/GPB to prevent duplicates) ---
    for mb in man_books:
        if not isinstance(mb, dict) or not mb.get("id"):
            continue
        mb_id = mb["id"]
        if mb_id in by_id:
            continue
        if mb_id in id_remap and id_remap[mb_id] in by_id:
            target = by_id[id_remap[mb_id]]
        else:
            mb_isbn = (mb.get("isbn13") or mb.get("isbn") or "").strip()
            target = _find_matching_book(
                mb.get("title") or "",
                mb.get("author") or "",
                mb_isbn,
                mb.get("goodreads_id"),
                books,
                aliases,
            )

        if target is not None:
            id_remap[mb_id] = target["id"]
            reconcile_report["manual_books_merged"].append({
                "manual_id": mb_id,
                "canonical_id": target["id"],
                "title": target["title"],
                "manual_shelf": mb.get("shelf"),
                "canonical_shelf": target.get("shelf"),
            })
            # Preserve complementary fields non-destructively while Goodreads prevails on core state
            carried_over = False
            if (mb.get("private_notes") or "").strip():
                merged_pn = _merge_private_notes(target.get("private_notes") or "", mb["private_notes"])
                if merged_pn != (target.get("private_notes") or "").strip():
                    target["private_notes"] = merged_pn
                    carried_over = True
            if (mb.get("my_review") or "").strip() and not (target.get("my_review") or "").strip():
                target["my_review"] = mb["my_review"].strip()
                carried_over = True
            if (mb.get("synopsis") or "").strip() and not (target.get("synopsis") or "").strip():
                target["synopsis"] = mb["synopsis"].strip()
                carried_over = True
            if mb.get("primary_genre") and not target.get("primary_genre"):
                target["primary_genre"] = mb["primary_genre"]
                target["is_fiction"] = 0 if mb["primary_genre"] in nf_set else 1
                carried_over = True
            if mb.get("date_started") and not target.get("date_started"):
                target["date_started"] = mb["date_started"]
                carried_over = True
            if mb.get("pages") and not target.get("pages"):
                target["pages"] = int(mb["pages"])
                carried_over = True
            if not target.get("cover_path") and mb.get("cover_path"):
                valid_cov = _valid_local_cover(mb["cover_path"])
                if valid_cov:
                    target["cover_path"] = valid_cov
                    carried_over = True
            if (
                mb.get("decimal_rating") is not None
                and target.get("my_rating")
                and target["my_rating"] > 0
                and target.get("decimal_rating") in (None, float(target["my_rating"]))
                and abs(float(mb["decimal_rating"]) - float(target["my_rating"])) <= 0.5
            ):
                target["decimal_rating"] = float(mb["decimal_rating"])
                carried_over = True
            if carried_over and "manual" not in (target.get("sources") or []):
                target.setdefault("sources", []).append("manual")
            if mb.get("shelf") and target.get("shelf") and mb["shelf"] != target["shelf"]:
                reconcile_report["gr_prevailed"].append({
                    "book_id": target["id"],
                    "title": target["title"],
                    "field": "shelf",
                    "web_value": mb["shelf"],
                    "goodreads_value": target["shelf"],
                    "reason": "manual_book_merged_into_goodreads",
                })
        else:
            b_copy = dict(mb)
            b_copy.setdefault("highlights", [])
            b_copy.setdefault("progress_updates", [])
            b_copy.setdefault("custom_shelves", [])
            b_copy.setdefault("genres", [b_copy["primary_genre"]] if b_copy.get("primary_genre") else [])
            b_copy.setdefault("sources", ["manual"])
            b_copy.setdefault("hc_moods", [])
            b_copy.setdefault("shelf", "to-read")
            if b_copy.get("is_fiction") is None and b_copy.get("primary_genre"):
                b_copy["is_fiction"] = 0 if b_copy["primary_genre"] in nf_set else 1
            books.append(b_copy)
            by_id[b_copy["id"]] = b_copy

    # A browser CSV can be newer than the server's copy. Restore only its
    # changes against that particular source, before applying explicit edits.
    web = edits.get("web_goodreads") or {}
    if _is_same_gr_export(web, gr_source):
        for orig_bid, changes in web.get("changes", {}).items():
            book = by_id.get(id_remap.get(orig_bid, orig_bid))
            if not book:
                continue
            book.update(changes)
            if "goodreads" not in book["sources"]:
                book["sources"].append("goodreads")
            if "average_rating" in changes and not any(book.get(k) for k in ("hc_rating", "gb_rating", "ol_rating")):
                book["consensus_rating"] = changes["average_rating"]
            if not book.get("decimal_rating"):
                book["rating_delta"] = None

    # --- 2. Apply book_overrides (with ID remapping + Goodreads-first conflict resolution) ---
    for orig_bid, ov in overrides.items():
        if not isinstance(ov, dict):
            continue
        bid = id_remap.get(orig_bid, orig_bid)
        if bid != orig_bid and bid in by_id:
            reconcile_report["id_aliases_applied"].append({
                "old_id": orig_bid,
                "canonical_id": bid,
                "title": by_id[bid]["title"],
            })
        if bid not in by_id:
            reconcile_report["orphaned_overrides"].append(orig_bid)
            continue

        b = by_id[bid]
        is_gr_book = "goodreads" in (b.get("sources") or [])
        ov_meta = overrides_meta.get(orig_bid) or overrides_meta.get(bid) or {}

        for field in (
            "platform", "my_review", "private_notes", "decimal_rating", "primary_genre",
            "synopsis", "date_started", "date_read", "shelf", "language", "pages", "cover_path",
            "custom_shelves", "dnf_reason", "dnf_page", "dnf_percent", "dnf_at", "paused_at",
            "paused_page", "paused_percent",
        ):
            if field not in ov or ov[field] is None:
                continue
            if field in ("dnf_reason", "dnf_page", "dnf_percent", "dnf_at", "paused_at", "paused_page", "paused_percent"):
                # Personal reading-state fields: always kept; "" means cleared.
                b[field] = ov[field] if ov[field] != "" else None
                continue
            if field == "custom_shelves" and not isinstance(ov[field], list):
                continue

            val = ov[field]
            field_meta = ov_meta.get(field) if isinstance(ov_meta, dict) else None
            same_gr = _is_same_gr_export(field_meta, gr_source)

            # A. Always-preserved complementary fields
            if field == "cover_path":
                valid_cov = _valid_local_cover(val)
                if valid_cov:
                    b["cover_path"] = valid_cov
                continue
            if field == "private_notes":
                if is_gr_book and source_of_truth == "goodreads" and not same_gr:
                    b["private_notes"] = _merge_private_notes(b.get("private_notes") or "", str(val))
                else:
                    b["private_notes"] = val
                continue
            if field in ("platform", "primary_genre", "synopsis", "date_started", "language"):
                b[field] = val
                if field == "language":
                    b["language_source"] = "manual"
                elif field == "primary_genre":
                    b["is_fiction"] = 0 if val in nf_set else 1
                continue
            if field == "pages":
                int_pg = int(val)
                if not is_gr_book or source_of_truth != "goodreads" or same_gr or not b.get("pages"):
                    b["pages"] = int_pg
                elif int(b["pages"]) != int_pg:
                    reconcile_report["gr_prevailed"].append({
                        "book_id": bid,
                        "title": b["title"],
                        "field": "pages",
                        "web_value": int_pg,
                        "goodreads_value": b["pages"],
                        "reason": "goodreads_source_of_truth",
                    })
                continue

            # B. Goodreads-owned core fields (shelf, date_read, my_review, custom_shelves, decimal_rating)
            if not is_gr_book or source_of_truth != "goodreads" or same_gr:
                b[field] = val
                continue

            # Goodreads is source of truth and this is a newer Goodreads export (or legacy override without gr_source)
            if field == "decimal_rating":
                gr_star = b.get("my_rating") or 0
                gr_dec = b.get("decimal_rating")
                web_dec = float(val)
                # Keep nuanced decimal precision (e.g. 4.5 for a 4★ Goodreads rating) as long as it agrees
                # with Goodreads' star rating within 0.5★ and Goodreads didn't supply a distinct decimal rating.
                if gr_star > 0 and gr_dec in (None, float(gr_star)) and abs(web_dec - float(gr_star)) <= 0.5:
                    b["decimal_rating"] = web_dec
                elif gr_dec != web_dec:
                    reconcile_report["gr_prevailed"].append({
                        "book_id": bid,
                        "title": b["title"],
                        "field": "decimal_rating",
                        "web_value": web_dec,
                        "goodreads_value": gr_dec,
                        "reason": "goodreads_source_of_truth",
                    })
                continue

            if field == "my_review":
                gr_rev = (b.get("my_review") or "").strip()
                web_rev = str(val).strip()
                if not gr_rev and web_rev:
                    # Never silently hide a review written only in Mi Libroteca when Goodreads has no review text
                    b["my_review"] = web_rev
                elif gr_rev and web_rev and gr_rev != web_rev:
                    reconcile_report["gr_prevailed"].append({
                        "book_id": bid,
                        "title": b["title"],
                        "field": "my_review",
                        "web_value": web_rev[:120],
                        "goodreads_value": gr_rev[:120],
                        "reason": "goodreads_source_of_truth",
                    })
                continue

            # shelf, date_read, custom_shelves -> Goodreads prevails
            if b.get(field) != val:
                reconcile_report["gr_prevailed"].append({
                    "book_id": bid,
                    "title": b["title"],
                    "field": field,
                    "web_value": val,
                    "goodreads_value": b.get(field),
                    "reason": "goodreads_source_of_truth",
                })

        if b.get("decimal_rating") and b.get("average_rating"):
            b["rating_delta"] = round(float(b["decimal_rating"]) - float(b["average_rating"]), 2)

    # --- 3. Merge manual highlights (additive, with ID remapping) ---
    for h in man_hls:
        orig_bid = h.get("book_id")
        bid = id_remap.get(orig_bid, orig_bid)
        if bid not in by_id:
            continue
        b = by_id[bid]
        h_copy = dict(h)
        h_copy["book_id"] = bid
        h_copy.setdefault("source", "manual")
        h_copy.setdefault("color", "yellow")
        h_copy.setdefault("color_hex", COLOR_MAP_HEX.get(h_copy["color"], "#fde096"))
        if h_copy.get("page_number") and b.get("pages"):
            h_copy["book_progress"] = round(min(1.0, max(0.0, h_copy["page_number"] / max(1, b["pages"]))), 4)
        replaced = False
        for i, existing in enumerate(b["highlights"]):
            if existing["id"] == h["id"]:
                b["highlights"][i] = h_copy
                replaced = True
                break
        if not replaced:
            b["highlights"].append(h_copy)
        if h_copy["source"] not in b["sources"]:
            b["sources"].append(h_copy["source"])

    # --- 4. Merge manual progress / diary updates (additive, with ID remapping) ---
    for p in man_progs:
        orig_bid = p.get("book_id")
        bid = id_remap.get(orig_bid, orig_bid)
        if bid not in by_id:
            continue
        b = by_id[bid]
        b.setdefault("progress_updates", [])
        if p["id"] not in {x["id"] for x in b["progress_updates"]}:
            p_copy = dict(p)
            p_copy["book_id"] = bid
            b["progress_updates"].append(p_copy)
            if p_copy.get("source") and p_copy["source"] not in b["sources"]:
                b["sources"].append(p_copy["source"])

    if isinstance(report_out, dict):
        report_out.clear()
        report_out.update(reconcile_report)

    hl_meta = load_json(HIGHLIGHT_META_PATH, {"favorites": {}, "tags": {}, "last_reviewed": {}})
    fav_map = hl_meta.get("favorites") or {}
    tag_map = hl_meta.get("tags") or {}
    rev_map = hl_meta.get("last_reviewed") or {}

    for b in books:
        for h in b.get("highlights") or []:
            h["is_favorite"] = 1 if (fav_map.get(h["id"]) or h.get("is_favorite")) else 0
            h["tags"] = tag_map.get(h["id"]) or h.get("tags") or []
            h["last_reviewed_at"] = rev_map.get(h["id"]) or h.get("last_reviewed_at") or ""
        b["highlights"].sort(
            key=lambda h: (
                h["book_progress"] if h.get("book_progress") is not None else 2.0,
                h.get("page_number") if h.get("page_number") is not None else 99999,
                h.get("created_at") or "",
            )
        )
        if b.get("progress_updates"):
            b["progress_updates"].sort(key=lambda p: p.get("created_at") or "")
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
        if b.get("decimal_rating") and b.get("average_rating"):
            b["rating_delta"] = round(float(b["decimal_rating"]) - float(b["average_rating"]), 2)

    return books


def build_sqlite(books: List[Dict], db_path: str = DB_PATH, meta: Dict = None):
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
            progress_count INTEGER DEFAULT 0,
            series_name TEXT,
            series_position REAL,
            series_total INTEGER,
            series_catalog TEXT,
            dnf_reason TEXT,
            dnf_page INTEGER,
            dnf_percent REAL,
            dnf_at TEXT,
            paused_at TEXT,
            paused_page INTEGER,
            paused_percent REAL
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
            tags TEXT DEFAULT '[]',
            last_reviewed_at TEXT DEFAULT ''
        );

        CREATE TABLE app_meta (
            key TEXT PRIMARY KEY,
            value TEXT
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

    hl_meta = load_json(HIGHLIGHT_META_PATH, {"favorites": {}, "tags": {}, "last_reviewed": {}})
    fav_map = hl_meta.get("favorites") or {}
    tag_map = hl_meta.get("tags") or {}
    rev_map = hl_meta.get("last_reviewed") or {}

    for b in books:
        cur.execute("""
            INSERT INTO books VALUES (
                ?,?,?,?,?,?,?,?,?,?,
                ?,?,?,?,?,?,?,?,?,?,
                ?,?,?,?,?,?,?,?,?,?,
                ?,?,?,?,?,?,?,?,?,?,
                ?,?,?,?,?,?,?,?,?,?,
                ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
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
            b.get("series_name"), b.get("series_position"), b.get("series_total"),
            json.dumps(b.get("series_catalog") or {}, ensure_ascii=False),
            b.get("dnf_reason") or None, b.get("dnf_page"), b.get("dnf_percent"),
            b.get("dnf_at") or None, b.get("paused_at") or None,
            b.get("paused_page"), b.get("paused_percent"),
        ))

        for h in b.get("highlights") or []:
            is_fav = 1 if (fav_map.get(h["id"]) or h.get("is_favorite")) else 0
            htags = tag_map.get(h["id"]) or h.get("tags") or []
            last_rev = rev_map.get(h["id"]) or h.get("last_reviewed_at") or ""
            cur.execute("""
                INSERT OR IGNORE INTO highlights VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                h["id"], b["id"], h["source"], h["quote"], h.get("note") or "",
                h.get("color") or "yellow", h.get("color_hex") or "#fde096",
                h.get("chapter") or "", h.get("page_number"), h.get("page_is_estimated", 0),
                h.get("book_progress"), h.get("created_at") or "", h.get("source_url"),
                is_fav, json.dumps(htags, ensure_ascii=False), last_rev,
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

    if meta is not None:
        cur.execute(
            "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)",
            ("pipeline_meta", json.dumps(meta, ensure_ascii=False)),
        )
    conn.commit()
    conn.close()
    for suffix in ("-wal", "-shm"):
        sidecar = db_path + suffix
        if os.path.exists(sidecar):
            try:
                os.remove(sidecar)
            except OSError:
                pass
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
    if meta is None:
        meta = {}
    match_report = meta.get("match_report") or {}
    reconcile_report: Dict = {}
    books = apply_manual_edits(
        books,
        gr_source=meta.get("goodreads_source") or "",
        id_aliases=match_report.get("id_aliases") or {},
        source_of_truth=meta.get("source_of_truth") or DEFAULT_SOURCE_OF_TRUTH,
        report_out=reconcile_report,
    )
    meta["reconcile_report"] = reconcile_report
    build_sqlite(books, DB_PATH, meta=meta)
    export_books = []
    for b in books:
        c = dict(b)
        c.pop("raw_tags", None)
        export_books.append(c)
    save_json(JSON_PATH, {"generated_at": datetime.now().isoformat(timespec="seconds"), "meta": meta, "books": export_books})
    build_markdown_vault(books)
    return books
