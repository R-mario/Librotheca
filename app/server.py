import argparse
import concurrent.futures
import csv
import getpass
import io
import json
import mimetypes
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from collections import Counter, defaultdict
from datetime import datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(APP_DIR)
STATIC_DIR = os.path.join(APP_DIR, "static")
ASSETS_DIR = os.path.join(PROJECT_ROOT, "assets")
PIPELINE_DIR = os.path.join(PROJECT_ROOT, "pipeline")
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
CONFIG_DIR = os.path.join(PROJECT_ROOT, "config")
DB_PATH = os.path.join(DATA_DIR, "library.db")
JSON_PATH = os.path.join(DATA_DIR, "library.json")
MANUAL_EDITS_PATH = os.path.join(DATA_DIR, "manual_edits.json")
HIGHLIGHT_META_PATH = os.path.join(DATA_DIR, "highlight_meta.json")
USERS_DB_PATH = os.environ.get("BIBLIOTECA_USERS_DB") or os.path.join(DATA_DIR, "users.db")
USERS_DATA_DIR = os.environ.get("BIBLIOTECA_USERS_DATA_DIR") or os.path.join(DATA_DIR, "users")
SECRETS_PATH = os.environ.get("BIBLIOTECA_SECRETS_PATH") or os.path.join(CONFIG_DIR, "secrets.json")

MAX_JSON_BODY_BYTES = 8 * 1024 * 1024

sys.path.insert(0, PIPELINE_DIR)
sys.path.insert(0, APP_DIR)
from analytics_engine import (  # noqa: E402
    compute_activity_calendar,
    compute_gantt_reads,
    compute_monthly_timeline,
    compute_series,
    compute_wrapped,
    find_related_highlights,
)
from auth import (  # noqa: E402
    LOGIN_RATE_MAX_FAILURES,
    LOGIN_RATE_WINDOW_SECONDS,
    PBKDF2_ITERATIONS,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    AuthManager,
    hash_password,
    load_auth_config,
    parse_bool_env,
    verify_password,
)
from build_outputs import write_book_markdown  # noqa: E402
from cover_fetcher import fetch_cover_for_book, file_md5, is_cover_missing_or_placeholder  # noqa: E402
from enrich_ratings import HC_STATUS_MAP, fetch_hardcover_my_library, get_hardcover_token, hc_graphql  # noqa: E402
from goodreads_fetch import (  # noqa: E402
    fetch_synopsis_for_book,
    get_goodreads_reviews_cached,
    goodreads_reviews_url,
)
from ingest_goodreads import (  # noqa: E402
    clean_review_html,
    extract_decimal_rating,
    infer_initial_language,
    normalize_shelf_name,
)
from quote_context import get_quote_context, invalidate_catalog_cache  # noqa: E402
from recommender import compute_recommendations  # noqa: E402
from users import UserStore, get_library_stats, init_empty_library_db  # noqa: E402
from utils import (  # noqa: E402
    COLOR_MAP_HEX,
    clean_isbn,
    get_macro_genres,
    get_nonfiction_genres,
    load_json,
    parse_human_date,
    resolve_zlibrary_download_dir,
    save_json,
    stable_id,
)
from zlibrary_client import (  # noqa: E402
    ZLibraryError,
    download_epub_for_book,
    get_quota as get_zlibrary_quota,
    is_zlibrary_configured,
    search_epubs_for_book,
)

SHELF_TO_HC_STATUS = {
    "to-read": 1,
    "currently-reading": 2,
    "read": 3,
    "forgotten": 5,
}

_pipeline_lock = threading.Lock()
_pipeline_state = {
    "running": False,
    "started_at": None,
    "finished_at": None,
    "exit_code": None,
    "logs": [],
}

_covers_lock = threading.Lock()
_covers_states = {}


def _get_covers_state(scope_key: str) -> dict:
    st = _covers_states.get(scope_key)
    if st is None:
        st = {
            "running": False,
            "total": 0,
            "processed": 0,
            "updated": 0,
            "failed": 0,
            "started_at": None,
            "finished_at": None,
            "current_title": "",
            "recent": [],
            "updated_ids": [],
        }
        _covers_states[scope_key] = st
    return st


_cover_check_cache = {}
_cache_lock = threading.Lock()
_cache_version = 0
_analytics_cache = {}
_meta_cache = {}
_db_schema_lock = threading.Lock()
_db_schema_ready_mtime = {}
_trust_proxy = False
_zlibrary_dl_lock = threading.Lock()
_zlibrary_downloading_books = set()


def _build_highlight_context_payload(conn, hl_id: str, radius: int, can_write: bool, *, allow_local_ebooks: bool = True, allow_zlibrary: bool = True):
    hrow = conn.execute("SELECT * FROM highlights WHERE id = ?", (hl_id,)).fetchone()
    if not hrow:
        return None, ("Subrayado no encontrado", 404)
    hl = _row_to_hl(hrow)
    brow = conn.execute("SELECT * FROM books WHERE id = ?", (hl["book_id"],)).fetchone()
    if not brow:
        return None, ("Libro no encontrado", 404)
    book = _row_to_book(brow)

    book_hls = [
        _row_to_hl(r) for r in conn.execute("""
            SELECT id, quote, note, chapter, page_number, book_progress, source_url
            FROM highlights
            WHERE book_id = ?
            ORDER BY COALESCE(book_progress, 2.0), COALESCE(page_number, 99999), created_at
        """, (hl["book_id"],)).fetchall()
    ]
    prev_hl = None
    next_hl = None
    for idx, item in enumerate(book_hls):
        if item["id"] == hl_id:
            if idx > 0:
                prev_hl = book_hls[idx - 1]
            if idx + 1 < len(book_hls):
                next_hl = book_hls[idx + 1]
            break

    effective_progress = hl.get("book_progress")
    if effective_progress is None and hl.get("page_number") and book.get("pages"):
        try:
            effective_progress = max(0.0, min(1.0, float(hl["page_number"]) / max(1.0, float(book["pages"]))))
        except Exception:
            effective_progress = None

    if allow_local_ebooks:
        ctx = get_quote_context(
            book,
            hl.get("quote") or "",
            book_progress=effective_progress,
            radius=radius,
            chapter=hl.get("chapter"),
            source=hl.get("source"),
            book_highlights=book_hls,
            highlight_id=hl_id,
        )
    else:
        ctx = {
            "found": False,
            "reason": "no_local_ebook",
            "message": "El contexto del archivo EPUB local solo está disponible en la biblioteca principal.",
        }
    ctx["book_id"] = book.get("id")
    ctx["book_title"] = book.get("title")
    ctx["book_author"] = book.get("author") or ""
    ctx["source_url"] = hl.get("source_url") or ""
    ctx["neighbors"] = {"prev": prev_hl, "next": next_hl}
    missing_epub = (not ctx.get("found")) and ctx.get("reason") in ("no_local_ebook", "unsupported_format")
    mismatch_edition = (
        (not ctx.get("found") and ctx.get("reason") == "quote_not_found")
        or bool(ctx.get("approximate"))
        or ctx.get("match_mode") == "fuzzy_translation"
    )
    if can_write and allow_zlibrary:
        zlib_ready = is_zlibrary_configured()
        ctx["zlibrary_configured"] = zlib_ready
        ctx["can_download_zlibrary"] = bool(missing_epub)
        ctx["can_retry_zlibrary"] = bool(mismatch_edition and zlib_ready)
    else:
        ctx["zlibrary_configured"] = False
        ctx["can_download_zlibrary"] = False
        ctx["can_retry_zlibrary"] = False
    return ctx, None


def _invalidate_caches(db_path: str = None):
    global _cache_version
    with _cache_lock:
        _cache_version += 1
        if db_path:
            _analytics_cache.pop(db_path, None)
            _meta_cache.pop(db_path, None)
        else:
            _analytics_cache.clear()
            _meta_cache.clear()


def _db_mtime_ns(db_path: str = None) -> int:
    try:
        return os.stat(db_path or DB_PATH).st_mtime_ns
    except OSError:
        return 0


def _ensure_db_schema(conn, db_path: str = None, hl_meta_path: str = None):
    target_db = db_path or DB_PATH
    target_hl_meta = hl_meta_path or HIGHLIGHT_META_PATH
    mtime = _db_mtime_ns(target_db)
    if _db_schema_ready_mtime.get(target_db) == mtime and mtime:
        return
    with _db_schema_lock:
        if _db_schema_ready_mtime.get(target_db) == mtime and mtime:
            return
        # Keep SQLite in classic DELETE journal mode (single-file at rest).
        # WAL mode creates -wal/-shm mmap files that break on Google Drive for
        # Desktop (DriveFS) and other synced/virtual filesystems with
        # "database disk image is malformed".
        try:
            mode_row = conn.execute("PRAGMA journal_mode").fetchone()
            if mode_row and str(mode_row[0]).lower() == "wal":
                conn.execute("PRAGMA journal_mode=DELETE")
        except Exception:
            pass
        try:
            changed = False
            cols = {r[1] for r in conn.execute("PRAGMA table_info(highlights)").fetchall()}
            if cols and "last_reviewed_at" not in cols:
                conn.execute("ALTER TABLE highlights ADD COLUMN last_reviewed_at TEXT DEFAULT ''")
                hl_meta = load_json(target_hl_meta, {})
                for hid, ts in (hl_meta.get("last_reviewed") or {}).items():
                    conn.execute("UPDATE highlights SET last_reviewed_at = ? WHERE id = ?", (str(ts), hid))
                changed = True
            book_cols = {r[1] for r in conn.execute("PRAGMA table_info(books)").fetchall()}
            for col, ctype in (("series_name", "TEXT"), ("series_position", "REAL"), ("series_total", "INTEGER"), ("series_catalog", "TEXT")):
                if book_cols and col not in book_cols:
                    conn.execute(f"ALTER TABLE books ADD COLUMN {col} {ctype}")
                    changed = True
            has_app_meta = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_meta'"
            ).fetchone()
            if not has_app_meta:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS app_meta (
                        key TEXT PRIMARY KEY,
                        value TEXT
                    )
                """)
                changed = True
            if changed:
                conn.commit()
        except Exception:
            pass
        _db_schema_ready_mtime[target_db] = _db_mtime_ns(target_db)


def _get_meta_cached(conn, ctx: dict = None) -> dict:
    target_db = (ctx or {}).get("db_path") or DB_PATH
    is_primary = (ctx or {}).get("is_primary", True)
    db_sig = (_db_mtime_ns(target_db), _cache_version)
    with _cache_lock:
        ent = _meta_cache.get(target_db)
        if ent and ent["key"] == db_sig and ent["data"] is not None:
            return ent["data"]

    meta = None
    try:
        row = conn.execute("SELECT value FROM app_meta WHERE key = 'pipeline_meta'").fetchone()
        if row and row[0]:
            meta = json.loads(row[0])
    except Exception:
        meta = None

    if meta is None and is_primary and os.path.isfile(JSON_PATH):
        try:
            meta = load_json(JSON_PATH, {}).get("meta", {})
            # Persist into app_meta once so future reads never parse library.json
            if isinstance(meta, dict):
                try:
                    conn.execute(
                        "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('pipeline_meta', ?)",
                        (json.dumps(meta, ensure_ascii=False),),
                    )
                    conn.commit()
                except Exception:
                    pass
        except Exception:
            meta = {}

    meta = meta if isinstance(meta, dict) else {}
    with _cache_lock:
        _meta_cache[target_db] = {"key": (_db_mtime_ns(target_db), _cache_version), "data": meta}
    return meta


def _get_analytics_cached(conn, ctx: dict = None) -> dict:
    target_db = (ctx or {}).get("db_path") or DB_PATH
    sig = (_db_mtime_ns(target_db), _cache_version)
    with _cache_lock:
        ent = _analytics_cache.get(target_db)
        if ent and ent["key"] == sig and ent["data"] is not None:
            return ent["data"]
    data = _compute_analytics(conn)
    with _cache_lock:
        _analytics_cache[target_db] = {"key": (_db_mtime_ns(target_db), _cache_version), "data": data}
    return data


def _load_reading_goals(ctx: dict = None) -> dict:
    edits_path = (ctx or {}).get("manual_edits_path") or MANUAL_EDITS_PATH
    edits = load_json(edits_path, {})
    goals = edits.get("reading_goals")
    return goals if isinstance(goals, dict) else {}


def _is_bad_cover(cover_path):
    if not cover_path:
        return True
    key = str(cover_path).replace("\\", "/")
    cached = _cover_check_cache.get(key)
    if cached is not None:
        return cached
    bad = is_cover_missing_or_placeholder(key, app_root=PROJECT_ROOT)
    _cover_check_cache[key] = bad
    return bad


def _persist_book_synopsis(conn, book_id: str, synopsis: str, source: str = "", book: dict = None, ctx: dict = None):
    conn.execute("UPDATE books SET synopsis = ? WHERE id = ?", (synopsis, book_id))
    conn.commit()
    try:
        cache_path = os.path.join(PROJECT_ROOT, "cache", "api_cache.json")
        cache = load_json(cache_path, {"books": {}, "authors": {}})
        cache.setdefault("books", {})
        key = ((book or {}).get("isbn13") or book_id)
        ent = cache["books"].setdefault(key, {})
        ent["synopsis"] = synopsis
        if source:
            ent["synopsis_source"] = source
        ent["synopsis_checked"] = True
        save_json(cache_path, cache)
    except Exception:
        pass
    _invalidate_caches((ctx or {}).get("db_path"))
    try:
        _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
    except Exception:
        pass


def _persist_book_cover(conn, book_id: str, rel_cover_path: str, ctx: dict = None):
    conn.execute("UPDATE books SET cover_path = ? WHERE id = ?", (rel_cover_path, book_id))
    conn.commit()
    edits_path = (ctx or {}).get("manual_edits_path") or MANUAL_EDITS_PATH
    edits = load_json(edits_path, {"book_overrides": {}, "manual_highlights": []})
    edits.setdefault("book_overrides", {}).setdefault(book_id, {})["cover_path"] = rel_cover_path
    save_json(edits_path, edits)
    _cover_check_cache[rel_cover_path.replace("\\", "/")] = False
    _invalidate_caches((ctx or {}).get("db_path"))
    try:
        _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
    except Exception:
        pass


def _row_to_hl(row) -> dict:
    d = dict(row)
    try:
        d["tags"] = json.loads(d.get("tags") or "[]")
    except Exception:
        d["tags"] = []
    d["is_favorite"] = int(d.get("is_favorite") or 0)
    d.setdefault("last_reviewed_at", "")
    return d


def _conn(ctx: dict = None):
    target_db = (ctx or {}).get("db_path") or DB_PATH
    target_hl_meta = (ctx or {}).get("highlight_meta_path") or HIGHLIGHT_META_PATH
    if not os.path.isfile(target_db) and ctx and not ctx.get("is_primary", True):
        init_empty_library_db(target_db)
    c = sqlite3.connect(target_db, timeout=15.0)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=15000")
    _ensure_db_schema(c, target_db, target_hl_meta)
    return c


def _row_to_book(row) -> dict:
    d = dict(row)
    for jf in ("custom_shelves", "genres", "sources", "hc_moods"):
        try:
            d[jf] = json.loads(d.get(jf) or "[]")
        except Exception:
            d[jf] = []
    try:
        d["series_catalog"] = json.loads(d.get("series_catalog") or "{}")
    except Exception:
        d["series_catalog"] = {}
    return d


def _compute_analytics(conn) -> dict:
    cur = conn.cursor()
    books = [_row_to_book(r) for r in cur.execute("SELECT * FROM books").fetchall()]
    hls = [_row_to_hl(r) for r in cur.execute("""
        SELECT h.id, h.book_id, h.source, h.color, h.note, h.created_at, h.book_progress,
               h.is_favorite, h.tags, b.primary_genre, b.title, b.author
        FROM highlights h
        JOIN books b ON b.id = h.book_id
    """).fetchall()]
    progs = [dict(r) for r in cur.execute("SELECT * FROM progress_updates").fetchall()]

    read_books = [b for b in books if b["shelf"] == "read"]
    tbr_books = [b for b in books if b["shelf"] == "to-read"]

    # 1. Circadian matrix (7 days x 24 hours) from timestamps with HH:MM
    # day 0 = Lunes .. 6 = Domingo
    circadian = [[0 for _ in range(24)] for _ in range(7)]
    circadian_notes = [[0 for _ in range(24)] for _ in range(7)]
    hour_totals = [0] * 24
    ts_count = 0
    for h in hls:
        ts = h.get("created_at") or ""
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})", ts)
        if not m:
            continue
        try:
            dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
        except ValueError:
            continue
        dow = dt.weekday()
        hr = dt.hour
        circadian[dow][hr] += 1
        hour_totals[hr] += 1
        if (h.get("note") or "").strip():
            circadian_notes[dow][hr] += 1
        ts_count += 1

    # 2. Highlight color psychology (overall, by source, by genre, with note rate)
    color_counts = Counter()
    color_notes = Counter()
    color_by_source = defaultdict(lambda: Counter())
    color_by_genre = defaultdict(lambda: Counter())
    for h in hls:
        col = h.get("color") or "yellow"
        src = h.get("source") or "kobo"
        gen = h.get("primary_genre") or "Otros"
        color_counts[col] += 1
        if (h.get("note") or "").strip():
            color_notes[col] += 1
        color_by_source[src][col] += 1
        color_by_genre[gen][col] += 1

    # 3. Reading speed (pages/hour) from Kobo books
    speeds = [b["pages_per_hour"] for b in books if b.get("pages_per_hour")]
    avg_pph = round(sum(speeds) / len(speeds), 1) if speeds else 30.0
    speed_by_lang = defaultdict(list)
    speed_by_genre = defaultdict(list)
    for b in books:
        if b.get("pages_per_hour"):
            speed_by_lang[b.get("language") or "es"].append(b["pages_per_hour"])
            speed_by_genre[b.get("primary_genre") or "Otros"].append(b["pages_per_hour"])

    # 4. Anti-library (TBR) analytics
    tbr_pages = sum(b.get("pages") or 300 for b in tbr_books)
    tbr_hours_est = round(tbr_pages / max(10.0, avg_pph), 1)
    tbr_genres = Counter(b.get("primary_genre") or "Sin clasificar" for b in tbr_books)
    read_genres = Counter(b.get("primary_genre") or "Sin clasificar" for b in read_books)
    oldest_tbr = sorted(
        [b for b in tbr_books if b.get("date_added")],
        key=lambda x: x["date_added"]
    )[:8]

    # 5. Genre x Shelf constellation graph
    shelf_genre_links = Counter()
    for b in read_books:
        g = b.get("primary_genre") or "Otros"
        for s in (b.get("custom_shelves") or []):
            if s not in ("kobo-post-export", "solo-play-libros"):
                shelf_genre_links[(s, g)] += 1

    # 6. Book progress distribution (where in books do highlights happen? 10 deciles 0-10%..90-100%)
    progress_deciles = [0] * 10
    for h in hls:
        pr = h.get("book_progress")
        if pr is not None:
            idx = min(9, max(0, int(pr * 10)))
            progress_deciles[idx] += 1

    # 7. Multi-platform community ratings comparison & Hardcover moods
    mood_agg = defaultdict(lambda: {"count": 0, "rating_sum": 0.0, "rated": 0})
    hc_gr_diffs = []
    plat_avgs = {"me": [], "goodreads": [], "hardcover": [], "openlibrary": [], "googlebooks": []}
    for b in read_books:
        if b.get("decimal_rating"):
            plat_avgs["me"].append(b["decimal_rating"])
        if b.get("average_rating"):
            plat_avgs["goodreads"].append(b["average_rating"])
        if b.get("hc_rating"):
            plat_avgs["hardcover"].append(b["hc_rating"])
        if b.get("ol_rating"):
            plat_avgs["openlibrary"].append(b["ol_rating"])
        if b.get("gb_rating"):
            plat_avgs["googlebooks"].append(b["gb_rating"])
        if b.get("average_rating") and b.get("hc_rating") and (b.get("hc_ratings_count") or 0) >= 15:
            diff = round(b["hc_rating"] - b["average_rating"], 2)
            hc_gr_diffs.append({
                "id": b["id"], "title": b["title"], "author": b["author"],
                "gr": b["average_rating"], "hc": b["hc_rating"], "hc_votes": b["hc_ratings_count"],
                "me": b.get("decimal_rating"), "diff": diff,
            })
        for m in (b.get("hc_moods") or []):
            mood_agg[m]["count"] += 1
            if b.get("decimal_rating"):
                mood_agg[m]["rating_sum"] += b["decimal_rating"]
                mood_agg[m]["rated"] += 1

    moods_ranked = [
        {
            "mood": m,
            "count": v["count"],
            "avg_rating": round(v["rating_sum"] / v["rated"], 2) if v["rated"] else None,
        }
        for m, v in sorted(mood_agg.items(), key=lambda kv: -kv[1]["count"])[:14]
    ]
    hc_gr_diffs.sort(key=lambda x: abs(x["diff"]), reverse=True)

    # 8. Language comparison (Español vs Inglés vs Catalán...)
    lang_agg = defaultdict(lambda: {
        "count": 0, "pages": [], "ratings": [], "gr_ratings": [], "deltas": [],
        "pphs": [], "densities": [], "fiction": 0, "nonfiction": 0,
        "highlights": 0, "notes": 0, "reviews": 0, "confirmed": 0,
    })
    lang_by_year = defaultdict(lambda: Counter())
    lang_by_genre = defaultdict(lambda: Counter())
    for b in read_books:
        lg = (b.get("language") or "es").lower()
        st = lang_agg[lg]
        st["count"] += 1
        if b.get("pages"):
            st["pages"].append(b["pages"])
        if b.get("decimal_rating"):
            st["ratings"].append(b["decimal_rating"])
        if b.get("average_rating"):
            st["gr_ratings"].append(b["average_rating"])
        if b.get("rating_delta") is not None:
            st["deltas"].append(b["rating_delta"])
        if b.get("pages_per_hour"):
            st["pphs"].append(b["pages_per_hour"])
        if b.get("highlight_count", 0) > 0 and b.get("highlight_density"):
            st["densities"].append(b["highlight_density"])
        if b.get("is_fiction") == 0:
            st["nonfiction"] += 1
        else:
            st["fiction"] += 1
        st["highlights"] += b.get("highlight_count") or 0
        st["notes"] += b.get("note_count") or 0
        if (b.get("my_review") or "").strip():
            st["reviews"] += 1
        if b.get("language_source") in ("highlights", "review", "manual"):
            st["confirmed"] += 1
        yr = (b.get("date_read") or "")[:4]
        if yr.isdigit():
            lang_by_year[yr][lg] += 1
        lang_by_genre[b.get("primary_genre") or "Otros"][lg] += 1

    total_read_cnt = max(1, len(read_books))
    lang_summary = []
    for lg, st in sorted(lang_agg.items(), key=lambda kv: -kv[1]["count"]):
        lang_summary.append({
            "lang": lg,
            "count": st["count"],
            "pct": round(st["count"] / total_read_cnt * 100, 1),
            "total_pages": sum(st["pages"]),
            "avg_pages": round(sum(st["pages"]) / len(st["pages"])) if st["pages"] else None,
            "avg_rating": round(sum(st["ratings"]) / len(st["ratings"]), 2) if st["ratings"] else None,
            "avg_gr_rating": round(sum(st["gr_ratings"]) / len(st["gr_ratings"]), 2) if st["gr_ratings"] else None,
            "avg_delta": round(sum(st["deltas"]) / len(st["deltas"]), 2) if st["deltas"] else None,
            "avg_pph": round(sum(st["pphs"]) / len(st["pphs"]), 1) if st["pphs"] else None,
            "pph_books": len(st["pphs"]),
            "avg_density": round(sum(st["densities"]) / len(st["densities"]), 1) if st["densities"] else None,
            "nonfiction_pct": round(st["nonfiction"] / max(1, st["count"]) * 100, 1),
            "highlights": st["highlights"],
            "notes": st["notes"],
            "confirmed": st["confirmed"],
        })

    return {
        "circadian": {
            "matrix": circadian,
            "notes_matrix": circadian_notes,
            "hour_totals": hour_totals,
            "timestamped_highlights": ts_count,
        },
        "colors": {
            "counts": dict(color_counts),
            "notes": dict(color_notes),
            "by_source": {k: dict(v) for k, v in color_by_source.items()},
            "by_genre": {k: dict(v) for k, v in color_by_genre.items()},
        },
        "reading_speed": {
            "avg_pages_per_hour": avg_pph,
            "measured_books": len(speeds),
            "by_language": {k: round(sum(v) / len(v), 1) for k, v in speed_by_lang.items()},
            "by_genre": {k: round(sum(v) / len(v), 1) for k, v in speed_by_genre.items()},
        },
        "anti_library": {
            "count": len(tbr_books),
            "total_pages": tbr_pages,
            "estimated_hours": tbr_hours_est,
            "tbr_genres": dict(tbr_genres),
            "read_genres": dict(read_genres),
            "oldest_waiting": [
                {"id": b["id"], "title": b["title"], "author": b["author"], "date_added": b["date_added"], "pages": b["pages"]}
                for b in oldest_tbr
            ],
        },
        "progress_deciles": progress_deciles,
        "constellation": [
            {"shelf": s, "genre": g, "count": c}
            for (s, g), c in shelf_genre_links.most_common(40)
        ],
        "multi_ratings": {
            "averages": {k: (round(sum(v) / len(v), 2) if v else None) for k, v in plat_avgs.items()},
            "counts": {k: len(v) for k, v in plat_avgs.items()},
            "hc_vs_gr_divergences": hc_gr_diffs[:10],
            "moods": moods_ranked,
        },
        "language_comparison": {
            "summary": lang_summary,
            "by_year": {y: dict(c) for y, c in sorted(lang_by_year.items())},
            "by_genre": {g: dict(c) for g, c in sorted(lang_by_genre.items(), key=lambda kv: -sum(kv[1].values()))},
        },
        "activity_calendar": compute_activity_calendar(books, hls, progs),
        "monthly_timeline": compute_monthly_timeline(books),
        "wrapped": compute_wrapped(books, hls),
        "gantt_reads": compute_gantt_reads(books),
        "series": compute_series(books),
        "concept_tags": sorted({t for h in hls for t in (h.get("tags") or [])}),
        "favorites_count": sum(1 for h in hls if h.get("is_favorite")),
    }


def _sync_book_markdown_from_db(conn, book_id: str, ctx: dict = None):
    if ctx is not None and not ctx.get("sync_vault", True):
        return
    cur = conn.cursor()
    row = cur.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    if not row:
        return
    b = _row_to_book(row)
    b["highlights"] = [
        dict(r) for r in cur.execute("""
            SELECT * FROM highlights WHERE book_id = ?
            ORDER BY COALESCE(book_progress, 2.0), COALESCE(page_number, 99999), created_at
        """, (book_id,)).fetchall()
    ]
    b["progress_updates"] = [
        dict(r) for r in cur.execute("""
            SELECT * FROM progress_updates WHERE book_id = ?
            ORDER BY created_at
        """, (book_id,)).fetchall()
    ]
    write_book_markdown(b)


def _import_goodreads_csv_into_ctx(ctx: dict, csv_text: str) -> dict:
    if not isinstance(csv_text, str) or not csv_text.strip():
        raise ValueError("El archivo CSV está vacío")
    text = csv_text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "Title" not in reader.fieldnames or "Author" not in reader.fieldnames:
        raise ValueError("El CSV no parece un archivo de exportación de Goodreads (faltan columnas Title / Author)")

    conn = _conn(ctx)
    imported = 0
    updated = 0
    skipped = 0
    try:
        for row in reader:
            gr_id = (row.get("Book Id") or "").strip()
            title = (row.get("Title") or "").strip()
            author = re.sub(r"\s+", " ", (row.get("Author") or "").strip())
            if not title or not author:
                skipped += 1
                continue
            book_id = f"goodreads:{gr_id}" if gr_id else stable_id("gr_csv", title.lower(), author.lower())

            raw_rating_str = (row.get("My Rating") or "0").strip().replace(",", ".")
            try:
                raw_rating_float = float(raw_rating_str) if raw_rating_str else 0.0
            except ValueError:
                raw_rating_float = 0.0
            my_rating = int(round(raw_rating_float))
            avg_rating_str = (row.get("Average Rating") or "").strip().replace(",", ".")
            avg_rating = None
            if avg_rating_str:
                try:
                    pa = float(avg_rating_str)
                    if 0.0 < pa <= 5.0:
                        avg_rating = round(pa, 2)
                except ValueError:
                    pass
            pages_str = (row.get("Number of Pages") or "").strip()
            pages = int(float(pages_str)) if re.match(r"^\d+(\.\d+)?$", pages_str) else None
            year_pub_str = (row.get("Year Published") or "").strip()
            year_pub = int(year_pub_str) if year_pub_str.lstrip("-").isdigit() else None
            orig_pub_str = (row.get("Original Publication Year") or "").strip()
            orig_pub = int(orig_pub_str) if orig_pub_str.lstrip("-").isdigit() else None

            shelf = (row.get("Exclusive Shelf") or "read").strip() or "read"
            if shelf not in ("read", "currently-reading", "to-read", "forgotten"):
                shelf = "to-read"
            raw_shelves = [normalize_shelf_name(s) for s in (row.get("Bookshelves") or "").split(",") if s.strip()]
            custom_shelves = sorted(set(s for s in raw_shelves if s not in ("read", "to-read", "currently-reading", "forgotten")))

            review = clean_review_html(row.get("My Review") or "")
            private_notes = clean_review_html(row.get("Private Notes") or "")
            if raw_rating_float > 0 and raw_rating_float != int(raw_rating_float):
                dec_rating = raw_rating_float
            else:
                dec_rating = extract_decimal_rating(review, my_rating)
            rating_delta = round(dec_rating - avg_rating, 2) if (dec_rating and avg_rating) else None

            binding = (row.get("Binding") or "").strip()
            publisher = (row.get("Publisher") or "").strip()
            b_low = binding.lower()
            platform = "Digital" if ("kindle" in b_low or "ebook" in b_low) else "Físico"
            date_read = parse_human_date(row.get("Date Read") or "")
            date_added = parse_human_date(row.get("Date Added") or "") or datetime.now().strftime("%Y-%m-%d")
            try:
                read_count = int(row.get("Read Count") or 0)
            except ValueError:
                read_count = 1 if shelf == "read" else 0
            isbn = clean_isbn(row.get("ISBN") or "")
            isbn13 = clean_isbn(row.get("ISBN13") or "")
            lang = infer_initial_language(title, publisher)

            existing = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
            if existing:
                ex = _row_to_book(existing)
                merged_review = review or (ex.get("my_review") or "")
                merged_pn = private_notes or (ex.get("private_notes") or "")
                conn.execute(
                    """
                    UPDATE books SET
                        shelf = ?, custom_shelves = ?, my_rating = ?, decimal_rating = ?,
                        average_rating = COALESCE(?, average_rating), rating_delta = ?,
                        pages = COALESCE(?, pages), date_read = COALESCE(NULLIF(?, ''), date_read),
                        my_review = ?, private_notes = ?, read_count = ?
                    WHERE id = ?
                    """,
                    (
                        shelf, json.dumps(custom_shelves, ensure_ascii=False), my_rating, dec_rating,
                        avg_rating, rating_delta, pages, date_read or "",
                        merged_review, merged_pn, read_count, book_id,
                    ),
                )
                updated += 1
            else:
                conn.execute(
                    """
                    INSERT INTO books VALUES (
                        ?,?,?,?,?,?,?,?,?,?,
                        ?,?,?,?,?,?,?,?,?,?,
                        ?,?,?,?,?,?,?,?,?,?,
                        ?,?,?,?,?,?,?,?,?,?,
                        ?,?,?,?,?,?,?,?,?,?,
                        ?,?,?,?,?,?,?,?,?,?,?
                    )
                    """,
                    (
                        book_id, gr_id or None, title, None,
                        author, (row.get("Additional Authors") or "").strip() or None, None,
                        None, None, lang, "edition",
                        isbn or None, isbn13 or None, publisher or None, binding or None,
                        platform, shelf, json.dumps(custom_shelves, ensure_ascii=False),
                        my_rating, dec_rating, avg_rating, rating_delta,
                        pages, year_pub, orig_pub or year_pub,
                        date_read, date_added, "", read_count,
                        review, private_notes, "", None,
                        "[]", 1, None, None, 0, None,
                        0, 0, 0.0, json.dumps(["goodreads"], ensure_ascii=False),
                        None, None, None, 0, None, None, None, "[]",
                        None, 0, None, 0, avg_rating, 0,
                        None, None, None, "{}",
                    ),
                )
                imported += 1
        conn.commit()
    finally:
        conn.close()
    _invalidate_caches(ctx.get("db_path"))
    return {"imported": imported, "updated": updated, "skipped": skipped, "total": imported + updated}


USER_STORE = UserStore(USERS_DB_PATH, DATA_DIR, USERS_DATA_DIR)
AUTH = AuthManager()
AUTH.bind_user_store(USER_STORE)


def _safe_join_under(base_dir: str, rel_path: str):
    if not rel_path or "\x00" in rel_path:
        return None
    rel_clean = rel_path.replace("\\", "/").lstrip("/")
    if not rel_clean:
        return None
    base_real = os.path.realpath(base_dir)
    full_real = os.path.realpath(os.path.join(base_real, rel_clean))
    try:
        if os.path.commonpath([base_real, full_real]) != base_real:
            return None
    except ValueError:
        return None
    if not os.path.isfile(full_real):
        return None
    return full_real


def _sanitize_book_for_visitor(book: dict) -> dict:
    if not book:
        return book
    clean = dict(book)
    clean["private_notes"] = ""
    return clean


def _load_auth_config(args) -> dict:
    return load_auth_config(args, SECRETS_PATH, load_json)


class LibraryHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Quiet clean logging
        pass

    def _send_security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")

    def _is_https_request(self) -> bool:
        xfp = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        return xfp == "https"

    def _client_key(self) -> str:
        peer = self.client_address[0] if self.client_address else "unknown"
        if _trust_proxy or peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            xff = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if xff:
                return xff
        return peer

    def _get_session_cookie(self) -> str:
        raw_cookie = self.headers.get("Cookie")
        if not raw_cookie:
            return ""
        jar = SimpleCookie()
        try:
            jar.load(raw_cookie)
        except Exception:
            return ""
        morsel = jar.get(SESSION_COOKIE_NAME)
        return morsel.value if morsel else ""

    def _auth_state(self) -> dict:
        return AUTH.resolve_state(self._get_session_cookie())

    def _build_session_cookie_header(self, value: str, max_age: int) -> str:
        parts = [
            f"{SESSION_COOKIE_NAME}={value}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={max_age}",
        ]
        if self._is_https_request():
            parts.append("Secure")
        return "; ".join(parts)

    def _check_same_origin(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        try:
            origin_host = urllib.parse.urlparse(origin).netloc.lower()
        except Exception:
            return False
        if not origin_host:
            return False
        allowed = set()
        for hdr in ("Host", "X-Forwarded-Host"):
            val = self.headers.get(hdr) or ""
            for part in val.split(","):
                h = part.strip().lower()
                if h:
                    allowed.add(h)
        return origin_host in allowed

    def _require_read(self) -> bool:
        st = self._auth_state()
        if not st["can_read"]:
            self._send_json(
                {"error": "Se requiere contraseña de acceso", "auth_required": True},
                401,
            )
            return False
        return True

    def _require_write(self) -> bool:
        if not self._check_same_origin():
            self._send_json({"error": "Origen de petición no permitido"}, 403)
            return False
        st = self._auth_state()
        if not st["can_write"]:
            msg = (
                "Modo solo lectura: inicia sesión para hacer cambios"
                if (st.get("login_available") or st.get("admin_login_available"))
                else "Modo solo lectura: los cambios están deshabilitados"
            )
            self._send_json(
                {
                    "error": msg,
                    "read_only": True,
                    "admin_login_available": st["admin_login_available"],
                },
                403,
            )
            return False
        return True

    def _require_admin(self, *, write_op: bool = False) -> bool:
        if write_op and not self._check_same_origin():
            self._send_json({"error": "Origen de petición no permitido"}, 403)
            return False
        st = self._auth_state()
        if not (st.get("is_admin") and st.get("can_write")):
            self._send_json({"error": "Acceso de administrador requerido"}, 403)
            return False
        return True

    def _resolve_library_context(self, qs: dict = None, *, for_write: bool = False):
        auth = self._auth_state()
        cur_user = auth.get("user")
        if for_write:
            if cur_user is not None:
                st = USER_STORE.resolve_storage(cur_user)
                st["owner"] = cur_user
            else:
                st = USER_STORE.resolve_storage(None)
                st["owner"] = USER_STORE.get_primary_user()
            st["can_write_target"] = bool(auth.get("can_write"))
            st["is_viewing_other"] = False
            st["is_admin"] = bool(auth.get("is_admin"))
            st["library_private"] = False
            return st, None

        requested_u = ""
        if isinstance(qs, dict):
            requested_u = (qs.get("u", [""])[0] or "").strip().lower()
        if not requested_u:
            requested_u = (self.headers.get("X-Library-User") or "").strip().lower()

        if requested_u:
            target = USER_STORE.get_user_by_username(requested_u)
            if not target or not target.get("is_active"):
                return None, ("Biblioteca de usuario no encontrada", 404)
            is_self = bool(cur_user and cur_user["id"] == target["id"]) or (
                target["is_primary"] and cur_user is None and auth.get("role") in ("local", "admin")
            )
            if not (target.get("library_public") or is_self or auth.get("is_admin")):
                return None, ("Esta biblioteca es privada", 403)
            st = USER_STORE.resolve_storage(target)
            st["owner"] = {
                "id": target["id"],
                "username": target["username"],
                "display_name": target["display_name"],
                "is_primary": bool(target["is_primary"]),
                "library_public": bool(target["library_public"]),
            }
            st["can_write_target"] = bool(auth.get("can_write") and is_self)
            st["is_viewing_other"] = not is_self
            st["is_admin"] = bool(auth.get("is_admin"))
            st["library_private"] = False
            return st, None

        if cur_user is not None:
            st = USER_STORE.resolve_storage(cur_user)
            st["owner"] = cur_user
            st["can_write_target"] = bool(auth.get("can_write"))
            st["is_viewing_other"] = False
            st["is_admin"] = bool(auth.get("is_admin"))
            st["library_private"] = False
            return st, None

        # Unauthenticated guest, legacy viewer, legacy admin, or local open mode -> primary library
        primary = USER_STORE.get_primary_user()
        st = USER_STORE.resolve_storage(primary)
        st["owner"] = (
            {
                "id": primary["id"],
                "username": primary["username"],
                "display_name": primary["display_name"],
                "is_primary": True,
                "library_public": bool(primary["library_public"]),
            }
            if primary
            else None
        )
        is_private_for_guest = bool(
            primary is not None
            and not primary.get("library_public")
            and auth.get("role") == "guest"
        )
        st["can_write_target"] = bool(auth.get("can_write"))
        st["is_viewing_other"] = not bool(auth.get("can_write"))
        st["is_admin"] = bool(auth.get("is_admin"))
        st["library_private"] = is_private_for_guest
        return st, None

    def _send_json(self, payload, status=200, extra_headers=None):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path: str, no_cache: bool = False, extra_headers=None):
        if not path or not os.path.isfile(path):
            self.send_error(404, "Not found")
            return
        st = os.stat(path)
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self._send_security_headers()
            self.send_header("ETag", etag)
            if no_cache:
                self.send_header("Cache-Control", "no-cache, must-revalidate")
            for k, v in (extra_headers or []):
                self.send_header(k, v)
            self.end_headers()
            return
        ctype, _ = mimetypes.guess_type(path)
        if not ctype:
            if path.endswith(".webmanifest") or path.endswith("manifest.json"):
                ctype = "application/manifest+json"
            else:
                ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "application/manifest+json"):
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self._send_security_headers()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", etag)
        if no_cache:
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    _VERSIONED_STATIC_RE = re.compile(
        r'(/static/(?:styles\.css|features\.js|analytics\.js|users\.js|app\.js))(?:\?v=[^"\'\s]*)?'
    )

    def _send_index_html(self):
        index_path = os.path.join(STATIC_DIR, "index.html")
        if not os.path.isfile(index_path):
            self.send_error(404, "Not found")
            return
        idx_st = os.stat(index_path)
        version_parts = [f"{idx_st.st_mtime_ns:x}-{idx_st.st_size:x}"]

        def _inject_ver(match):
            asset_url = match.group(1)
            rel = asset_url[len("/static/"):]
            full = _safe_join_under(STATIC_DIR, rel)
            if not full:
                return match.group(0)
            ast = os.stat(full)
            ver = f"{ast.st_mtime_ns:x}-{ast.st_size:x}"
            version_parts.append(ver)
            return f"{asset_url}?v={ver}"

        with open(index_path, "r", encoding="utf-8") as f:
            html = self._VERSIONED_STATIC_RE.sub(_inject_ver, f.read())

        data = html.encode("utf-8")
        etag = '"' + "_".join(version_parts) + '"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self._send_security_headers()
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache, must-revalidate")
            self.end_headers()
            return

        self.send_response(200)
        self._send_security_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            raise ValueError("Content-Length inválido")
        if length <= 0:
            return {}
        if length > MAX_JSON_BODY_BYTES:
            raise OverflowError("Cuerpo demasiado grande")
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Se esperaba un objeto JSON")
        return data

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        # Auth status & invitation lookup (always accessible)
        if path == "/api/auth/status":
            return self._send_json(self._auth_state())

        if path == "/api/auth/invite":
            client_key = self._client_key()
            retry_after = AUTH.check_rate_limit(client_key)
            if retry_after > 0:
                return self._send_json(
                    {"error": f"Demasiados intentos. Espera {retry_after} s.", "valid": False},
                    429,
                    extra_headers=[("Retry-After", str(retry_after))],
                )
            code = (qs.get("code", [""])[0] or "").strip()
            inv, err = USER_STORE.validate_invitation(code)
            if err:
                AUTH.record_failure(client_key)
                return self._send_json({"valid": False, "error": err}, 404)
            return self._send_json({
                "valid": True,
                "code": inv["code"],
                "label": inv["label"],
                "role": inv["role"],
                "expires_at": inv["expires_at"],
            })

        # Static shell assets (always accessible so SPA can render login gate & PWA shell)
        if path == "/" or path == "/index.html":
            return self._send_index_html()
        if path == "/manifest.json":
            return self._send_file(os.path.join(STATIC_DIR, "manifest.json"), no_cache=True)
        if path == "/sw.js":
            return self._send_file(
                os.path.join(STATIC_DIR, "sw.js"),
                no_cache=True,
                extra_headers=[("Service-Worker-Allowed", "/")],
            )
        if path.startswith("/static/"):
            rel = urllib.parse.unquote(path[len("/static/"):])
            full = _safe_join_under(STATIC_DIR, rel)
            if full:
                return self._send_file(full, no_cache=True)
            return self.send_error(403)

        # Protected assets & API routes
        if path.startswith("/assets/"):
            if not self._require_read():
                return
            rel = urllib.parse.unquote(path[len("/assets/"):])
            full = _safe_join_under(ASSETS_DIR, rel)
            if full:
                return self._send_file(full, no_cache=True)
            return self.send_error(403)

        if path.startswith("/api/"):
            if not self._require_read():
                return

        auth = self._auth_state()

        # Account & Admin user management GET routes
        if path == "/api/account":
            if not auth.get("user"):
                return self._send_json({"error": "No has iniciado sesión con una cuenta de usuario"}, 401)
            u = USER_STORE.get_user_by_id(auth["user"]["id"])
            if not u:
                return self._send_json({"error": "Usuario no encontrado"}, 404)
            st = USER_STORE.resolve_storage(u)
            return self._send_json({
                "user": {
                    "id": u["id"],
                    "username": u["username"],
                    "display_name": u["display_name"],
                    "role": u["role"],
                    "is_primary": u["is_primary"],
                    "library_public": u["library_public"],
                    "created_at": u["created_at"],
                    "last_login_at": u["last_login_at"],
                },
                "stats": get_library_stats(st["db_path"]),
            })

        if path == "/api/admin/users":
            if not self._require_admin():
                return
            return self._send_json({"items": USER_STORE.list_users(include_stats=True)})

        if path == "/api/admin/invitations":
            if not self._require_admin():
                return
            return self._send_json({"items": USER_STORE.list_invitations()})

        # API routes (library-scoped)
        if path == "/api/library":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            taxonomy = {
                "genres": get_macro_genres(),
                "non_fiction_genres": sorted(get_nonfiction_genres()),
            }
            if ctx.get("library_private"):
                return self._send_json({
                    "books": [],
                    "analytics": {},
                    "meta": {},
                    "taxonomy": taxonomy,
                    "reading_goals": {},
                    "library_owner": ctx.get("owner"),
                    "can_write_library": False,
                    "is_viewing_other": True,
                    "library_private": True,
                })
            conn = _conn(ctx)
            try:
                books = [_row_to_book(r) for r in conn.execute("SELECT * FROM books").fetchall()]
                for b in books:
                    b["cover_missing"] = _is_bad_cover(b.get("cover_path"))
                if not ctx["can_write_target"]:
                    books = [_sanitize_book_for_visitor(b) for b in books]
                analytics = _get_analytics_cached(conn, ctx)
                meta = _get_meta_cached(conn, ctx)
                reading_goals = _load_reading_goals(ctx)
                return self._send_json({
                    "books": books,
                    "analytics": analytics,
                    "meta": meta,
                    "taxonomy": taxonomy,
                    "reading_goals": reading_goals,
                    "library_owner": ctx.get("owner"),
                    "can_write_library": bool(ctx["can_write_target"]),
                    "is_viewing_other": bool(ctx["is_viewing_other"]),
                    "library_private": False,
                })
            finally:
                conn.close()

        m_gr_rev = re.match(r"^/api/books/(.+)/goodreads-reviews$", path)
        if m_gr_rev:
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"error": "Esta biblioteca es privada"}, 403)
            book_id = urllib.parse.unquote(m_gr_rev.group(1))
            force_refresh = (qs.get("refresh", ["0"])[0] or "0").strip().lower() in ("1", "true", "yes")
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)
            finally:
                conn.close()
            data = get_goodreads_reviews_cached(book, force_refresh=force_refresh)
            return self._send_json(data)

        if path.startswith("/api/books/"):
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"error": "Esta biblioteca es privada"}, 403)
            book_id = urllib.parse.unquote(path[len("/api/books/"):])
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)
                if not ctx["can_write_target"]:
                    book = _sanitize_book_for_visitor(book)
                hls = [
                    _row_to_hl(r) for r in conn.execute("""
                        SELECT * FROM highlights WHERE book_id = ?
                        ORDER BY COALESCE(book_progress, 2.0), COALESCE(page_number, 99999), created_at
                    """, (book_id,)).fetchall()
                ]
                progs = [
                    dict(r) for r in conn.execute("""
                        SELECT * FROM progress_updates WHERE book_id = ?
                        ORDER BY created_at
                    """, (book_id,)).fetchall()
                ]
                book["highlights"] = hls
                book["progress_updates"] = progs
                return self._send_json(book)
            finally:
                conn.close()

        if path == "/api/recommendations":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"items": [], "total": 0})
            mode = (qs.get("mode", ["balanced"])[0] or "balanced").strip()
            genre = (qs.get("genre", [""])[0] or "").strip()
            language = (qs.get("language", [""])[0] or "").strip()
            mood = (qs.get("mood", [""])[0] or "").strip()
            fiction = (qs.get("fiction", [""])[0] or "").strip()
            sort_by = (qs.get("sort", ["score"])[0] or "score").strip()
            raw_exclude = (qs.get("exclude", [""])[0] or "").strip()
            exclude_ids = {x.strip() for x in raw_exclude.split(",") if x.strip()} if raw_exclude else set()
            try:
                max_pages = max(0, int(qs.get("max_pages", ["0"])[0] or 0))
            except ValueError:
                max_pages = 0
            try:
                min_rating = max(0.0, float(qs.get("min_rating", ["0"])[0] or 0))
            except ValueError:
                min_rating = 0.0
            try:
                min_months = max(0, int(qs.get("min_months", ["0"])[0] or 0))
            except ValueError:
                min_months = 0
            try:
                limit = max(1, min(200, int(qs.get("limit", ["36"])[0] or 36)))
            except ValueError:
                limit = 36

            conn = _conn(ctx)
            try:
                books = [_row_to_book(r) for r in conn.execute("SELECT * FROM books").fetchall()]
                analytics = _get_analytics_cached(conn, ctx)
                result = compute_recommendations(
                    books,
                    mode=mode,
                    max_pages=max_pages,
                    genre=genre,
                    language=language,
                    mood=mood,
                    min_rating=min_rating,
                    min_months=min_months,
                    fiction=fiction,
                    sort_by=sort_by,
                    exclude_ids=exclude_ids,
                    limit=limit,
                    series_list=analytics.get("series"),
                )
                return self._send_json(result)
            finally:
                conn.close()

        if path == "/api/progress":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"total": 0, "items": []})
            q = (qs.get("q", [""])[0] or "").strip().lower()
            only_notes = (qs.get("has_note", [""])[0] or "").strip() == "1"
            conn = _conn(ctx)
            try:
                rows = [
                    dict(r) for r in conn.execute("""
                        SELECT p.*, b.title AS book_title, b.author AS book_author, b.primary_genre
                        FROM progress_updates p
                        JOIN books b ON b.id = p.book_id
                        ORDER BY p.created_at DESC
                    """).fetchall()
                ]
                if only_notes:
                    rows = [r for r in rows if (r.get("note_text") or "").strip()]
                if q:
                    rows = [r for r in rows if q in f"{r.get('note_text','')} {r.get('book_title','')} {r.get('book_author','')}".lower()]
                return self._send_json({"total": len(rows), "items": rows})
            finally:
                conn.close()

        if path == "/api/pipeline/status":
            if not self._require_admin():
                return
            with _pipeline_lock:
                return self._send_json(dict(_pipeline_state))

        if path == "/api/covers/status":
            if not auth["can_write"]:
                return self._send_json({"error": "Acceso denegado"}, 403)
            ctx, _ = self._resolve_library_context(for_write=True)
            with _covers_lock:
                return self._send_json(dict(_get_covers_state(ctx["db_path"])))

        if path == "/api/zlibrary/status":
            if not self._require_admin():
                return
            check_quota = (qs.get("check_quota", ["0"])[0] or "0").strip() == "1"
            configured = is_zlibrary_configured()
            payload = {
                "configured": configured,
                "download_dir": resolve_zlibrary_download_dir(),
                "quota": None,
            }
            if configured and check_quota:
                try:
                    payload["quota"] = get_zlibrary_quota()
                except ZLibraryError as exc:
                    return self._send_json({"error": str(exc), "code": exc.code, "configured": configured}, exc.status_code)
            return self._send_json(payload)

        if path == "/api/hardcover/diff":
            if not self._require_admin():
                return
            conn = _conn()
            try:
                rows = [_row_to_book(r) for r in conn.execute("SELECT * FROM books WHERE hc_book_id IS NOT NULL").fetchall()]
                diffs = []
                for b in rows:
                    gr_shelf = b.get("shelf")
                    hc_status = b.get("hc_user_status")
                    gr_r = b.get("decimal_rating") or b.get("my_rating") or None
                    gr_r_half = round(float(gr_r) * 2) / 2 if gr_r and float(gr_r) > 0 else None
                    hc_r = b.get("hc_user_rating")

                    reasons = []
                    if not hc_status:
                        if gr_shelf in ("read", "currently-reading"):
                            reasons.append("Falta en Hardcover")
                        else:
                            continue
                    else:
                        if hc_status != gr_shelf:
                            reasons.append(f"Estado: GR={gr_shelf} vs HC={hc_status}")
                        if gr_r_half is not None and (hc_r is None or abs(float(hc_r) - gr_r_half) >= 0.25):
                            reasons.append(f"Nota: GR={gr_r_half} vs HC={hc_r if hc_r is not None else '—'}")
                    if reasons:
                        diffs.append({
                            "id": b["id"],
                            "title": b["title"],
                            "author": b["author"],
                            "hc_book_id": b["hc_book_id"],
                            "hc_slug": b.get("hc_slug"),
                            "gr_shelf": gr_shelf,
                            "hc_status": hc_status,
                            "gr_rating": gr_r_half,
                            "hc_rating": hc_r,
                            "reasons": reasons,
                        })
                return self._send_json({"total": len(diffs), "items": diffs})
            finally:
                conn.close()

        m_rel = re.match(r"^/api/highlights/(.+)/related$", path)
        if m_rel:
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"items": []})
            hl_id = urllib.parse.unquote(m_rel.group(1))
            conn = _conn(ctx)
            try:
                items = [_row_to_hl(r) for r in find_related_highlights(conn, hl_id, limit=5)]
                return self._send_json({"items": items})
            finally:
                conn.close()

        m_ctx = re.match(r"^/api/highlights/(.+)/context$", path)
        if m_ctx:
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"error": "Esta biblioteca es privada"}, 403)
            hl_id = urllib.parse.unquote(m_ctx.group(1))
            try:
                radius = max(1, min(12, int((qs.get("radius", ["2"])[0] or "2"))))
            except Exception:
                radius = 2
            can_write = bool(ctx.get("can_write_target"))
            allow_local = bool(ctx.get("is_primary"))
            allow_zlib = bool(ctx.get("is_admin") and ctx.get("is_primary"))
            conn = _conn(ctx)
            try:
                ctx_payload, err = _build_highlight_context_payload(
                    conn, hl_id, radius, can_write,
                    allow_local_ebooks=allow_local,
                    allow_zlibrary=allow_zlib,
                )
                if err:
                    return self._send_json({"error": err[0]}, err[1])
                return self._send_json(ctx_payload)
            finally:
                conn.close()

        if path == "/api/highlights":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"total": 0, "items": []})
            q = (qs.get("q", [""])[0] or "").strip()
            color = (qs.get("color", [""])[0] or "").strip()
            source = (qs.get("source", [""])[0] or "").strip()
            has_note = (qs.get("has_note", [""])[0] or "").strip()
            favorite = (qs.get("favorite", [""])[0] or "").strip()
            tag = (qs.get("tag", [""])[0] or "").strip().lower()
            genre = (qs.get("genre", [""])[0] or "").strip()
            book_id = (qs.get("book_id", [""])[0] or "").strip()
            year = (qs.get("year", [""])[0] or "").strip()
            random_one = (qs.get("random", [""])[0] or "").strip() == "1"
            review_mode = (qs.get("review_mode", [""])[0] or "").strip() == "1"
            export_fmt = (qs.get("format", [""])[0] or "").strip().lower()
            limit = min(500, max(1, int(qs.get("limit", ["80"])[0] or 80)))
            offset = max(0, int(qs.get("offset", ["0"])[0] or 0))

            conn = _conn(ctx)
            try:
                where = []
                params = []
                join_fts = ""

                if q:
                    tokens = re.findall(r"[A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ]+", q)
                    if tokens:
                        fts_q = " AND ".join(f'"{t}"*' for t in tokens)
                        join_fts = "JOIN highlights_fts fts ON fts.highlight_id = h.id"
                        where.append("highlights_fts MATCH ?")
                        params.append(fts_q)

                if color:
                    where.append("h.color = ?")
                    params.append(color)
                if source:
                    where.append("h.source = ?")
                    params.append(source)
                if has_note == "1":
                    where.append("TRIM(COALESCE(h.note, '')) != ''")
                if favorite == "1":
                    where.append("COALESCE(h.is_favorite, 0) = 1")
                if tag:
                    where.append("LOWER(COALESCE(h.tags, '')) LIKE ?")
                    params.append(f'%"{tag}"%')
                if genre:
                    where.append("b.primary_genre = ?")
                    params.append(genre)
                if book_id:
                    where.append("h.book_id = ?")
                    params.append(book_id)
                if year:
                    where.append("h.created_at LIKE ?")
                    params.append(f"{year}%")

                where_sql = ("WHERE " + " AND ".join(where)) if where else ""
                count_sql = f"SELECT COUNT(*) FROM highlights h JOIN books b ON b.id = h.book_id {join_fts} {where_sql}"
                total = conn.execute(count_sql, params).fetchone()[0]

                if review_mode:
                    # Daily Flashbacks with lightweight spaced repetition:
                    # prioritize unreviewed or oldest-reviewed quotes, then favorites & personal notes
                    order_sql = """
                        ORDER BY
                            CASE WHEN COALESCE(h.last_reviewed_at, '') = '' THEN 0 ELSE 1 END,
                            SUBSTR(COALESCE(h.last_reviewed_at, ''), 1, 10) ASC,
                            CASE WHEN COALESCE(h.is_favorite,0)=1 THEN 0 WHEN TRIM(COALESCE(h.note,''))!='' THEN 1 ELSE 2 END,
                            RANDOM()
                    """
                    eff_limit, eff_offset = 5, 0
                elif random_one:
                    order_sql = "ORDER BY RANDOM()"
                    eff_limit, eff_offset = 1, 0
                elif export_fmt == "anki":
                    order_sql = "ORDER BY b.title, COALESCE(h.page_number, 99999)"
                    eff_limit, eff_offset = 2000, 0
                else:
                    order_sql = "ORDER BY COALESCE(h.is_favorite,0) DESC, CASE WHEN TRIM(COALESCE(h.note,'')) != '' THEN 0 ELSE 1 END, h.created_at DESC"
                    eff_limit, eff_offset = limit, offset

                rows_sql = f"""
                    SELECT h.*, b.title AS book_title, b.author AS book_author, b.primary_genre, b.cover_path, b.platform
                    FROM highlights h
                    JOIN books b ON b.id = h.book_id
                    {join_fts}
                    {where_sql}
                    {order_sql}
                    LIMIT ? OFFSET ?
                """
                rows = [_row_to_hl(r) for r in conn.execute(rows_sql, params + [eff_limit, eff_offset]).fetchall()]

                if export_fmt == "anki":
                    # Anki-ready TSV (Front \t Back \t Tags)
                    lines = []
                    for r in rows:
                        front = (r["quote"] or "").replace("\t", " ").replace("\n", "<br>")
                        back_parts = []
                        if (r.get("note") or "").strip():
                            back_parts.append(f"<b>Apunte:</b> {r['note'].strip()}")
                        meta_line = f"{r['book_title']} — {r['book_author']}"
                        if r.get("page_number"):
                            meta_line += f" (Pág. {r['page_number']})"
                        back_parts.append(f"<i>{meta_line}</i>")
                        back = "<br><br>".join(back_parts).replace("\t", " ").replace("\n", "<br>")
                        tag_list = ["milibroteca"]
                        if r.get("primary_genre"):
                            tag_list.append(re.sub(r"\s+", "_", r["primary_genre"].lower()))
                        for t in (r.get("tags") or []):
                            tag_list.append(re.sub(r"\s+", "_", t.lower()))
                        if r.get("is_favorite"):
                            tag_list.append("favorita")
                        lines.append(f"{front}\t{back}\t{' '.join(tag_list)}")
                    raw = ("\n".join(lines)).encode("utf-8")
                    self.send_response(200)
                    self._send_security_headers()
                    self.send_header("Content-Type", "text/tab-separated-values; charset=utf-8")
                    self.send_header("Content-Disposition", 'attachment; filename="milibroteca_anki_citas.tsv"')
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                return self._send_json({"total": total, "items": rows})
            finally:
                conn.close()

        self.send_error(404, "Endpoint not found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        # Auth endpoints
        if path == "/api/auth/login":
            if not self._check_same_origin():
                return self._send_json({"error": "Origen de petición no permitido"}, 403)
            client_key = self._client_key()
            retry_after = AUTH.check_rate_limit(client_key)
            if retry_after > 0:
                return self._send_json(
                    {"error": f"Demasiados intentos fallidos. Espera {retry_after} s."},
                    429,
                    extra_headers=[("Retry-After", str(retry_after))],
                )
            try:
                body = self._read_json_body()
            except OverflowError:
                return self._send_json({"error": "Petición demasiado grande"}, 413)
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)

            username = (body.get("username") or "").strip()
            password = body.get("password") or ""
            if username:
                user = AUTH.authenticate_account(username, password)
                if not user:
                    AUTH.record_failure(client_key)
                    return self._send_json({"error": "Usuario o contraseña incorrectos"}, 401)
                AUTH.clear_failures(client_key)
                token = AUTH.sign_user_session(user)
                cookie_hdr = self._build_session_cookie_header(token, SESSION_TTL_SECONDS)
                return self._send_json(
                    AUTH.resolve_state(token),
                    200,
                    extra_headers=[("Set-Cookie", cookie_hdr)],
                )

            role = AUTH.authenticate(password)
            if not role:
                AUTH.record_failure(client_key)
                return self._send_json({"error": "Contraseña incorrecta"}, 401)
            AUTH.clear_failures(client_key)
            token = AUTH.sign_session(role)
            cookie_hdr = self._build_session_cookie_header(token, SESSION_TTL_SECONDS)
            return self._send_json(
                AUTH.resolve_state(token),
                200,
                extra_headers=[("Set-Cookie", cookie_hdr)],
            )

        if path == "/api/auth/register":
            if not self._check_same_origin():
                return self._send_json({"error": "Origen de petición no permitido"}, 403)
            if AUTH.strict_read_only:
                return self._send_json({"error": "El registro está deshabilitado en modo solo lectura"}, 403)
            client_key = self._client_key()
            retry_after = AUTH.check_rate_limit(client_key)
            if retry_after > 0:
                return self._send_json(
                    {"error": f"Demasiados intentos. Espera {retry_after} s."},
                    429,
                    extra_headers=[("Retry-After", str(retry_after))],
                )
            try:
                body = self._read_json_body()
            except OverflowError:
                return self._send_json({"error": "Petición demasiado grande"}, 413)
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)

            code = (body.get("code") or "").strip()
            username = (body.get("username") or "").strip()
            display_name = (body.get("display_name") or "").strip()
            password = body.get("password") or ""
            user, err = USER_STORE.redeem_invitation(code, username, password, display_name=display_name)
            if err:
                if "invitación" in err.lower():
                    AUTH.record_failure(client_key)
                return self._send_json({"error": err}, 400)
            AUTH.clear_failures(client_key)
            token = AUTH.sign_user_session(user)
            cookie_hdr = self._build_session_cookie_header(token, SESSION_TTL_SECONDS)
            return self._send_json(
                AUTH.resolve_state(token),
                201,
                extra_headers=[("Set-Cookie", cookie_hdr)],
            )

        if path == "/api/auth/setup-admin":
            if not self._require_admin(write_op=True):
                return
            try:
                body = self._read_json_body()
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)
            username = (body.get("username") or "").strip()
            display_name = (body.get("display_name") or "").strip()
            password = body.get("password") or ""
            library_public = bool(body.get("library_public", True))
            user, err = USER_STORE.bootstrap_primary_admin(
                username,
                password,
                display_name=display_name,
                library_public=library_public,
            )
            if err:
                return self._send_json({"error": err}, 400)
            token = AUTH.sign_user_session(user)
            cookie_hdr = self._build_session_cookie_header(token, SESSION_TTL_SECONDS)
            return self._send_json(
                AUTH.resolve_state(token),
                201,
                extra_headers=[("Set-Cookie", cookie_hdr)],
            )

        if path == "/api/auth/logout":
            if not self._check_same_origin():
                return self._send_json({"error": "Origen de petición no permitido"}, 403)
            cookie_hdr = self._build_session_cookie_header("", 0)
            return self._send_json(
                AUTH.resolve_state(""),
                200,
                extra_headers=[("Set-Cookie", cookie_hdr)],
            )

        if not self._require_write():
            return

        # POST /api/account/import-goodreads -> Import Goodreads CSV into current user's library
        if path == "/api/account/import-goodreads":
            try:
                body = self._read_json_body()
            except OverflowError:
                return self._send_json({"error": "El archivo CSV es demasiado grande (máximo 8 MB)"}, 413)
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)
            csv_text = body.get("csv_text") or ""
            ctx, _ = self._resolve_library_context(for_write=True)
            try:
                res = _import_goodreads_csv_into_ctx(ctx, csv_text)
                return self._send_json({"ok": True, **res})
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)
            except Exception as exc:
                return self._send_json({"error": f"Error importando CSV: {exc}"}, 500)

        # Admin: create user directly
        if path == "/api/admin/users":
            if not self._require_admin(write_op=True):
                return
            try:
                body = self._read_json_body()
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)
            user, err = USER_STORE.create_user(
                body.get("username") or "",
                body.get("password") or "",
                display_name=body.get("display_name") or "",
                role=(body.get("role") or "user").strip(),
                is_primary=False,
                library_public=bool(body.get("library_public", False)),
            )
            if err:
                return self._send_json({"error": err}, 400)
            return self._send_json({"user": user}, 201)

        # Admin: create invitation
        if path == "/api/admin/invitations":
            if not self._require_admin(write_op=True):
                return
            try:
                body = self._read_json_body()
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)
            auth = self._auth_state()
            created_by = (auth.get("user") or {}).get("username") or "admin"
            inv, err = USER_STORE.create_invitation(
                created_by,
                label=body.get("label") or "",
                role=(body.get("role") or "user").strip(),
                max_uses=body.get("max_uses", 1),
                expires_in_days=body.get("expires_in_days", 7),
            )
            if err:
                return self._send_json({"error": err}, 400)
            return self._send_json({"invitation": inv}, 201)

        m_inv_rev = re.match(r"^/api/admin/invitations/([^/]+)/revoke$", path)
        if m_inv_rev:
            if not self._require_admin(write_op=True):
                return
            code = urllib.parse.unquote(m_inv_rev.group(1))
            if not USER_STORE.revoke_invitation(code):
                return self._send_json({"error": "Invitación no encontrada"}, 404)
            return self._send_json({"revoked": True, "code": code})

        # POST /api/pipeline/run -> Re-run pipeline asynchronously from the Web App (admin only)
        if path == "/api/pipeline/run":
            if not self._require_admin(write_op=True):
                return
            body = self._read_json_body()
            skip_drive = bool(body.get("skip_drive", False))
            skip_enrich = bool(body.get("skip_enrich", False))
            with _pipeline_lock:
                if _pipeline_state["running"]:
                    return self._send_json({"started": False, "message": "El pipeline ya está en ejecución", **_pipeline_state}, 409)
                _pipeline_state["running"] = True
                _pipeline_state["started_at"] = datetime.now().isoformat(timespec="seconds")
                _pipeline_state["finished_at"] = None
                _pipeline_state["exit_code"] = None
                _pipeline_state["logs"] = ["Iniciando actualización de biblioteca..."]

            def _run_bg():
                cmd = [sys.executable, "-u", os.path.join(PIPELINE_DIR, "run_all.py")]
                if skip_drive:
                    cmd.append("--skip-drive")
                if skip_enrich:
                    cmd.append("--skip-enrich")
                try:
                    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
                    for line in proc.stdout:
                        with _pipeline_lock:
                            _pipeline_state["logs"].append(line.rstrip())
                            if len(_pipeline_state["logs"]) > 200:
                                _pipeline_state["logs"] = _pipeline_state["logs"][-200:]
                    rc = proc.wait()
                except Exception as e:
                    rc = -1
                    with _pipeline_lock:
                        _pipeline_state["logs"].append(f"ERROR: {e}")
                with _pipeline_lock:
                    _pipeline_state["exit_code"] = rc
                    _pipeline_state["finished_at"] = datetime.now().isoformat(timespec="seconds")
                    _pipeline_state["running"] = False
                _invalidate_caches()

            threading.Thread(target=_run_bg, daemon=True).start()
            return self._send_json({"started": True, **_pipeline_state}, 202)

        # POST /api/goals -> Save or clear an annual reading goal
        if path == "/api/goals":
            body = self._read_json_body()
            year = str(body.get("year") or datetime.now().year).strip()
            if not re.match(r"^\d{4}$", year):
                return self._send_json({"error": "Año inválido"}, 400)
            raw_target = body.get("target")
            ctx, _ = self._resolve_library_context(for_write=True)
            edits_path = ctx["manual_edits_path"]
            edits = load_json(edits_path, {"book_overrides": {}, "manual_highlights": []})
            goals = edits.setdefault("reading_goals", {})
            if raw_target in (None, "", 0, "0"):
                goals.pop(year, None)
            else:
                try:
                    target = int(raw_target)
                    if target < 1 or target > 1000:
                        return self._send_json({"error": "El objetivo debe estar entre 1 y 1000"}, 400)
                    goals[year] = target
                except (TypeError, ValueError):
                    return self._send_json({"error": "Objetivo inválido"}, 400)
            save_json(edits_path, edits)
            return self._send_json({"reading_goals": goals})

        # POST /api/books -> Create a new book manually (e.g. physical book not yet in Goodreads)
        if path == "/api/books":
            body = self._read_json_body()
            title = (body.get("title") or "").strip()
            author = (body.get("author") or "").strip()
            if not title or not author:
                return self._send_json({"error": "Título y autor son obligatorios"}, 400)

            shelf = (body.get("shelf") or "to-read").strip()
            if shelf not in ("read", "currently-reading", "to-read", "forgotten"):
                shelf = "to-read"
            platform = (body.get("platform") or "Físico").strip() or "Físico"
            primary_genre = (body.get("primary_genre") or "").strip() or None
            nf_set = get_nonfiction_genres()
            is_fiction = (0 if primary_genre in nf_set else 1) if primary_genre else 1
            language = (body.get("language") or "es").strip().lower() or "es"
            pages = None
            if body.get("pages") not in (None, ""):
                try:
                    pg = int(body["pages"])
                    if pg > 0:
                        pages = pg
                except (TypeError, ValueError):
                    pass
            decimal_rating = None
            my_rating = 0
            if body.get("decimal_rating") not in (None, ""):
                try:
                    dr = float(body["decimal_rating"])
                    if 0.5 <= dr <= 5.0:
                        decimal_rating = round(dr, 2)
                        my_rating = max(1, min(5, int(round(dr))))
                except (TypeError, ValueError):
                    pass
            date_started = (body.get("date_started") or "").strip() or None
            date_read = (body.get("date_read") or "").strip() or None
            if shelf == "read" and not date_read:
                date_read = datetime.now().strftime("%Y-%m-%d")
            date_added = datetime.now().strftime("%Y-%m-%d")
            synopsis = (body.get("synopsis") or "").strip()
            my_review = (body.get("my_review") or "").strip()
            private_notes = (body.get("private_notes") or "").strip()
            raw_cs = body.get("custom_shelves") or []
            if isinstance(raw_cs, str):
                custom_shelves = [s.strip() for s in re.split(r"[,;]+", raw_cs) if s.strip()]
            elif isinstance(raw_cs, list):
                custom_shelves = [str(s).strip() for s in raw_cs if str(s).strip()]
            else:
                custom_shelves = []

            book_id = stable_id("manual", title.lower(), author.lower(), str(time.time()))
            new_book = {
                "id": book_id,
                "goodreads_id": None,
                "title": title,
                "original_title": None,
                "author": author,
                "additional_authors": None,
                "author_country": None,
                "author_country_code": None,
                "author_gender": None,
                "language": language,
                "language_source": "manual",
                "isbn": (body.get("isbn") or "").strip() or None,
                "isbn13": (body.get("isbn13") or "").strip() or None,
                "publisher": (body.get("publisher") or "").strip() or None,
                "binding": "Paperback" if platform == "Físico" else "ebook",
                "platform": platform,
                "shelf": shelf,
                "custom_shelves": custom_shelves,
                "my_rating": my_rating,
                "decimal_rating": decimal_rating,
                "average_rating": None,
                "rating_delta": None,
                "pages": pages,
                "year_published": None,
                "original_pub_year": None,
                "date_read": date_read,
                "date_added": date_added,
                "date_started": date_started,
                "read_count": 1 if shelf == "read" else 0,
                "my_review": my_review,
                "private_notes": private_notes,
                "synopsis": synopsis,
                "primary_genre": primary_genre,
                "genres": [primary_genre] if primary_genre else [],
                "is_fiction": is_fiction,
                "cover_path": None,
                "kobo_percent_read": None,
                "reading_seconds": 0,
                "pages_per_hour": None,
                "highlight_count": 0,
                "note_count": 0,
                "highlight_density": 0.0,
                "sources": ["manual"],
                "hc_book_id": None,
                "hc_slug": None,
                "hc_rating": None,
                "hc_ratings_count": 0,
                "hc_user_book_id": None,
                "hc_user_rating": None,
                "hc_user_status": None,
                "hc_moods": [],
                "ol_rating": None,
                "ol_ratings_count": 0,
                "gb_rating": None,
                "gb_ratings_count": 0,
                "consensus_rating": None,
                "progress_count": 0,
            }

            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                conn.execute("""
                    INSERT INTO books VALUES (
                        ?,?,?,?,?,?,?,?,?,?,
                        ?,?,?,?,?,?,?,?,?,?,
                        ?,?,?,?,?,?,?,?,?,?,
                        ?,?,?,?,?,?,?,?,?,?,
                        ?,?,?,?,?,?,?,?,?,?,
                        ?,?,?,?,?,?,?,?,?,?,?
                    )
                """, (
                    new_book["id"], new_book["goodreads_id"], new_book["title"], new_book["original_title"],
                    new_book["author"], new_book["additional_authors"], new_book["author_country"],
                    new_book["author_country_code"], new_book["author_gender"], new_book["language"],
                    new_book["language_source"], new_book["isbn"], new_book["isbn13"], new_book["publisher"],
                    new_book["binding"], new_book["platform"], new_book["shelf"],
                    json.dumps(new_book["custom_shelves"], ensure_ascii=False),
                    new_book["my_rating"], new_book["decimal_rating"], new_book["average_rating"],
                    new_book["rating_delta"], new_book["pages"], new_book["year_published"],
                    new_book["original_pub_year"], new_book["date_read"], new_book["date_added"],
                    new_book["date_started"], new_book["read_count"], new_book["my_review"],
                    new_book["private_notes"], new_book["synopsis"], new_book["primary_genre"],
                    json.dumps(new_book["genres"], ensure_ascii=False), new_book["is_fiction"],
                    new_book["cover_path"], new_book["kobo_percent_read"], new_book["reading_seconds"],
                    new_book["pages_per_hour"], new_book["highlight_count"], new_book["note_count"],
                    new_book["highlight_density"], json.dumps(new_book["sources"], ensure_ascii=False),
                    new_book["hc_book_id"], new_book["hc_slug"], new_book["hc_rating"], new_book["hc_ratings_count"],
                    new_book["hc_user_book_id"], new_book["hc_user_rating"], new_book["hc_user_status"],
                    json.dumps(new_book["hc_moods"], ensure_ascii=False),
                    new_book["ol_rating"], new_book["ol_ratings_count"],
                    new_book["gb_rating"], new_book["gb_ratings_count"],
                    new_book["consensus_rating"], new_book["progress_count"],
                    new_book.get("series_name"), new_book.get("series_position"), new_book.get("series_total"),
                    json.dumps(new_book.get("series_catalog") or {}, ensure_ascii=False),
                ))
                conn.commit()
                edits = load_json(ctx["manual_edits_path"], {"book_overrides": {}, "manual_highlights": []})
                edits.setdefault("manual_books", []).append(new_book)
                save_json(ctx["manual_edits_path"], edits)
                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                created = _row_to_book(conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())
                created["cover_missing"] = True
                return self._send_json(created, 201)
            finally:
                conn.close()

        # POST /api/hardcover/sync-batch -> Sync multiple books to user's Hardcover account (admin only)
        if path == "/api/hardcover/sync-batch":
            if not self._require_admin(write_op=True):
                return
            body = self._read_json_body()
            book_ids = body.get("book_ids") or []
            token = get_hardcover_token()
            if not token:
                return self._send_json({"error": "No hay token de Hardcover configurado"}, 400)
            conn = _conn()
            synced = 0
            errors = []
            try:
                for book_id in book_ids[:50]:
                    row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                    if not row:
                        continue
                    book = _row_to_book(row)
                    hc_book_id = book.get("hc_book_id")
                    if not hc_book_id:
                        continue
                    status_id = SHELF_TO_HC_STATUS.get(book.get("shelf"), 3)
                    raw_r = book.get("decimal_rating") or book.get("my_rating") or None
                    hc_r = round(float(raw_r) * 2) / 2 if raw_r and float(raw_r) > 0 else None
                    if book.get("hc_user_book_id"):
                        mut = "mutation($id: Int!, $obj: UserBookUpdateInput!) { update_user_book(id: $id, object: $obj) { id error user_book { id rating status_id } } }"
                        obj = {"status_id": status_id}
                        if hc_r is not None:
                            obj["rating"] = hc_r
                        res = hc_graphql(mut, {"id": int(book["hc_user_book_id"]), "obj": obj}, token=token)
                        payload = ((res or {}).get("data") or {}).get("update_user_book") or {}
                    else:
                        mut = "mutation($obj: UserBookCreateInput!) { insert_user_book(object: $obj) { id error user_book { id rating status_id } } }"
                        obj = {"book_id": int(hc_book_id), "status_id": status_id}
                        if hc_r is not None:
                            obj["rating"] = hc_r
                        res = hc_graphql(mut, {"obj": obj}, token=token)
                        payload = ((res or {}).get("data") or {}).get("insert_user_book") or {}
                    if not payload or payload.get("error"):
                        errors.append({"id": book_id, "title": book["title"], "error": payload.get("error") or "Error API"})
                        continue
                    ub = payload.get("user_book") or {}
                    new_ub_id = ub.get("id") or payload.get("id")
                    new_status = HC_STATUS_MAP.get(ub.get("status_id") or status_id, book.get("shelf"))
                    new_rating = ub.get("rating") if ub.get("rating") is not None else hc_r
                    conn.execute("UPDATE books SET hc_user_book_id = ?, hc_user_rating = ?, hc_user_status = ? WHERE id = ?", (new_ub_id, new_rating, new_status, book_id))
                    synced += 1
                conn.commit()
                _invalidate_caches()
                return self._send_json({"synced": synced, "errors": errors})
            finally:
                conn.close()

        # POST /api/hardcover/pull -> Refresh user's Hardcover status & ratings into SQLite (admin only)
        if path == "/api/hardcover/pull":
            if not self._require_admin(write_op=True):
                return
            token = get_hardcover_token()
            if not token:
                return self._send_json({"error": "No hay token de Hardcover configurado en config/secrets.json"}, 400)
            prof, my_hc = fetch_hardcover_my_library(token)
            if not prof:
                return self._send_json({"error": "No se pudo conectar con la API de Hardcover"}, 502)
            by_hc_id = {x["book_id"]: x for x in my_hc}
            conn = _conn()
            updated = 0
            try:
                rows = conn.execute("SELECT id, hc_book_id, average_rating, ol_rating, gb_rating FROM books WHERE hc_book_id IS NOT NULL").fetchall()
                for r in rows:
                    hit = by_hc_id.get(r["hc_book_id"])
                    if not hit:
                        continue
                    ext = [x for x in (r["average_rating"], hit.get("rating"), r["ol_rating"], r["gb_rating"]) if x and x > 0]
                    cons = round(sum(ext) / len(ext), 2) if ext else None
                    conn.execute("""
                        UPDATE books
                        SET hc_rating = ?, hc_ratings_count = ?, hc_user_book_id = ?, hc_user_rating = ?,
                            hc_user_status = ?, hc_moods = ?, consensus_rating = ?
                        WHERE id = ?
                    """, (
                        hit.get("rating"), hit.get("ratings_count", 0), hit.get("user_book_id"),
                        hit.get("user_rating"), hit.get("user_status"),
                        json.dumps(hit.get("moods") or [], ensure_ascii=False), cons, r["id"]
                    ))
                    updated += 1
                conn.commit()
                _invalidate_caches()
                return self._send_json({"username": prof.get("username"), "hardcover_total": len(my_hc), "books_updated": updated})
            finally:
                conn.close()

        # POST /api/covers/refresh-missing -> Automatically fetch covers for all missing or placeholder books
        if path == "/api/covers/refresh-missing":
            body = self._read_json_body()
            req_ids = body.get("book_ids") if isinstance(body.get("book_ids"), list) else None
            ctx, _ = self._resolve_library_context(for_write=True)
            scope_key = ctx["db_path"]
            conn = _conn(ctx)
            try:
                all_books = [_row_to_book(r) for r in conn.execute("SELECT * FROM books").fetchall()]
            finally:
                conn.close()

            if req_ids:
                id_set = set(req_ids)
                targets = [b for b in all_books if b["id"] in id_set]
            else:
                targets = [b for b in all_books if _is_bad_cover(b.get("cover_path"))]

            with _covers_lock:
                cstate = _get_covers_state(scope_key)
                if cstate["running"]:
                    return self._send_json({"started": False, "message": "Ya hay una actualización de portadas en curso", **cstate}, 409)
                if not targets:
                    cstate.update({
                        "running": False,
                        "total": 0,
                        "processed": 0,
                        "updated": 0,
                        "failed": 0,
                        "started_at": datetime.now().isoformat(timespec="seconds"),
                        "finished_at": datetime.now().isoformat(timespec="seconds"),
                        "current_title": "",
                        "recent": [],
                        "updated_ids": [],
                    })
                    return self._send_json({"started": False, "message": "Todos los libros ya tienen portada válida", **cstate}, 200)
                cstate.update({
                    "running": True,
                    "total": len(targets),
                    "processed": 0,
                    "updated": 0,
                    "failed": 0,
                    "started_at": datetime.now().isoformat(timespec="seconds"),
                    "finished_at": None,
                    "current_title": targets[0]["title"],
                    "recent": [],
                    "updated_ids": [],
                })

            def _run_covers_bg():
                token = get_hardcover_token() if ctx.get("is_admin") else ""

                def _worker(book):
                    res = fetch_cover_for_book(book, app_root=PROJECT_ROOT, token=token)
                    return book, res

                try:
                    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                        futures = [ex.submit(_worker, bk) for bk in targets]
                        for fut in concurrent.futures.as_completed(futures):
                            try:
                                bk, res = fut.result()
                            except Exception as exc:
                                with _covers_lock:
                                    st = _get_covers_state(scope_key)
                                    st["processed"] += 1
                                    st["failed"] += 1
                                    st["recent"] = (st["recent"] + [{"title": "Error", "ok": False, "error": str(exc)}])[-20:]
                                continue

                            if res.get("ok"):
                                c = _conn(ctx)
                                try:
                                    _persist_book_cover(c, bk["id"], res["cover_path"], ctx=ctx)
                                finally:
                                    c.close()
                                with _covers_lock:
                                    st = _get_covers_state(scope_key)
                                    st["processed"] += 1
                                    st["updated"] += 1
                                    st["current_title"] = bk["title"]
                                    st["updated_ids"].append(bk["id"])
                                    st["recent"] = (st["recent"] + [{
                                        "id": bk["id"],
                                        "title": bk["title"],
                                        "ok": True,
                                        "source": res.get("source", ""),
                                    }])[-20:]
                            else:
                                with _covers_lock:
                                    st = _get_covers_state(scope_key)
                                    st["processed"] += 1
                                    st["failed"] += 1
                                    st["current_title"] = bk["title"]
                                    st["recent"] = (st["recent"] + [{
                                        "id": bk["id"],
                                        "title": bk["title"],
                                        "ok": False,
                                        "error": res.get("error", ""),
                                    }])[-20:]
                finally:
                    with _covers_lock:
                        st = _get_covers_state(scope_key)
                        st["running"] = False
                        st["finished_at"] = datetime.now().isoformat(timespec="seconds")
                        st["current_title"] = ""

            threading.Thread(target=_run_covers_bg, daemon=True).start()
            with _covers_lock:
                return self._send_json({"started": True, **_get_covers_state(scope_key)}, 202)

        # POST /api/books/<id>/zlibrary/search -> Search EPUB candidates + daily quota (admin only)
        m_zl_s = re.match(r"^/api/books/(.+)/zlibrary/search$", path)
        if m_zl_s:
            if not self._require_admin(write_op=True):
                return
            book_id = urllib.parse.unquote(m_zl_s.group(1))
            try:
                body = self._read_json_body()
            except OverflowError:
                return self._send_json({"error": "Petición demasiado grande"}, 413)
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)
            custom_query = (body.get("query") or "").strip() or None
            language = (body.get("language") or "").strip() or None
            try:
                limit = max(1, min(15, int(body.get("limit") or 8)))
            except Exception:
                limit = 8

            conn = _conn()
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)
            finally:
                conn.close()

            try:
                res = search_epubs_for_book(book, custom_query=custom_query, language=language, limit=limit)
                return self._send_json({
                    "ok": True,
                    "book_id": book_id,
                    "book_title": book.get("title") or "",
                    "book_author": book.get("author") or "",
                    **res,
                })
            except ZLibraryError as exc:
                return self._send_json({"ok": False, "error": str(exc), "code": exc.code}, exc.status_code)

        # POST /api/books/<id>/zlibrary/download -> Confirmed download of 1 EPUB (admin only)
        m_zl_d = re.match(r"^/api/books/(.+)/zlibrary/download$", path)
        if m_zl_d:
            if not self._require_admin(write_op=True):
                return
            book_id = urllib.parse.unquote(m_zl_d.group(1))
            try:
                body = self._read_json_body()
            except OverflowError:
                return self._send_json({"error": "Petición demasiado grande"}, 413)
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)

            if body.get("confirmed") is not True:
                return self._send_json(
                    {
                        "ok": False,
                        "error": "Se requiere confirmación explícita (confirmed: true) antes de gastar una descarga diaria de Z-Library.",
                        "code": "confirmation_required",
                    },
                    400,
                )

            zl_id = str(body.get("zl_id") or "").strip()
            zl_hash = str(body.get("zl_hash") or "").strip()
            zl_title = str(body.get("title") or "").strip()
            zl_author = str(body.get("author") or "").strip()
            hl_id = str(body.get("highlight_id") or "").strip()
            try:
                radius = max(1, min(12, int(body.get("radius") or 2)))
            except Exception:
                radius = 2

            if not zl_id or not zl_hash:
                return self._send_json({"ok": False, "error": "Faltan zl_id o zl_hash del libro seleccionado."}, 400)

            conn = _conn()
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)
            finally:
                conn.close()

            with _zlibrary_dl_lock:
                if book_id in _zlibrary_downloading_books:
                    return self._send_json(
                        {"ok": False, "error": "Ya hay una descarga en curso para este libro.", "code": "already_downloading"},
                        409,
                    )
                _zlibrary_downloading_books.add(book_id)

            try:
                dl_res = download_epub_for_book(
                    book,
                    zl_id=zl_id,
                    zl_hash=zl_hash,
                    zl_title=zl_title,
                    zl_author=zl_author,
                )
                invalidate_catalog_cache(clear_text_path=dl_res.get("path"))
            except ZLibraryError as exc:
                return self._send_json({"ok": False, "error": str(exc), "code": exc.code}, exc.status_code)
            finally:
                with _zlibrary_dl_lock:
                    _zlibrary_downloading_books.discard(book_id)

            resp_payload = {
                "ok": True,
                "filename": dl_res["filename"],
                "size_bytes": dl_res["size_bytes"],
                "quota_after": dl_res.get("quota_after"),
            }
            if hl_id:
                conn = _conn()
                try:
                    ctx_data, ctx_err = _build_highlight_context_payload(conn, hl_id, radius, can_write=True)
                    if not ctx_err and ctx_data is not None:
                        resp_payload["context"] = ctx_data
                finally:
                    conn.close()
            return self._send_json(resp_payload)

        # POST /api/books/<id>/fetch-synopsis -> Automatically fetch and save synopsis from Goodreads/Hardcover/OL/GB
        m_syn = re.match(r"^/api/books/(.+)/fetch-synopsis$", path)
        if m_syn:
            book_id = urllib.parse.unquote(m_syn.group(1))
            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)
                hc_tok = get_hardcover_token() if ctx.get("is_admin") else ""
                synopsis, source = fetch_synopsis_for_book(book, hc_token=hc_tok)
                if not synopsis:
                    return self._send_json({
                        "ok": False,
                        "error": "No se encontró sinopsis automática para este libro",
                        "reviews_url": goodreads_reviews_url(book),
                    }, 404)
                _persist_book_synopsis(conn, book_id, synopsis, source=source, book=book, ctx=ctx)
                return self._send_json({
                    "ok": True,
                    "synopsis": synopsis,
                    "source": source,
                })
            finally:
                conn.close()

        # POST /api/books/<id>/refresh-cover -> Automatically find and update cover for a single book
        m_cov = re.match(r"^/api/books/(.+)/refresh-cover$", path)
        if m_cov:
            book_id = urllib.parse.unquote(m_cov.group(1))
            body = self._read_json_body()
            skip_urls = set(body.get("skip_urls") or [])
            exclude_hashes = set(body.get("exclude_hashes") or [])
            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)
                cur_cov = book.get("cover_path")
                if cur_cov:
                    cur_abs = os.path.join(PROJECT_ROOT, cur_cov.replace("\\", "/"))
                    cur_md5 = file_md5(cur_abs)
                    if cur_md5:
                        exclude_hashes.add(cur_md5)

                res = fetch_cover_for_book(
                    book,
                    app_root=PROJECT_ROOT,
                    exclude_hashes=exclude_hashes or None,
                    skip_urls=skip_urls or None,
                )
                if not res.get("ok"):
                    return self._send_json({"ok": False, "error": res.get("error") or "No se encontró portada"}, 404)

                _persist_book_cover(conn, book_id, res["cover_path"], ctx=ctx)
                updated = _row_to_book(conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())
                updated["cover_missing"] = False
                return self._send_json({
                    "ok": True,
                    "cover_path": res["cover_path"],
                    "source": res.get("source"),
                    "url": res.get("url"),
                    "md5": res.get("md5"),
                    "book": updated,
                })
            finally:
                conn.close()

        # POST /api/books/<id>/hardcover-sync -> Push rating & shelf status to user's Hardcover account (admin only)
        m_hc = re.match(r"^/api/books/(.+)/hardcover-sync$", path)
        if m_hc:
            if not self._require_admin(write_op=True):
                return
            book_id = urllib.parse.unquote(m_hc.group(1))
            token = get_hardcover_token()
            if not token:
                return self._send_json({"error": "No hay token de Hardcover configurado"}, 400)
            conn = _conn()
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)
                hc_book_id = book.get("hc_book_id")
                if not hc_book_id:
                    return self._send_json({"error": "Este libro aún no está enlazado a un ID de Hardcover"}, 400)

                status_id = SHELF_TO_HC_STATUS.get(book.get("shelf"), 3)
                raw_r = book.get("decimal_rating") or book.get("my_rating") or None
                hc_r = round(float(raw_r) * 2) / 2 if raw_r and float(raw_r) > 0 else None

                if book.get("hc_user_book_id"):
                    mut = """
                    mutation($id: Int!, $obj: UserBookUpdateInput!) {
                      update_user_book(id: $id, object: $obj) {
                        id
                        error
                        user_book { id rating status_id }
                      }
                    }
                    """
                    obj = {"status_id": status_id}
                    if hc_r is not None:
                        obj["rating"] = hc_r
                    res = hc_graphql(mut, {"id": int(book["hc_user_book_id"]), "obj": obj}, token=token)
                    payload = ((res or {}).get("data") or {}).get("update_user_book") or {}
                else:
                    mut = """
                    mutation($obj: UserBookCreateInput!) {
                      insert_user_book(object: $obj) {
                        id
                        error
                        user_book { id rating status_id }
                      }
                    }
                    """
                    obj = {"book_id": int(hc_book_id), "status_id": status_id}
                    if hc_r is not None:
                        obj["rating"] = hc_r
                    res = hc_graphql(mut, {"obj": obj}, token=token)
                    payload = ((res or {}).get("data") or {}).get("insert_user_book") or {}

                if not payload or payload.get("error"):
                    return self._send_json({"error": payload.get("error") or str(res)}, 502)

                ub = payload.get("user_book") or {}
                new_ub_id = ub.get("id") or payload.get("id")
                new_status = HC_STATUS_MAP.get(ub.get("status_id") or status_id, book.get("shelf"))
                new_rating = ub.get("rating") if ub.get("rating") is not None else hc_r
                conn.execute("""
                    UPDATE books SET hc_user_book_id = ?, hc_user_rating = ?, hc_user_status = ?
                    WHERE id = ?
                """, (new_ub_id, new_rating, new_status, book_id))
                conn.commit()
                _invalidate_caches()
                return self._send_json({
                    "synced": True,
                    "hc_user_book_id": new_ub_id,
                    "hc_user_rating": new_rating,
                    "hc_user_status": new_status,
                })
            finally:
                conn.close()

        # POST /api/books/<id>/progress -> Add a manual reading diary / progress update entry
        m_prog = re.match(r"^/api/books/(.+)/progress$", path)
        if m_prog:
            book_id = urllib.parse.unquote(m_prog.group(1))
            body = self._read_json_body()
            note_text = (body.get("note_text") or "").strip()
            raw_page = body.get("page")
            raw_pct = body.get("percent")
            page_val = int(raw_page) if raw_page not in (None, "") and str(raw_page).isdigit() else None
            pct_val = int(raw_pct) if raw_pct not in (None, "") and str(raw_pct).isdigit() else None
            if pct_val is not None:
                pct_val = max(0, min(100, pct_val))
            if page_val is None and pct_val is None and not note_text:
                return self._send_json({"error": "Indica página, porcentaje o un comentario"}, 400)

            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                brow = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not brow:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(brow)
                if pct_val is None and page_val is not None and book.get("pages"):
                    pct_val = max(0, min(100, round(page_val / max(1, book["pages"]) * 100)))
                elif page_val is None and pct_val is not None and book.get("pages"):
                    page_val = max(1, round(book["pages"] * pct_val / 100.0))

                created_at = (body.get("created_at") or "").strip() or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
                prog_id = stable_id("man_prog", book_id, created_at, str(page_val), str(pct_val), note_text[:40])
                entry = {
                    "id": prog_id,
                    "book_id": book_id,
                    "source": "manual",
                    "page": page_val,
                    "percent": pct_val,
                    "note_text": note_text,
                    "created_at": created_at,
                }
                conn.execute(
                    "INSERT OR REPLACE INTO progress_updates VALUES (?,?,?,?,?,?,?)",
                    (entry["id"], book_id, "manual", page_val, pct_val, note_text, created_at),
                )
                prog_cnt = conn.execute("SELECT COUNT(*) FROM progress_updates WHERE book_id = ?", (book_id,)).fetchone()[0]
                conn.execute("UPDATE books SET progress_count = ? WHERE id = ?", (prog_cnt, book_id))
                conn.commit()

                edits = load_json(ctx["manual_edits_path"], {"book_overrides": {}, "manual_highlights": []})
                edits.setdefault("manual_progress", []).append(entry)
                save_json(ctx["manual_edits_path"], edits)

                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                return self._send_json(entry, 201)
            finally:
                conn.close()

        # POST /api/books/<id>/highlights (supports single OR bulk `items` list + tags + favorite)
        m = re.match(r"^/api/books/(.+)/highlights$", path)
        if m:
            book_id = urllib.parse.unquote(m.group(1))
            body = self._read_json_body()
            raw_items = body.get("items") if isinstance(body.get("items"), list) else [body]
            created_list = []

            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                brow = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not brow:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(brow)
                edits = load_json(ctx["manual_edits_path"], {"book_overrides": {}, "manual_highlights": []})
                hl_meta = load_json(ctx["highlight_meta_path"], {"favorites": {}, "tags": {}})

                for idx, item in enumerate(raw_items):
                    quote = (item.get("quote") or "").strip()
                    note = (item.get("note") or "").strip()
                    if not quote and not note:
                        continue
                    if not quote:
                        quote = "[Apunte personal de lectura]"

                    color = (item.get("color") or "yellow").lower()
                    if color not in COLOR_MAP_HEX:
                        color = "yellow"
                    color_hex = COLOR_MAP_HEX[color]
                    chapter = (item.get("chapter") or "").strip()
                    page_raw = item.get("page_number")
                    page_num = int(page_raw) if page_raw not in (None, "") and str(page_raw).isdigit() else None
                    created_at = (item.get("created_at") or "").strip() or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
                    is_fav = 1 if item.get("is_favorite") else 0
                    raw_tags = item.get("tags") or []
                    if isinstance(raw_tags, str):
                        raw_tags = [t.strip().lstrip("#").lower() for t in re.split(r"[,;\s]+", raw_tags) if t.strip()]
                    tags = sorted({t.strip().lstrip("#").lower() for t in raw_tags if t.strip()})

                    progress = round(min(1.0, max(0.0, page_num / max(1, book["pages"]))), 4) if (page_num and book.get("pages")) else None
                    hl_id = stable_id("man_hl", book_id, quote[:60], created_at, str(page_num), str(idx))
                    new_hl = {
                        "id": hl_id,
                        "book_id": book_id,
                        "source": "manual",
                        "quote": quote,
                        "note": note,
                        "color": color,
                        "color_hex": color_hex,
                        "chapter": chapter,
                        "page_number": page_num,
                        "page_is_estimated": 0,
                        "book_progress": progress,
                        "created_at": created_at,
                        "source_url": None,
                        "is_favorite": is_fav,
                        "tags": tags,
                    }
                    edits.setdefault("manual_highlights", []).append(new_hl)
                    if is_fav:
                        hl_meta.setdefault("favorites", {})[hl_id] = True
                    if tags:
                        hl_meta.setdefault("tags", {})[hl_id] = tags

                    conn.execute("""
                        INSERT OR REPLACE INTO highlights (
                            id, book_id, source, quote, note, color, color_hex,
                            chapter, page_number, page_is_estimated, book_progress,
                            created_at, source_url, is_favorite, tags, last_reviewed_at
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """, (
                        new_hl["id"], book_id, "manual", quote, note, color, color_hex,
                        chapter, page_num, 0, progress, created_at, None, is_fav, json.dumps(tags, ensure_ascii=False), ""
                    ))
                    conn.execute("DELETE FROM highlights_fts WHERE highlight_id = ?", (new_hl["id"],))
                    conn.execute("""
                        INSERT INTO highlights_fts (highlight_id, book_id, book_title, author, quote, note, chapter)
                        VALUES (?,?,?,?,?,?,?)
                    """, (new_hl["id"], book_id, book["title"], book["author"], quote, note, chapter))
                    created_list.append(new_hl)

                if not created_list:
                    return self._send_json({"error": "Debes escribir una cita o un apunte."}, 400)

                save_json(ctx["manual_edits_path"], edits)
                save_json(ctx["highlight_meta_path"], hl_meta)

                hl_cnt = conn.execute("SELECT COUNT(*) FROM highlights WHERE book_id = ?", (book_id,)).fetchone()[0]
                nt_cnt = conn.execute("SELECT COUNT(*) FROM highlights WHERE book_id = ? AND TRIM(COALESCE(note,'')) != ''", (book_id,)).fetchone()[0]
                dens = round(hl_cnt / (book["pages"] / 100.0), 2) if book.get("pages") else 0.0
                sources = list(book.get("sources") or [])
                if "manual" not in sources:
                    sources.append("manual")
                conn.execute("""
                    UPDATE books SET highlight_count = ?, note_count = ?, highlight_density = ?, sources = ?
                    WHERE id = ?
                """, (hl_cnt, nt_cnt, dens, json.dumps(sources, ensure_ascii=False), book_id))
                conn.commit()

                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                if len(created_list) == 1 and "items" not in body:
                    return self._send_json(created_list[0], 201)
                return self._send_json({"created": len(created_list), "items": created_list}, 201)
            finally:
                conn.close()

        self.send_error(404)

    def do_PATCH(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if not self._require_write():
            return

        # PATCH /api/account -> Current user updates display_name, library_public, or password
        if path == "/api/account":
            auth = self._auth_state()
            cur_u = auth.get("user")
            if not cur_u:
                return self._send_json({"error": "Debes iniciar sesión con una cuenta de usuario"}, 401)
            try:
                body = self._read_json_body()
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)

            kwargs = {}
            if "display_name" in body:
                kwargs["display_name"] = body.get("display_name")
            if "library_public" in body:
                kwargs["library_public"] = bool(body.get("library_public"))
            new_pw = body.get("new_password")
            if new_pw:
                cur_pw = body.get("current_password") or ""
                if not USER_STORE.verify_user_password(cur_u["id"], cur_pw):
                    return self._send_json({"error": "La contraseña actual es incorrecta"}, 400)
                kwargs["password"] = new_pw

            updated_u, err = USER_STORE.update_user(cur_u["id"], **kwargs)
            if err:
                return self._send_json({"error": err}, 400)
            extra_headers = []
            if new_pw:
                token = AUTH.sign_user_session(updated_u)
                extra_headers.append(("Set-Cookie", self._build_session_cookie_header(token, SESSION_TTL_SECONDS)))
                state_after = AUTH.resolve_state(token)
            else:
                state_after = self._auth_state()
            return self._send_json({"ok": True, "user": updated_u, "auth": state_after}, 200, extra_headers=extra_headers)

        # PATCH /api/admin/users/<user_id> -> Admin updates another user (role, active, public, display_name, password reset)
        m_adm_u = re.match(r"^/api/admin/users/([^/]+)$", path)
        if m_adm_u:
            if not self._require_admin(write_op=True):
                return
            target_id = urllib.parse.unquote(m_adm_u.group(1))
            try:
                body = self._read_json_body()
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)
            kwargs = {}
            if "display_name" in body:
                kwargs["display_name"] = body.get("display_name")
            if "role" in body:
                kwargs["role"] = body.get("role")
            if "is_active" in body:
                kwargs["is_active"] = bool(body.get("is_active"))
            if "library_public" in body:
                kwargs["library_public"] = bool(body.get("library_public"))
            if body.get("password"):
                kwargs["password"] = body.get("password")
            updated_u, err = USER_STORE.update_user(target_id, **kwargs)
            if err:
                return self._send_json({"error": err}, 400)
            extra_headers = []
            auth = self._auth_state()
            if auth.get("user") and auth["user"]["id"] == updated_u["id"] and body.get("password"):
                token = AUTH.sign_user_session(updated_u)
                extra_headers.append(("Set-Cookie", self._build_session_cookie_header(token, SESSION_TTL_SECONDS)))
            return self._send_json({"ok": True, "user": updated_u}, 200, extra_headers=extra_headers)

        # PATCH /api/highlights/<hl_id>/meta -> toggle favorite, concept tags, and/or mark reviewed
        m_hl = re.match(r"^/api/highlights/(.+)/meta$", path)
        if m_hl:
            hl_id = urllib.parse.unquote(m_hl.group(1))
            body = self._read_json_body()
            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT id, is_favorite, tags, last_reviewed_at FROM highlights WHERE id = ?", (hl_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Subrayado no encontrado"}, 404)
                cur_fav = int(row["is_favorite"] or 0)
                cur_rev = row["last_reviewed_at"] or ""
                try:
                    cur_tags = json.loads(row["tags"] or "[]")
                except Exception:
                    cur_tags = []

                if "is_favorite" in body:
                    cur_fav = 1 if body["is_favorite"] else 0
                if "tags" in body:
                    raw_t = body["tags"]
                    if isinstance(raw_t, str):
                        raw_t = [t.strip().lstrip("#").lower() for t in re.split(r"[,;\s]+", raw_t) if t.strip()]
                    cur_tags = sorted({t.strip().lstrip("#").lower() for t in (raw_t or []) if t.strip()})
                if body.get("reviewed"):
                    cur_rev = datetime.now().isoformat(timespec="seconds")

                conn.execute(
                    "UPDATE highlights SET is_favorite = ?, tags = ?, last_reviewed_at = ? WHERE id = ?",
                    (cur_fav, json.dumps(cur_tags, ensure_ascii=False), cur_rev, hl_id),
                )
                conn.commit()

                hl_meta = load_json(ctx["highlight_meta_path"], {"favorites": {}, "tags": {}, "last_reviewed": {}})
                if cur_fav:
                    hl_meta.setdefault("favorites", {})[hl_id] = True
                else:
                    hl_meta.setdefault("favorites", {}).pop(hl_id, None)
                if cur_tags:
                    hl_meta.setdefault("tags", {})[hl_id] = cur_tags
                else:
                    hl_meta.setdefault("tags", {}).pop(hl_id, None)
                if cur_rev:
                    hl_meta.setdefault("last_reviewed", {})[hl_id] = cur_rev
                save_json(ctx["highlight_meta_path"], hl_meta)
                _invalidate_caches(ctx["db_path"])
                return self._send_json({"id": hl_id, "is_favorite": cur_fav, "tags": cur_tags, "last_reviewed_at": cur_rev})
            finally:
                conn.close()

        # PATCH /api/highlights/<hl_id> -> edit an existing manual highlight
        m_hl_edit = re.match(r"^/api/highlights/([^/]+)$", path)
        if m_hl_edit:
            hl_id = urllib.parse.unquote(m_hl_edit.group(1))
            body = self._read_json_body()
            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT * FROM highlights WHERE id = ?", (hl_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Subrayado no encontrado"}, 404)
                if row["source"] != "manual":
                    return self._send_json({"error": "Solo se pueden editar subrayados añadidos manualmente"}, 403)
                hl = _row_to_hl(row)
                book_id = hl["book_id"]
                brow = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                book = _row_to_book(brow) if brow else {"title": "", "author": "", "pages": None}

                quote = (body["quote"].strip() if "quote" in body and body["quote"] is not None else hl["quote"]) or "[Apunte personal de lectura]"
                note = body["note"].strip() if "note" in body and body["note"] is not None else (hl.get("note") or "")
                color = (body.get("color") or hl.get("color") or "yellow").lower()
                if color not in COLOR_MAP_HEX:
                    color = "yellow"
                color_hex = COLOR_MAP_HEX[color]
                chapter = body["chapter"].strip() if "chapter" in body and body["chapter"] is not None else (hl.get("chapter") or "")
                if "page_number" in body:
                    pr = body["page_number"]
                    page_num = int(pr) if pr not in (None, "") and str(pr).isdigit() else None
                else:
                    page_num = hl.get("page_number")
                progress = round(min(1.0, max(0.0, page_num / max(1, book["pages"]))), 4) if (page_num and book.get("pages")) else hl.get("book_progress")

                conn.execute("""
                    UPDATE highlights
                    SET quote = ?, note = ?, color = ?, color_hex = ?, chapter = ?, page_number = ?, book_progress = ?
                    WHERE id = ?
                """, (quote, note, color, color_hex, chapter, page_num, progress, hl_id))
                conn.execute("DELETE FROM highlights_fts WHERE highlight_id = ?", (hl_id,))
                conn.execute("""
                    INSERT INTO highlights_fts (highlight_id, book_id, book_title, author, quote, note, chapter)
                    VALUES (?,?,?,?,?,?,?)
                """, (hl_id, book_id, book["title"], book["author"], quote, note, chapter))

                nt_cnt = conn.execute("SELECT COUNT(*) FROM highlights WHERE book_id = ? AND TRIM(COALESCE(note,'')) != ''", (book_id,)).fetchone()[0]
                conn.execute("UPDATE books SET note_count = ? WHERE id = ?", (nt_cnt, book_id))
                conn.commit()

                edits = load_json(ctx["manual_edits_path"], {"book_overrides": {}, "manual_highlights": []})
                for h_item in edits.get("manual_highlights", []):
                    if h_item.get("id") == hl_id:
                        h_item.update({
                            "quote": quote,
                            "note": note,
                            "color": color,
                            "color_hex": color_hex,
                            "chapter": chapter,
                            "page_number": page_num,
                            "book_progress": progress,
                        })
                        break
                save_json(ctx["manual_edits_path"], edits)
                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                updated_hl = _row_to_hl(conn.execute("SELECT * FROM highlights WHERE id = ?", (hl_id,)).fetchone())
                return self._send_json(updated_hl)
            finally:
                conn.close()

        if path.startswith("/api/books/"):
            book_id = urllib.parse.unquote(path[len("/api/books/"):])
            body = self._read_json_body()
            allowed = {
                "platform", "my_review", "private_notes", "decimal_rating", "primary_genre",
                "synopsis", "date_started", "date_read", "shelf", "language", "pages", "custom_shelves",
            }
            updates = {k: v for k, v in body.items() if k in allowed}
            if not updates:
                return self._send_json({"error": "Sin campos editables válidos"}, 400)

            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)

                if "shelf" in updates and updates["shelf"] not in ("read", "currently-reading", "to-read", "forgotten"):
                    updates.pop("shelf", None)

                if "pages" in updates:
                    if updates["pages"] in (None, ""):
                        updates.pop("pages", None)
                    else:
                        pg = int(updates["pages"])
                        if pg > 0:
                            updates["pages"] = pg
                            updates["highlight_density"] = round((book.get("highlight_count") or 0) / (pg / 100.0), 2)
                            if book.get("reading_seconds") and book["reading_seconds"] >= 600:
                                hours = book["reading_seconds"] / 3600.0
                                pct = (book.get("kobo_percent_read") or 100.0) / 100.0
                                pph = round((pg * max(0.1, pct)) / hours, 1)
                                updates["pages_per_hour"] = pph if 5.0 <= pph <= 180.0 else None
                        else:
                            updates.pop("pages", None)

                if "custom_shelves" in updates:
                    raw_cs = updates["custom_shelves"]
                    if isinstance(raw_cs, str):
                        cs_list = [s.strip() for s in re.split(r"[,;]+", raw_cs) if s.strip()]
                    elif isinstance(raw_cs, list):
                        cs_list = [str(s).strip() for s in raw_cs if str(s).strip()]
                    else:
                        cs_list = []
                    updates["custom_shelves"] = cs_list

                # Save to manual_edits.json (with per-field metadata for Goodreads-first reconciliation)
                cur_gr_source = (_get_meta_cached(conn, ctx) or {}).get("goodreads_source") or ""
                now_iso = datetime.now().isoformat(timespec="seconds")
                edits = load_json(ctx["manual_edits_path"], {"book_overrides": {}, "book_overrides_meta": {}, "manual_highlights": []})
                ov_fields = {k: v for k, v in updates.items() if k in allowed}
                edits.setdefault("book_overrides", {}).setdefault(book_id, {}).update(ov_fields)
                bm = edits.setdefault("book_overrides_meta", {}).setdefault(book_id, {})
                for field_name in ov_fields:
                    prev_meta = bm.get(field_name) if isinstance(bm.get(field_name), dict) else {}
                    if prev_meta.get("gr_source") == cur_gr_source and "base_value" in prev_meta:
                        base_val = prev_meta["base_value"]
                    else:
                        base_val = book.get(field_name)
                    bm[field_name] = {
                        "updated_at": now_iso,
                        "base_value": base_val,
                        "gr_source": cur_gr_source,
                    }
                save_json(ctx["manual_edits_path"], edits)

                # Recompute rating_delta if decimal_rating changed
                if "decimal_rating" in updates:
                    if updates["decimal_rating"] in (None, ""):
                        updates["decimal_rating"] = None
                        updates["rating_delta"] = None
                    else:
                        dr = float(updates["decimal_rating"])
                        updates["decimal_rating"] = dr
                        if book.get("average_rating"):
                            updates["rating_delta"] = round(dr - float(book["average_rating"]), 2)
                if "primary_genre" in updates and updates["primary_genre"]:
                    nf_set = get_nonfiction_genres()
                    updates["is_fiction"] = 0 if updates["primary_genre"] in nf_set else 1
                if "language" in updates and updates["language"]:
                    updates["language_source"] = "manual"

                db_updates = dict(updates)
                if "custom_shelves" in db_updates:
                    db_updates["custom_shelves"] = json.dumps(db_updates["custom_shelves"], ensure_ascii=False)

                set_sql = ", ".join(f"{k} = ?" for k in db_updates.keys())
                conn.execute(f"UPDATE books SET {set_sql} WHERE id = ?", list(db_updates.values()) + [book_id])
                conn.commit()
                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])

                updated = _row_to_book(conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())
                return self._send_json(updated)
            finally:
                conn.close()

        self.send_error(404)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if not self._require_write():
            return

        # Admin: delete user
        m_del_u = re.match(r"^/api/admin/users/([^/]+)$", path)
        if m_del_u:
            if not self._require_admin(write_op=True):
                return
            target_id = urllib.parse.unquote(m_del_u.group(1))
            ok, err = USER_STORE.delete_user(target_id)
            if not ok:
                return self._send_json({"error": err or "No se pudo eliminar el usuario"}, 400)
            return self._send_json({"deleted": target_id})

        # Admin: delete invitation
        m_del_inv = re.match(r"^/api/admin/invitations/([^/]+)$", path)
        if m_del_inv:
            if not self._require_admin(write_op=True):
                return
            code = urllib.parse.unquote(m_del_inv.group(1))
            if not USER_STORE.delete_invitation(code):
                return self._send_json({"error": "Invitación no encontrada"}, 404)
            return self._send_json({"deleted": code})

        if path.startswith("/api/highlights/"):
            hl_id = urllib.parse.unquote(path[len("/api/highlights/"):])
            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT book_id, source FROM highlights WHERE id = ?", (hl_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "No encontrado"}, 404)
                if row["source"] != "manual":
                    return self._send_json({"error": "Solo se pueden borrar subrayados añadidos manualmente"}, 403)
                book_id = row["book_id"]

                conn.execute("DELETE FROM highlights WHERE id = ?", (hl_id,))
                conn.execute("DELETE FROM highlights_fts WHERE highlight_id = ?", (hl_id,))

                brow = conn.execute("SELECT pages FROM books WHERE id = ?", (book_id,)).fetchone()
                pages = brow["pages"] if brow else None
                hl_cnt = conn.execute("SELECT COUNT(*) FROM highlights WHERE book_id = ?", (book_id,)).fetchone()[0]
                nt_cnt = conn.execute("SELECT COUNT(*) FROM highlights WHERE book_id = ? AND TRIM(COALESCE(note,'')) != ''", (book_id,)).fetchone()[0]
                dens = round(hl_cnt / (pages / 100.0), 2) if pages else 0.0
                conn.execute("UPDATE books SET highlight_count = ?, note_count = ?, highlight_density = ? WHERE id = ?", (hl_cnt, nt_cnt, dens, book_id))
                conn.commit()

                edits = load_json(ctx["manual_edits_path"], {"book_overrides": {}, "manual_highlights": []})
                edits["manual_highlights"] = [h for h in edits.get("manual_highlights", []) if h.get("id") != hl_id]
                save_json(ctx["manual_edits_path"], edits)

                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                return self._send_json({"deleted": hl_id})
            finally:
                conn.close()

        if path.startswith("/api/books/"):
            book_id = urllib.parse.unquote(path[len("/api/books/"):])
            ctx, _ = self._resolve_library_context(for_write=True)
            if ctx.get("is_primary", True) and not book_id.startswith("manual:"):
                return self._send_json({"error": "Solo se pueden eliminar libros añadidos manualmente"}, 403)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT id FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                conn.execute("DELETE FROM highlights_fts WHERE book_id = ?", (book_id,))
                conn.execute("DELETE FROM highlights WHERE book_id = ?", (book_id,))
                conn.execute("DELETE FROM progress_updates WHERE book_id = ?", (book_id,))
                conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
                conn.commit()

                edits = load_json(ctx["manual_edits_path"], {"book_overrides": {}, "manual_highlights": []})
                edits["manual_books"] = [b for b in edits.get("manual_books", []) if b.get("id") != book_id]
                edits["manual_highlights"] = [h for h in edits.get("manual_highlights", []) if h.get("book_id") != book_id]
                edits["manual_progress"] = [p for p in edits.get("manual_progress", []) if p.get("book_id") != book_id]
                edits.get("book_overrides", {}).pop(book_id, None)
                save_json(ctx["manual_edits_path"], edits)
                _invalidate_caches(ctx["db_path"])
                return self._send_json({"deleted": book_id})
            finally:
                conn.close()

        self.send_error(404)


class ExclusiveThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"


def main():
    parser = argparse.ArgumentParser(description="Servidor de Mi Biblioteca de Lecturas")
    parser.add_argument("--host", default=os.environ.get("BIBLIOTECA_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("BIBLIOTECA_PORT", "8765")))
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--read-only", action="store_true", help="Bloquea toda edición, Hardcover, pipeline y notas privadas")
    parser.add_argument("--admin-password", default="", help="Contraseña (o hash pbkdf2_sha256) para desbloquear edición/admin")
    parser.add_argument("--viewer-password", default="", help="Contraseña (o hash pbkdf2_sha256) requerida para ver la biblioteca")
    parser.add_argument("--hash-password", action="store_true", help="Genera un hash PBKDF2 seguro para pegar en config/secrets.json y sale")
    parser.add_argument("--create-admin", action="store_true", help="Crea la cuenta principal de administrador en data/users.db y sale")
    parser.add_argument("--trust-proxy", action="store_true", help="Confía en X-Forwarded-For desde cualquier proxy inverso (por defecto solo loopback)")
    args = parser.parse_args()

    global _trust_proxy
    _trust_proxy = bool(args.trust_proxy) or parse_bool_env(os.environ.get("BIBLIOTECA_TRUST_PROXY", ""))

    if args.hash_password:
        pwd = getpass.getpass("Introduce la contraseña a hashear: ")
        if not pwd:
            print("Cancelado: contraseña vacía.")
            sys.exit(1)
        pwd2 = getpass.getpass("Repite la contraseña: ")
        if pwd != pwd2:
            print("ERROR: Las contraseñas no coinciden.")
            sys.exit(1)
        print("\nPega este valor en config/secrets.json (como admin_password_hash o viewer_password_hash):")
        print(hash_password(pwd))
        return

    if args.create_admin:
        uname = input("Nombre de usuario del administrador (ej. mario): ").strip()
        dname = input("Nombre visible (ej. Mario): ").strip()
        pwd = getpass.getpass("Contraseña (mínimo 6 caracteres): ")
        pwd2 = getpass.getpass("Repite la contraseña: ")
        if pwd != pwd2:
            print("ERROR: Las contraseñas no coinciden.")
            sys.exit(1)
        user, err = USER_STORE.bootstrap_primary_admin(uname, pwd, display_name=dname, library_public=True)
        if err:
            print(f"ERROR: {err}")
            sys.exit(1)
        print(f"Cuenta de administrador creada: @{user['username']} ({user['display_name']})")
        return

    if not os.path.exists(DB_PATH):
        print(f"ERROR: No existe {DB_PATH}. Ejecuta primero: python pipeline/run_all.py")
        sys.exit(1)

    auth_cfg = _load_auth_config(args)
    AUTH.configure(**auth_cfg)

    display_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{display_host}:{args.port}"
    server = ExclusiveThreadingHTTPServer((args.host, args.port), LibraryHandler)

    if AUTH.strict_read_only and AUTH.has_viewer_password:
        mode_desc = "privado solo lectura (requiere contraseña de visitante; edición deshabilitada)"
    elif AUTH.strict_read_only:
        mode_desc = "solo lectura estricto (edición, Hardcover, pipeline y notas privadas bloqueados)"
    elif AUTH.accounts_enabled and AUTH.has_viewer_password:
        mode_desc = "multiusuario privado (requiere iniciar sesión o contraseña de visitante)"
    elif AUTH.accounts_enabled:
        mode_desc = "multiusuario (invitados solo lectura · cuentas independientes por invitación)"
    elif AUTH.has_admin_password and AUTH.has_viewer_password:
        mode_desc = "privado con roles (visitantes con contraseña solo lectura · admin con contraseña)"
    elif AUTH.has_admin_password:
        mode_desc = "visitantes solo lectura · admin protegido por contraseña"
    elif AUTH.has_viewer_password:
        mode_desc = "privado solo lectura (requiere contraseña de visitante)"
    else:
        mode_desc = "local abierto (sin contraseña)"

    print(f"Biblioteca_App escuchando en http://{args.host}:{args.port}  (Ctrl+C para salir)")
    print(f"Seguridad: {mode_desc}")
    if args.host not in ("127.0.0.1", "localhost", "::1") and not AUTH.strict_read_only and not AUTH.has_admin_password and not AUTH.accounts_enabled:
        print("AVISO: El servidor escucha fuera de 127.0.0.1 sin contraseña ni --read-only.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")


if __name__ == "__main__":
    main()
