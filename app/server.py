import argparse
import concurrent.futures
import getpass
import gzip
import html as html_lib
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
from typing import Optional
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(APP_DIR)
STATIC_DIR = os.path.join(APP_DIR, "static")
ASSETS_DIR = os.path.join(PROJECT_ROOT, "assets")
PIPELINE_DIR = os.path.join(PROJECT_ROOT, "pipeline")
DATA_DIR = os.environ.get("BIBLIOTECA_DATA_DIR") or os.path.join(PROJECT_ROOT, "data")
CONFIG_DIR = os.path.join(PROJECT_ROOT, "config")
DB_PATH = os.path.join(DATA_DIR, "library.db")
JSON_PATH = os.path.join(DATA_DIR, "library.json")
MANUAL_EDITS_PATH = os.path.join(DATA_DIR, "manual_edits.json")
HIGHLIGHT_META_PATH = os.path.join(DATA_DIR, "highlight_meta.json")
USERS_DB_PATH = os.environ.get("BIBLIOTECA_USERS_DB") or os.path.join(DATA_DIR, "users.db")
USERS_DATA_DIR = os.environ.get("BIBLIOTECA_USERS_DATA_DIR") or os.path.join(DATA_DIR, "users")
SECRETS_PATH = os.environ.get("BIBLIOTECA_SECRETS_PATH") or os.path.join(CONFIG_DIR, "secrets.json")
BOOKDIVE_INDEX_DB_PATH = os.environ.get("BIBLIOTECA_BOOKDIVE_DB") or os.path.join(DATA_DIR, "bookdive_index.db")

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
from bookdive import (  # noqa: E402
    DIMENSIONS as BOOKDIVE_DIMENSIONS,
    build_bookdive_corpus,
    compute_correlation_matrix,
    compute_neighborhood_graph,
    filter_corpus as filter_bookdive_corpus,
    search_books_autocomplete,
    search_by_seeds,
    search_by_sliders,
)
from cover_fetcher import fetch_cover_for_book, file_md5, is_cover_missing_or_placeholder  # noqa: E402
from device_sync import sync_devices  # noqa: E402
from enrich_ratings import HC_STATUS_MAP, fetch_hardcover_my_library, get_hardcover_token, hc_graphql  # noqa: E402
from goodreads_fetch import (  # noqa: E402
    fetch_synopsis_for_book,
    get_goodreads_reviews_cached,
    goodreads_reviews_url,
)
from catalog import enrich as enrich_from_catalog  # noqa: E402
from ingest_goodreads import find_latest_goodreads_csv  # noqa: E402
from library_import import import_goodreads, insert_book, valid_date  # noqa: E402
from annotation_import import MAX_UPLOAD, import_annotations  # noqa: E402
from quote_context import get_quote_context, has_ebook_sources, invalidate_catalog_cache  # noqa: E402
from discovery import recommend_external  # noqa: E402
from recommender import compute_recommendations  # noqa: E402
from users import DEFAULT_PUBLIC_PREFS, UserStore, get_library_stats, init_empty_library_db, normalize_public_prefs  # noqa: E402
from utils import (  # noqa: E402
    COLOR_MAP_HEX,
    get_macro_genres,
    get_nonfiction_genres,
    load_json,
    resolve_zlibrary_download_dir,
    save_json,
    stable_id,
    update_json,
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
    "paused": 4,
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
_cache_generations = defaultdict(int)
_analytics_cache = {}
_meta_cache = {}
_bookdive_cache = {}
_index_html_cache = {"sig": None, "etag": "", "data": b""}
_db_schema_lock = threading.Lock()
_db_schema_ready_mtime = {}
_trust_proxy = False
_zlibrary_dl_lock = threading.Lock()
_zlibrary_downloading_books = set()


def _snapshot_pipeline_state() -> dict:
    return {
        **_pipeline_state,
        "logs": list(_pipeline_state.get("logs") or []),
    }


def _snapshot_covers_state(scope_key: str) -> dict:
    st = _get_covers_state(scope_key)
    return {
        **st,
        "recent": list(st.get("recent") or []),
        "updated_ids": list(st.get("updated_ids") or []),
    }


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
        ctx["can_download_zlibrary"] = bool(missing_epub and zlib_ready)
        ctx["can_retry_zlibrary"] = bool(mismatch_edition and zlib_ready)
    else:
        ctx["zlibrary_configured"] = False
        ctx["can_download_zlibrary"] = False
        ctx["can_retry_zlibrary"] = False
    return ctx, None


def _invalidate_caches(db_path: str = None):
    global _cache_version
    with _cache_lock:
        if db_path:
            _cache_generations[db_path] += 1
            _analytics_cache.pop(db_path, None)
            _meta_cache.pop(db_path, None)
            _bookdive_cache.pop(db_path, None)
            _cover_check_cache.clear()
        else:
            _cache_version += 1
            _cache_generations.clear()
            _analytics_cache.clear()
            _meta_cache.clear()
            _bookdive_cache.clear()
            _cover_check_cache.clear()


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
            for col, ctype in (("series_name", "TEXT"), ("series_position", "REAL"), ("series_total", "INTEGER"), ("series_catalog", "TEXT"),
                              ("dnf_reason", "TEXT"), ("dnf_page", "INTEGER"), ("dnf_percent", "REAL"),
                              ("dnf_at", "TEXT"), ("paused_at", "TEXT"),
                              ("paused_page", "INTEGER"), ("paused_percent", "REAL")):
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
            for idx_sql in (
                "CREATE INDEX IF NOT EXISTS idx_hl_fav_created ON highlights(is_favorite DESC, created_at DESC)",
                "CREATE INDEX IF NOT EXISTS idx_hl_reviewed ON highlights(last_reviewed_at)",
                "CREATE INDEX IF NOT EXISTS idx_prog_created ON progress_updates(created_at DESC)",
            ):
                try:
                    conn.execute(idx_sql)
                except Exception:
                    pass
            if changed:
                conn.commit()
        except Exception:
            pass
        _db_schema_ready_mtime[target_db] = _db_mtime_ns(target_db)


def _get_meta_cached(conn, ctx: dict = None) -> dict:
    target_db = (ctx or {}).get("db_path") or DB_PATH
    is_primary = (ctx or {}).get("is_primary", True)
    with _cache_lock:
        gen = _cache_generations[target_db]
        db_sig = (_db_mtime_ns(target_db), _cache_version, gen)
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
        if _cache_generations[target_db] == gen and _cache_version == db_sig[1]:
            _meta_cache[target_db] = {"key": (_db_mtime_ns(target_db), _cache_version, gen), "data": meta}
    return meta


def _get_analytics_cached(conn, ctx: dict = None) -> dict:
    target_db = (ctx or {}).get("db_path") or DB_PATH
    with _cache_lock:
        gen = _cache_generations[target_db]
        sig = (_db_mtime_ns(target_db), _cache_version, gen)
        ent = _analytics_cache.get(target_db)
        if ent and ent["key"] == sig and ent["data"] is not None:
            return ent["data"]
    data = _compute_analytics(conn)
    with _cache_lock:
        if _cache_generations[target_db] == gen and _cache_version == sig[1]:
            _analytics_cache[target_db] = {"key": (_db_mtime_ns(target_db), _cache_version, gen), "data": data}
            if len(_analytics_cache) > 24:
                _analytics_cache.pop(next(iter(_analytics_cache)))
    return data


def _get_bookdive_corpus_cached(conn, ctx: dict = None) -> dict:
    target_db = (ctx or {}).get("db_path") or DB_PATH
    idx_path = os.environ.get("BIBLIOTECA_BOOKDIVE_DB") or BOOKDIVE_INDEX_DB_PATH
    with _cache_lock:
        gen = _cache_generations[target_db]
        sig = (_db_mtime_ns(target_db), _db_mtime_ns(idx_path), _cache_version, gen)
        ent = _bookdive_cache.get(target_db)
        if ent and ent["key"] == sig and ent["data"] is not None:
            return ent["data"]
    books = [_row_to_book(r) for r in conn.execute("SELECT * FROM books").fetchall()]
    corpus = build_bookdive_corpus(
        books, index_db_path=idx_path, include_seed=not os.environ.get("BIBLIOTECA_BOOKDIVE_DB"),
    )
    with _cache_lock:
        if _cache_generations[target_db] == gen and _cache_version == sig[2]:
            _bookdive_cache[target_db] = {"key": (_db_mtime_ns(target_db), _db_mtime_ns(idx_path), _cache_version, gen), "data": corpus}
            if len(_bookdive_cache) > 10:
                _bookdive_cache.pop(next(iter(_bookdive_cache)))
    return corpus


def _load_reading_goals(ctx: dict = None) -> dict:
    edits_path = (ctx or {}).get("manual_edits_path") or MANUAL_EDITS_PATH
    edits = load_json(edits_path, {})
    goals = edits.get("reading_goals")
    return goals if isinstance(goals, dict) else {}


def _library_root(ctx):
    if ctx.get("is_primary"):
        return DATA_DIR if os.environ.get("BIBLIOTECA_DATA_DIR") else PROJECT_ROOT
    return os.path.dirname(ctx["db_path"])


def _is_bad_cover(cover_path, ctx):
    if not cover_path:
        return True
    root = _library_root(ctx)
    key = os.path.join(root, str(cover_path).replace("\\", "/"))
    with _cache_lock:
        cached = _cover_check_cache.get(key)
    if cached is not None:
        return cached
    bad = is_cover_missing_or_placeholder(cover_path, app_root=root)
    with _cache_lock:
        if len(_cover_check_cache) > 4096:
            _cover_check_cache.clear()
        _cover_check_cache[key] = bad
    return bad


def _persist_book_synopsis(conn, book_id: str, synopsis: str, source: str = "", book: dict = None, ctx: dict = None):
    conn.execute("UPDATE books SET synopsis = ? WHERE id = ?", (synopsis, book_id))
    conn.commit()
    try:
        cache_path = os.path.join(_library_root(ctx or {"is_primary": True}), "cache", "api_cache.json")
        key = ((book or {}).get("isbn13") or book_id)
        def _mut_cache(cache):
            cache.setdefault("books", {})
            ent = cache["books"].setdefault(key, {})
            ent["synopsis"] = synopsis
            if source:
                ent["synopsis_source"] = source
            ent["synopsis_checked"] = True
        update_json(cache_path, lambda: {"books": {}, "authors": {}}, _mut_cache)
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
    update_json(
        edits_path,
        lambda: {"book_overrides": {}, "manual_highlights": []},
        lambda edits: edits.setdefault("book_overrides", {}).setdefault(book_id, {}).__setitem__("cover_path", rel_cover_path),
    )
    _invalidate_caches((ctx or {}).get("db_path"))
    with _cache_lock:
        _cover_check_cache[os.path.join(_library_root(ctx or {"is_primary": True}), rel_cover_path)] = False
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


DNF_REASONS = ("momento", "ritmo", "estilo", "tema", "otro")
DNF_FIELDS = ("dnf_reason", "dnf_page", "dnf_percent", "dnf_at", "paused_at", "paused_page", "paused_percent")


def _normalize_reading_state(updates: dict, book: dict) -> Optional[str]:
    """Validate and complete abandon/pause data in-place. Returns an error message or None.

    "" means "cleared" (kept as "" so the manual override can erase it later).
    """
    today = datetime.now().date().isoformat()
    old_shelf = book.get("shelf")
    new_shelf = updates.get("shelf", old_shelf)

    if "dnf_reason" in updates:
        r = updates["dnf_reason"]
        if r in (None, ""):
            updates["dnf_reason"] = ""
        elif r not in DNF_REASONS:
            return "El motivo de abandono no es válido."
    for pre in ("dnf", "paused"):
        if f"{pre}_percent" in updates:
            v = updates[f"{pre}_percent"]
            if v in (None, ""):
                updates[f"{pre}_percent"] = ""
            else:
                try:
                    v = round(float(v), 1)
                except (TypeError, ValueError, OverflowError):
                    return "El punto de parada no es válido."
                if not 0 <= v <= 100:
                    return "El porcentaje debe estar entre 0 y 100."
                updates[f"{pre}_percent"] = v
        if f"{pre}_page" in updates:
            v = updates[f"{pre}_page"]
            if v in (None, ""):
                updates[f"{pre}_page"] = ""
            else:
                try:
                    v = int(v)
                except (TypeError, ValueError, OverflowError):
                    return "La página de parada no es válida."
                if not 0 <= v <= 1000000:
                    return "La página de parada no es válida."
                updates[f"{pre}_page"] = v
    for f in ("dnf_at", "paused_at"):
        if f in updates:
            if updates[f] in (None, ""):
                updates[f] = ""
            else:
                day = valid_date(updates[f])
                if not day:
                    return "La fecha no es válida."
                updates[f] = day

    pages = updates.get("pages") or book.get("pages")
    if pages:
        for pre in ("dnf", "paused"):
            pct, pg = updates.get(f"{pre}_percent"), updates.get(f"{pre}_page")
            if pg not in (None, "") and pct in (None, "") and f"{pre}_percent" not in updates:
                updates[f"{pre}_percent"] = round(min(100.0, pg * 100.0 / pages), 1)
            elif pct not in (None, "") and pg in (None, "") and f"{pre}_page" not in updates:
                updates[f"{pre}_page"] = int(round(pct * pages / 100.0))

    if new_shelf == "forgotten" and old_shelf != "forgotten" and "dnf_at" not in updates:
        updates["dnf_at"] = today
    if new_shelf == "paused" and old_shelf != "paused" and "paused_at" not in updates:
        updates["paused_at"] = today
    if new_shelf != "forgotten":
        for f in ("dnf_reason", "dnf_page", "dnf_percent", "dnf_at"):
            if book.get(f) not in (None, "") or f in updates:
                updates[f] = ""
    if new_shelf != "paused":
        for f in ("paused_at", "paused_page", "paused_percent"):
            if book.get(f) not in (None, "") or f in updates:
                updates[f] = ""
    return None


def _dnf_stats(books: list) -> dict:
    dnf = [b for b in books if b.get("shelf") == "forgotten"]
    pcts = sorted(b["dnf_percent"] for b in dnf if b.get("dnf_percent") is not None)
    pages = sorted(b["dnf_page"] for b in dnf if b.get("dnf_page"))
    median = lambda xs: xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2
    return {
        "count": len(dnf),
        "with_position": len(pcts),
        "median_percent": round(median(pcts), 1) if pcts else None,
        "median_page": int(round(median(pages))) if pages else None,
        "reasons": dict(Counter(b["dnf_reason"] for b in dnf if b.get("dnf_reason"))),
        "paused": sum(1 for b in books if b.get("shelf") == "paused"),
    }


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
    books = [enrich_from_catalog(_row_to_book(r)) for r in cur.execute("SELECT * FROM books").fetchall()]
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
        col = h.get("color") or "none"
        src = h.get("source") or "kobo"
        gen = h.get("primary_genre") or "Otros"
        color_counts[col] += 1
        if (h.get("note") or "").strip():
            color_notes[col] += 1
        color_by_source[src][col] += 1
        color_by_genre[gen][col] += 1

    # 3. Reading speed (pages/hour) from Kobo books
    speeds = [b["pages_per_hour"] for b in books if b.get("pages_per_hour")]
    avg_pph = round(sum(speeds) / len(speeds), 1) if speeds else None
    speed_by_lang = defaultdict(list)
    speed_by_genre = defaultdict(list)
    for b in books:
        if b.get("pages_per_hour"):
            if b.get("language"):
                speed_by_lang[b["language"]].append(b["pages_per_hour"])
            speed_by_genre[b.get("primary_genre") or "Otros"].append(b["pages_per_hour"])

    # 4. Anti-library (TBR) analytics
    tbr_pages = sum(b.get("pages") or 0 for b in tbr_books)
    tbr_hours_est = (round(tbr_pages / avg_pph, 1)
                     if avg_pph and tbr_pages and all(b.get("pages") for b in tbr_books) else None)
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
        if not b.get("language"):
            continue
        lg = b["language"].lower()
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
            "years": sorted({h["created_at"][:4] for h in hls if re.match(r"^\d{4}-", h.get("created_at") or "")}, reverse=True),
            "genres": sorted({h["primary_genre"] for h in hls if h.get("primary_genre")}),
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
        "dnf": _dnf_stats(books),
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
    if os.environ.get("BIBLIOTECA_DATA_DIR") or (ctx is not None and not ctx.get("sync_vault", True)):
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


def _import_goodreads_csv_into_ctx(ctx: dict, csv_text: str, **options) -> dict:
    conn = _conn(ctx)
    try:
        with conn:
            result = import_goodreads(conn, ctx, csv_text, **options)
        if not options.get("preview"):
            _invalidate_caches(ctx["db_path"])
        return result
    finally:
        conn.close()


USER_STORE = UserStore(USERS_DB_PATH, DATA_DIR, USERS_DATA_DIR)
AUTH = AuthManager()
AUTH.bind_user_store(USER_STORE)


def _safe_join_under_status(base_dir: str, rel_path: str):
    """Return (full_path, status_code). 403 for traversal/invalid path, 404 for missing file."""
    if not rel_path or "\x00" in rel_path:
        return None, 403
    rel_clean = rel_path.replace("\\", "/").lstrip("/")
    if not rel_clean:
        return None, 403
    base_real = os.path.realpath(base_dir)
    full_real = os.path.realpath(os.path.join(base_real, rel_clean))
    try:
        if os.path.commonpath([base_real, full_real]) != base_real:
            return None, 403
    except ValueError:
        return None, 403
    if not os.path.isfile(full_real):
        return None, 404
    return full_real, 200


def _safe_join_under(base_dir: str, rel_path: str):
    full, _ = _safe_join_under_status(base_dir, rel_path)
    return full


def _parse_pos_int(raw, *, min_val: int = 0, max_val: int = 1000000):
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    s = str(raw).strip()
    if not re.fullmatch(r"[0-9]{1,7}", s):
        return None
    val = int(s)
    if min_val <= val <= max_val:
        return val
    return None


def _visitor_profile_prefs(ctx: dict):
    if not ctx or ctx.get("can_write_target") or not ctx.get("is_viewing_other"):
        return None
    owner = ctx.get("owner")
    if not owner:
        return None
    return normalize_public_prefs(owner.get("public_prefs"))


def _attach_reading_now(conn, books: list, show_diary: bool, show_highlights: bool) -> None:
    """Completa los libros en curso con lo que necesita «Leyendo ahora» en Inicio.

    reading_page / reading_percent: el dato más reciente entre el diario (página o
    porcentaje) y la cita con página más avanzada. reading_since: fecha de inicio o,
    si falta, el primer avance o cita. last_highlight: la última cita apuntada.
    """
    for b in books:
        if b.get("shelf") != "currently-reading":
            continue
        pages = b.get("pages") or 0
        candidates = []
        firsts = []
        if show_diary:
            row = conn.execute("""
                SELECT page, percent, created_at FROM progress_updates
                WHERE book_id = ? AND (page IS NOT NULL OR percent IS NOT NULL)
                ORDER BY created_at DESC, rowid DESC LIMIT 1
            """, (b["id"],)).fetchone()
            if row:
                page = row["page"]
                pct = row["percent"]
                if page is None and pct is not None and pages:
                    page = round(pages * pct / 100.0)
                if pct is None and page is not None and pages:
                    pct = 100.0 * page / pages
                candidates.append((row["created_at"] or "", page, pct))
            first = conn.execute("SELECT MIN(created_at) FROM progress_updates WHERE book_id = ?", (b["id"],)).fetchone()[0]
            if first:
                firsts.append(first)
        if show_highlights:
            row = conn.execute("""
                SELECT page_number, book_progress, created_at FROM highlights
                WHERE book_id = ? AND (page_number IS NOT NULL OR book_progress IS NOT NULL)
                ORDER BY COALESCE(book_progress, 1.0 * page_number / NULLIF(?, 0)) DESC, created_at DESC LIMIT 1
            """, (b["id"], pages)).fetchone()
            if row:
                page = row["page_number"]
                pct = row["book_progress"] * 100.0 if row["book_progress"] is not None else None
                if pct is None and page is not None and pages:
                    pct = 100.0 * page / pages
                if page is None and pct is not None and pages:
                    page = round(pages * pct / 100.0)
                candidates.append((row["created_at"] or "", page, pct))
            last = conn.execute("""
                SELECT id, quote, page_number, color, created_at FROM highlights
                WHERE book_id = ? AND quote != '[Apunte personal de lectura]'
                ORDER BY created_at DESC, rowid DESC LIMIT 1
            """, (b["id"],)).fetchone()
            b["last_highlight"] = dict(last) if last else None
            first = conn.execute("SELECT MIN(created_at) FROM highlights WHERE book_id = ?", (b["id"],)).fetchone()[0]
            if first:
                firsts.append(first)
        if candidates:
            created_at, page, pct = max(candidates, key=lambda c: c[0])
            b["reading_page"] = max(0, min(pages, int(page))) if (page is not None and pages) else page
            b["reading_percent"] = max(0.0, min(100.0, round(pct, 1))) if pct is not None else None
            b["reading_updated_at"] = created_at
        b["reading_since"] = (b.get("date_started") or "")[:10] or (min(firsts)[:10] if firsts else "")


def _sanitize_book_for_visitor(book: dict, prefs: dict = None) -> dict:
    if not book:
        return book
    clean = dict(book)
    clean["private_notes"] = ""
    if prefs is not None:
        if not prefs.get("show_reviews", True):
            clean["my_review"] = ""
        if not prefs.get("show_highlights", True):
            clean["highlight_count"] = 0
        if not prefs.get("show_diary", False):
            clean["progress_count"] = 0
    return clean


def _sanitize_hl_for_visitor(hl: dict, prefs: dict = None) -> dict:
    if not hl:
        return hl
    if prefs is not None and not prefs.get("show_notes", False):
        clean = dict(hl)
        clean["note"] = ""
        return clean
    return hl


def _sanitize_analytics_for_visitor(analytics: dict, prefs: dict = None) -> dict:
    if not analytics or prefs is None:
        return analytics
    if not prefs.get("show_stats", True):
        return {}
    out = dict(analytics)
    if not prefs.get("show_highlights", True):
        out["colors"] = {}
    if isinstance(out.get("wrapped"), dict):
        wrapped = dict(out["wrapped"])
        by_year = wrapped.get("by_year")
        if isinstance(by_year, dict):
            new_by_year = {}
            for yr, ydata in by_year.items():
                if not isinstance(ydata, dict):
                    new_by_year[yr] = ydata
                    continue
                yd = dict(ydata)
                if not prefs.get("show_reviews", True):
                    yd["reviews"] = []
                    yd["review"] = None
                if not prefs.get("show_highlights", True):
                    yd["highlights_created"] = 0
                new_by_year[yr] = yd
            wrapped["by_year"] = new_by_year
        out["wrapped"] = wrapped
    return out


def _load_auth_config(args) -> dict:
    return load_auth_config(args, SECRETS_PATH, load_json)


# Scripts y estilos locales; jsDelivr solo para el OCR (Tesseract.js carga su
# worker como blob: y su núcleo WebAssembly y datos de idioma desde el CDN).
# Las portadas pueden venir de cualquier origen HTTPS.
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://cdn.jsdelivr.net 'wasm-unsafe-eval'",
    "worker-src 'self' blob:",
    "connect-src 'self' https://cdn.jsdelivr.net",
    "img-src 'self' data: blob: https:",
    "style-src 'self' 'unsafe-inline'",
    "font-src 'self'",
    "manifest-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])


def accepts_gzip(accept_encoding: str) -> bool:
    """True si Accept-Encoding admite gzip respetando q-values (gzip;q=0 lo rechaza)."""
    explicit = None
    wildcard = None
    for part in (accept_encoding or "").split(","):
        token, _, params = part.strip().partition(";")
        token = token.strip().lower()
        if not token:
            continue
        q = 1.0
        for param in params.split(";"):
            key, _, value = param.strip().partition("=")
            if key.strip().lower() == "q":
                try:
                    q = float(value.strip())
                except ValueError:
                    q = 0.0
        if token in ("gzip", "x-gzip"):
            explicit = q if explicit is None else max(explicit, q)
        elif token == "*":
            wildcard = q
    if explicit is not None:
        return explicit > 0
    return wildcard is not None and wildcard > 0


class LibraryHandler(BaseHTTPRequestHandler):
    def setup(self):
        try:
            self.request.settimeout(30.0)
        except OSError:
            pass
        super().setup()

    def log_message(self, fmt, *args):
        # Quiet clean logging
        pass

    def _accepts_gzip(self) -> bool:
        return accepts_gzip(self.headers.get("Accept-Encoding") or "")

    def _send_security_headers(self):
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")

    def _is_https_request(self) -> bool:
        xfp = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        return xfp == "https"

    def _client_key(self) -> str:
        peer = self.client_address[0] if self.client_address else "unknown"
        if _trust_proxy or peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            raw_xff = self.headers.get("X-Forwarded-For") or ""
            parts = [p.strip() for p in raw_xff.split(",") if p.strip()]
            if parts:
                # Standard reverse proxies append the real peer IP to the right;
                # using the rightmost entry prevents leftmost spoofing bypasses.
                return parts[-1]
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

    def handle_one_request(self):
        # All permission checks and storage resolution must use the same identity.
        self._request_auth = None
        return super().handle_one_request()

    @staticmethod
    def _with_integrations(state):
        if not state.get("can_sync"):
            return dict(state, hardcover=False, pipeline=False, local_context=False)
        # run_all.py writes the main vault and needs a local export as its source.
        # A browser import or an isolated data directory isn't that source.
        try:
            local = not os.environ.get("BIBLIOTECA_DATA_DIR") and bool(find_latest_goodreads_csv())
        except OSError:
            local = False
        local_context = not os.environ.get("BIBLIOTECA_DATA_DIR") and (has_ebook_sources() or is_zlibrary_configured())
        return dict(state, hardcover=bool(get_hardcover_token()), pipeline=local, local_context=local_context)

    def _auth_state(self, *, refresh=False) -> dict:
        if not refresh and self._request_auth is not None:
            return self._request_auth
        state = AUTH.resolve_state(self._get_session_cookie())
        if state["role"] == "setup":
            # Do not let the first visitor through a reverse proxy claim the owner's files.
            try:
                host = urllib.parse.urlsplit("//" + self.headers.get("Host", "")).hostname
            except ValueError:
                host = None
            state["setup_local"] = (
                self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")
                and host in ("127.0.0.1", "localhost", "::1")
                and not any(self.headers.get(k) for k in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Real-IP"))
            )
        self._request_auth = state
        return state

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
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            return False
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
        for hdr in (("Host", "X-Forwarded-Host") if _trust_proxy else ("Host",)):
            val = self.headers.get(hdr) or ""
            for part in val.split(","):
                h = part.strip().lower()
                if h:
                    allowed.add(h)
        return origin_host in allowed

    def _same_account(self, state):
        expected = self.headers.get("X-Library-Account")
        current = (state.get("user") or {}).get("id") or state["role"]
        if expected and expected != current:
            self._send_json({"error": "Ha cambiado la sesión. Vuelve a abrir la biblioteca.", "session_changed": True}, 409)
            return False
        return True

    def _require_read(self) -> bool:
        st = self._auth_state()
        if not self._same_account(st):
            return False
        if not st["can_read"]:
            # Allow unauthenticated guests to read an explicitly requested public user library
            # when no site-wide viewer password is set.
            if not AUTH.has_viewer_password and st.get("public_libraries"):
                req_u = (
                    urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("u", [""])[0]
                    or self.headers.get("X-Library-User")
                    or ""
                ).strip().lower()
                if req_u and any(pub["username"] == req_u for pub in st["public_libraries"]):
                    return True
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
        if not self._same_account(st):
            return False
        parsed_path = urllib.parse.urlparse(self.path)
        if not parsed_path.path.startswith("/api/admin/"):
            target = urllib.parse.parse_qs(parsed_path.query).get("u", [""])[0] or self.headers.get("X-Library-User")
            if target and target.strip().lower() != (st.get("user") or {}).get("username"):
                self._send_json({"error": "Solo puedes modificar tu propia biblioteca"}, 403)
                return False
            if (self.headers.get("X-Library-Preview") or "").strip() in ("1", "true") and parsed_path.path != "/api/account":
                self._send_json({"error": "Sal de la vista previa para hacer cambios"}, 403)
                return False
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
        manage = self.path.startswith("/api/admin/") or self.path.startswith("/api/auth/setup-admin")
        if not (st.get("can_write") and st.get("can_manage_users" if manage else "can_sync")):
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

        preview_public = (
            (isinstance(qs, dict) and (qs.get("preview", [""])[0] or "").strip() in ("1", "true"))
            or (self.headers.get("X-Library-Preview") or "").strip() in ("1", "true")
        )

        if requested_u:
            target = USER_STORE.get_user_by_username(requested_u)
            if not target or not target.get("is_active"):
                return None, ("Biblioteca de usuario no encontrada", 404)
            is_self = bool(cur_user and cur_user["id"] == target["id"]) or (
                target["is_primary"] and cur_user is None and auth.get("role") in ("local", "admin")
            )
            if not (target.get("library_public") or is_self):
                return None, ("Esta biblioteca es privada", 403)
            viewing_as_visitor = (not is_self) or preview_public
            st = USER_STORE.resolve_storage(target)
            st["owner"] = {
                "id": target["id"],
                "username": target["username"],
                "display_name": target["display_name"],
                "is_primary": bool(target["is_primary"]),
                "library_public": bool(target["library_public"]),
                "public_prefs": normalize_public_prefs(target.get("public_prefs")),
            }
            st["can_write_target"] = bool(auth.get("can_write") and is_self and not preview_public)
            st["is_viewing_other"] = viewing_as_visitor
            st["is_preview"] = bool(is_self and preview_public)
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
                "public_prefs": normalize_public_prefs(primary.get("public_prefs")),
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
        use_gzip = len(raw) >= 1024 and self._accepts_gzip()
        body = gzip.compress(raw, compresslevel=5) if use_gzip else raw
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: str, no_cache: bool = False, extra_headers=None, immutable_version: str = ""):
        if not path or not os.path.isfile(path):
            self.send_error(404, "Not found")
            return
        st = os.stat(path)
        ver = f"{st.st_mtime_ns:x}-{st.st_size:x}"
        etag = f'"{ver}"'
        is_immutable = bool(immutable_version and immutable_version == ver)
        cache_hdr = "public, max-age=31536000, immutable" if is_immutable else ("no-cache, must-revalidate" if no_cache else "")
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self._send_security_headers()
            self.send_header("ETag", etag)
            if cache_hdr:
                self.send_header("Cache-Control", cache_hdr)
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
        compressible = ctype.startswith("text/") or ctype in (
            "application/javascript",
            "text/javascript",
            "application/json",
            "application/manifest+json",
            "image/svg+xml",
        )
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "application/manifest+json"):
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            data = f.read()
        use_gzip = compressible and len(data) >= 1024 and self._accepts_gzip()
        body = gzip.compress(data, compresslevel=5) if use_gzip else data
        self.send_response(200)
        self._send_security_headers()
        self.send_header("Content-Type", ctype)
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        if cache_hdr:
            self.send_header("Cache-Control", cache_hdr)
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    _VERSIONED_STATIC_RE = re.compile(
        r'(/static/(?:styles\.css|vendor/fonts/fonts\.css|features\.js|bookdive\.js|analytics\.js|users\.js|year\.js|wrapped\.js|app\.js))(?:\?v=[^"\'\s]*)?'
    )
    _VERSIONED_STATIC_FILES = (
        "styles.css", "vendor/fonts/fonts.css", "features.js", "bookdive.js",
        "analytics.js", "users.js", "year.js", "wrapped.js", "app.js",
    )

    def _send_index_html(self):
        index_path = os.path.join(STATIC_DIR, "index.html")
        if not os.path.isfile(index_path):
            self.send_error(404, "Not found")
            return
        idx_st = os.stat(index_path)
        stat_sig = [(idx_st.st_mtime_ns, idx_st.st_size)]
        for rel in self._VERSIONED_STATIC_FILES:
            full = os.path.join(STATIC_DIR, rel)
            try:
                ast = os.stat(full)
                stat_sig.append((ast.st_mtime_ns, ast.st_size))
            except OSError:
                stat_sig.append((0, 0))
        sig_tuple = tuple(stat_sig)

        with _cache_lock:
            cached_hit = _index_html_cache["sig"] == sig_tuple and _index_html_cache["data"]
            etag = _index_html_cache["etag"] if cached_hit else ""
            data = _index_html_cache["data"] if cached_hit else b""

        if not cached_hit:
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
                html_txt = self._VERSIONED_STATIC_RE.sub(_inject_ver, f.read())
            data = html_txt.encode("utf-8")
            etag = '"' + "_".join(version_parts) + '"'
            with _cache_lock:
                _index_html_cache["sig"] = sig_tuple
                _index_html_cache["etag"] = etag
                _index_html_cache["data"] = data

        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self._send_security_headers()
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache, must-revalidate")
            self.end_headers()
            return

        use_gzip = len(data) >= 1024 and self._accepts_gzip()
        body = gzip.compress(data, compresslevel=5) if use_gzip else data
        self.send_response(200)
        self._send_security_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self, max_size=MAX_JSON_BODY_BYTES):
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            raise ValueError("Content-Length inválido")
        if length <= 0:
            return b""
        if length > max_size:
            raise OverflowError("Cuerpo demasiado grande")
        return self.rfile.read(length)

    def _read_json_body(self, max_size=MAX_JSON_BODY_BYTES) -> dict:
        raw = self._read_body(max_size)
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Se esperaba un objeto JSON")
        return data

    def _read_json_or_400(self, max_size=MAX_JSON_BODY_BYTES):
        try:
            return self._read_json_body(max_size)
        except OverflowError:
            self._send_json({"error": "Petición demasiado grande"}, 413)
            return None
        except Exception:
            self._send_json({"error": "JSON inválido"}, 400)
            return None

    def _read_credentials(self):
        body = self._read_json_body(16 * 1024)
        fields = ("username", "password", "display_name", "code", "role", "current_password", "new_password")
        if any(not isinstance(body.get(key, ""), str) for key in fields):
            raise ValueError("Se esperaban campos de texto")
        if any(not isinstance(body.get(key, False), bool) for key in ("is_active", "library_public")):
            raise ValueError("Se esperaban campos booleanos")
        if "public_prefs" in body:
            pp = body["public_prefs"]
            if not isinstance(pp, dict) or any(not isinstance(v, bool) for v in pp.values()):
                raise ValueError("Preferencias de perfil inválidas")
        return body

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        # Auth status & invitation lookup (always accessible)
        if path == "/api/auth/status":
            return self._send_json(self._with_integrations(self._auth_state()))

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
            full, st_code = _safe_join_under_status(STATIC_DIR, rel)
            if full:
                ver_q = (qs.get("v", [""])[0] or "").strip()
                return self._send_file(full, no_cache=True, immutable_version=ver_q)
            return self.send_error(st_code)

        # Protected assets & API routes
        if path.startswith("/assets/"):
            if not self._require_read():
                return
            rel = urllib.parse.unquote(path[len("/assets/"):])
            ctx, err = self._resolve_library_context(qs)
            if err or ctx.get("library_private"):
                return self.send_error(403)
            full, st_code = _safe_join_under_status(os.path.join(_library_root(ctx), "assets"), rel)
            if full:
                return self._send_file(full, extra_headers=[("Cache-Control", "private, no-store")])
            return self.send_error(st_code)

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
                    "public_prefs": normalize_public_prefs(u.get("public_prefs")),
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
                v_prefs = _visitor_profile_prefs(ctx)
                # El índice necesita solo el último avance numérico, nunca el texto del diario.
                show_diary = v_prefs is None or v_prefs.get("show_diary", False)
                rows = conn.execute("""
                    SELECT b.*, CASE WHEN ? AND b.shelf = 'currently-reading' THEN (
                        SELECT COALESCE(p.percent, 100.0 * p.page / NULLIF(b.pages, 0))
                        FROM progress_updates p
                        WHERE p.book_id = b.id AND (p.percent IS NOT NULL OR p.page IS NOT NULL)
                        ORDER BY p.created_at DESC, p.rowid DESC LIMIT 1
                    ) END AS diary_percent
                    FROM books b
                """, (show_diary,))
                books = [enrich_from_catalog(_row_to_book(r)) for r in rows]
                for b in books:
                    b["cover_missing"] = _is_bad_cover(b.get("cover_path"), ctx)
                if not ctx["can_write_target"]:
                    books = [_sanitize_book_for_visitor(b, v_prefs) for b in books]
                _attach_reading_now(
                    conn, books,
                    show_diary=show_diary,
                    show_highlights=v_prefs is None or v_prefs.get("show_highlights", True),
                )
                analytics = _sanitize_analytics_for_visitor(_get_analytics_cached(conn, ctx), v_prefs)
                meta = _get_meta_cached(conn, ctx) if ctx["can_write_target"] else {}
                reading_goals = {} if (v_prefs is not None and not v_prefs.get("show_stats", True)) else _load_reading_goals(ctx)
                return self._send_json({
                    "books": books,
                    "analytics": analytics,
                    "meta": meta,
                    "taxonomy": taxonomy,
                    "reading_goals": reading_goals,
                    "library_owner": ctx.get("owner"),
                    "can_write_library": bool(ctx["can_write_target"]),
                    "is_viewing_other": bool(ctx["is_viewing_other"]),
                    "is_preview": bool(ctx.get("is_preview")),
                    "profile_prefs": v_prefs if v_prefs is not None else normalize_public_prefs((ctx.get("owner") or {}).get("public_prefs")),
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
            req_refresh = (qs.get("refresh", ["0"])[0] or "0").strip().lower() in ("1", "true", "yes")
            force_refresh = req_refresh and bool(ctx.get("can_write_target")) and not AUTH.strict_read_only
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
                v_prefs = _visitor_profile_prefs(ctx)
                book = enrich_from_catalog(_row_to_book(row))
                book["cover_missing"] = _is_bad_cover(book.get("cover_path"), ctx)
                if not ctx["can_write_target"]:
                    book = _sanitize_book_for_visitor(book, v_prefs)
                if v_prefs is not None and not v_prefs.get("show_highlights", True):
                    hls = []
                else:
                    hls = [
                        _sanitize_hl_for_visitor(_row_to_hl(r), v_prefs) for r in conn.execute("""
                            SELECT * FROM highlights WHERE book_id = ?
                            ORDER BY COALESCE(book_progress, 2.0), COALESCE(page_number, 99999), created_at
                        """, (book_id,)).fetchall()
                    ]
                if v_prefs is not None and not v_prefs.get("show_diary", False):
                    progs = []
                else:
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
                corpus = _get_bookdive_corpus_cached(conn, ctx)
                scope = qs.get("scope", ["to-read"])[0]
                query = qs.get("q", [""])[0].strip()[:180]
                if scope in {"general", "catalog"}:
                    return self._send_json(recommend_external(
                        corpus, mode=mode, max_pages=max_pages, genre=genre,
                        language=language, min_rating=min_rating, fiction=fiction, sort_by=sort_by,
                        exclude_ids=exclude_ids, limit=limit, query=query,
                    ))
                books = [enrich_from_catalog(_row_to_book(r)) for r in conn.execute("SELECT * FROM books").fetchall()]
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
                    series_list=analytics.get("series"), corpus=corpus, query=query,
                )
                return self._send_json(result)
            finally:
                conn.close()

        if path == "/api/bookdive/meta":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"dimensions": BOOKDIVE_DIMENSIONS, "stats": {}, "correlations": {}})
            scope = (qs.get("scope", ["to-read"])[0] or "to-read").strip()
            shelf = (qs.get("shelf", ["all"])[0] or "all").strip()
            catalog_mode = (qs.get("catalog_mode", ["exclude_read"])[0] or "exclude_read").strip()
            fiction = (qs.get("fiction", [""])[0] or "").strip()
            length = (qs.get("length", [""])[0] or "").strip()
            era = (qs.get("era", [""])[0] or "").strip()
            conn = _conn(ctx)
            try:
                corpus = _get_bookdive_corpus_cached(conn, ctx)
                pool = filter_bookdive_corpus(
                    corpus,
                    scope=scope,
                    shelf=shelf,
                    catalog_mode=catalog_mode,
                    fiction=fiction,
                    length=length,
                    era=era,
                )
                corr_sig = (scope, shelf, catalog_mode, fiction, length, era)
                corr_cache = corpus.get("_corr_cache")
                corr = corr_cache.get(corr_sig) if isinstance(corr_cache, dict) else None
                if corr is None:
                    corr = compute_correlation_matrix(pool if len(pool) >= 3 else corpus["items"])
                    if isinstance(corr_cache, dict):
                        if len(corr_cache) > 32:
                            corr_cache.clear()
                        corr_cache[corr_sig] = corr
                return self._send_json({
                    "dimensions": BOOKDIVE_DIMENSIONS,
                    "stats": corpus["stats"],
                    "scope_total": len(pool),
                    "correlations": corr,
                })
            finally:
                conn.close()

        if path == "/api/bookdive/search":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"items": []})
            q = (qs.get("q", [""])[0] or "").strip()
            include_catalog = (qs.get("include_catalog", ["1"])[0] or "1").strip().lower() not in ("0", "false", "no")
            try:
                limit = max(1, min(40, int(qs.get("limit", ["15"])[0] or 15)))
            except ValueError:
                limit = 15
            conn = _conn(ctx)
            try:
                corpus = _get_bookdive_corpus_cached(conn, ctx)
                items = search_books_autocomplete(corpus, q, limit=limit, include_catalog=include_catalog)
                return self._send_json({"items": items})
            finally:
                conn.close()

        if path == "/api/bookdive/sliders":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"items": [], "histograms": {}, "total_in_scope": 0, "active_dimensions": []})
            scope = (qs.get("scope", ["to-read"])[0] or "to-read").strip()
            shelf = (qs.get("shelf", ["all"])[0] or "all").strip()
            catalog_mode = (qs.get("catalog_mode", ["exclude_read"])[0] or "exclude_read").strip()
            fiction = (qs.get("fiction", [""])[0] or "").strip()
            length = (qs.get("length", [""])[0] or "").strip()
            era = (qs.get("era", [""])[0] or "").strip()
            try:
                limit = max(1, min(60, int(qs.get("limit", ["20"])[0] or 20)))
            except ValueError:
                limit = 20
            targets = {}
            raw_targets = (qs.get("targets", [""])[0] or "").strip()
            if raw_targets:
                try:
                    parsed_t = json.loads(raw_targets)
                    if isinstance(parsed_t, dict):
                        targets = parsed_t
                except Exception:
                    pass
            # Also accept individual d_<id>=val query params
            for dim in BOOKDIVE_DIMENSIONS:
                dk = f"d_{dim['id']}"
                if dk in qs and qs[dk] and qs[dk][0] != "":
                    try:
                        targets[dim["id"]] = float(qs[dk][0])
                    except ValueError:
                        pass
            conn = _conn(ctx)
            try:
                corpus = _get_bookdive_corpus_cached(conn, ctx)
                res = search_by_sliders(
                    corpus,
                    targets,
                    scope=scope,
                    shelf=shelf,
                    catalog_mode=catalog_mode,
                    fiction=fiction,
                    length=length,
                    era=era,
                    limit=limit,
                )
                res["stats"] = corpus["stats"]
                return self._send_json(res)
            finally:
                conn.close()

        if path == "/api/bookdive/seeds":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"items": [], "seeds": [], "total_in_scope": 0})
            scope = (qs.get("scope", ["to-read"])[0] or "to-read").strip()
            shelf = (qs.get("shelf", ["all"])[0] or "all").strip()
            catalog_mode = (qs.get("catalog_mode", ["exclude_read"])[0] or "exclude_read").strip()
            fiction = (qs.get("fiction", [""])[0] or "").strip()
            length = (qs.get("length", [""])[0] or "").strip()
            era = (qs.get("era", [""])[0] or "").strip()
            exclude_read = (qs.get("exclude_read", ["1"])[0] or "1").strip().lower() not in ("0", "false", "no")
            raw_seeds = (qs.get("seed_ids", [""])[0] or "").strip()
            seed_ids = [s.strip() for s in raw_seeds.split(",") if s.strip()][:10]
            try:
                limit = max(1, min(60, int(qs.get("limit", ["20"])[0] or 20)))
            except ValueError:
                limit = 20
            conn = _conn(ctx)
            try:
                corpus = _get_bookdive_corpus_cached(conn, ctx)
                res = search_by_seeds(
                    corpus,
                    seed_ids,
                    scope=scope,
                    shelf=shelf,
                    catalog_mode=catalog_mode,
                    exclude_read=exclude_read,
                    fiction=fiction,
                    length=length,
                    era=era,
                    limit=limit,
                )
                res["stats"] = corpus["stats"]
                return self._send_json(res)
            finally:
                conn.close()

        if path == "/api/bookdive/neighbors":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"error": "Esta biblioteca es privada"}, 403)
            focal_id = (qs.get("book_id", [""])[0] or "").strip()
            scope = (qs.get("scope", ["library"])[0] or "library").strip()
            shelf = (qs.get("shelf", ["all"])[0] or "all").strip()
            catalog_mode = (qs.get("catalog_mode", ["all"])[0] or "all").strip()
            fiction = (qs.get("fiction", [""])[0] or "").strip()
            length = (qs.get("length", [""])[0] or "").strip()
            era = (qs.get("era", [""])[0] or "").strip()
            exclude_read = (qs.get("exclude_read", ["0"])[0] or "0").strip().lower() in ("1", "true", "yes")
            try:
                limit = max(4, min(24, int(qs.get("limit", ["18"])[0] or 18)))
            except ValueError:
                limit = 18
            conn = _conn(ctx)
            try:
                corpus = _get_bookdive_corpus_cached(conn, ctx)
                if not focal_id:
                    # Pick default focal: highest-rated favorite or first available book
                    cands = search_books_autocomplete(corpus, "", limit=1)
                    if not cands:
                        return self._send_json({"focal": None, "nodes": [], "edges": [], "scope_total": 0})
                    focal_id = cands[0]["id"]
                graph = compute_neighborhood_graph(
                    corpus,
                    focal_id,
                    scope=scope,
                    shelf=shelf,
                    catalog_mode=catalog_mode,
                    exclude_read=exclude_read,
                    fiction=fiction,
                    length=length,
                    era=era,
                    neighbors_limit=limit,
                )
                if graph is None:
                    return self._send_json({"error": "Libro no encontrado en el índice"}, 404)
                graph["stats"] = corpus["stats"]
                return self._send_json(graph)
            finally:
                conn.close()

        if path == "/api/progress":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"total": 0, "items": []})
            v_prefs = _visitor_profile_prefs(ctx)
            if v_prefs is not None and not v_prefs.get("show_diary", False):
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
                snap = _snapshot_pipeline_state()
            return self._send_json(snap)

        if path == "/api/covers/status":
            if not auth["can_write"]:
                return self._send_json({"error": "Acceso denegado"}, 403)
            ctx, _ = self._resolve_library_context(for_write=True)
            with _covers_lock:
                snap = _snapshot_covers_state(ctx["db_path"])
            return self._send_json(snap)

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
            v_prefs = _visitor_profile_prefs(ctx)
            if v_prefs is not None and not v_prefs.get("show_highlights", True):
                return self._send_json({"items": []})
            hl_id = urllib.parse.unquote(m_rel.group(1))
            conn = _conn(ctx)
            try:
                items = [_sanitize_hl_for_visitor(_row_to_hl(r), v_prefs) for r in find_related_highlights(conn, hl_id, limit=5)]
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
            v_prefs = _visitor_profile_prefs(ctx)
            if v_prefs is not None and not v_prefs.get("show_highlights", True):
                return self._send_json({"error": "Las citas de este perfil no son públicas"}, 403)
            hl_id = urllib.parse.unquote(m_ctx.group(1))
            try:
                radius = max(1, min(12, int((qs.get("radius", ["2"])[0] or "2"))))
            except Exception:
                radius = 2
            can_write = bool(ctx.get("can_write_target"))
            allow_local = bool(ctx.get("is_primary") and can_write and not os.environ.get("BIBLIOTECA_DATA_DIR"))
            allow_zlib = bool(ctx.get("is_admin") and allow_local)
            conn = _conn(ctx)
            try:
                ctx_payload, err = _build_highlight_context_payload(
                    conn, hl_id, radius, can_write,
                    allow_local_ebooks=allow_local,
                    allow_zlibrary=allow_zlib,
                )
                if err:
                    return self._send_json({"error": err[0]}, err[1])
                if v_prefs is not None and not v_prefs.get("show_notes", False) and isinstance(ctx_payload, dict):
                    for key in ("highlight", "prev_highlight", "next_highlight"):
                        if isinstance(ctx_payload.get(key), dict):
                            ctx_payload[key] = _sanitize_hl_for_visitor(ctx_payload[key], v_prefs)
                return self._send_json(ctx_payload)
            finally:
                conn.close()

        if path == "/api/highlights":
            ctx, ctx_err = self._resolve_library_context(qs)
            if ctx_err:
                return self._send_json({"error": ctx_err[0]}, ctx_err[1])
            if ctx.get("library_private"):
                return self._send_json({"total": 0, "items": []})
            v_prefs = _visitor_profile_prefs(ctx)
            export_fmt = (qs.get("format", [""])[0] or "").strip().lower()
            if v_prefs is not None and not v_prefs.get("show_highlights", True):
                if export_fmt == "anki":
                    return self._send_json({"error": "Las citas de este perfil no son públicas"}, 403)
                return self._send_json({"total": 0, "items": []})
            hide_hl_notes = bool(v_prefs is not None and not v_prefs.get("show_notes", False))
            q = (qs.get("q", [""])[0] or "").strip()
            color = (qs.get("color", [""])[0] or "").strip()
            source = (qs.get("source", [""])[0] or "").strip()
            has_note = (qs.get("has_note", [""])[0] or "").strip()
            if hide_hl_notes and has_note == "1":
                return self._send_json({"total": 0, "items": []})
            favorite = (qs.get("favorite", [""])[0] or "").strip()
            tag = (qs.get("tag", [""])[0] or "").strip().lower()
            genre = (qs.get("genre", [""])[0] or "").strip()
            book_id = (qs.get("book_id", [""])[0] or "").strip()
            year = (qs.get("year", [""])[0] or "").strip()
            random_one = (qs.get("random", [""])[0] or "").strip() == "1"
            review_mode = (qs.get("review_mode", [""])[0] or "").strip() == "1"
            try:
                limit = min(500, max(1, int(qs.get("limit", ["80"])[0] or 80)))
            except ValueError:
                limit = 80
            try:
                offset = max(0, int(qs.get("offset", ["0"])[0] or 0))
            except ValueError:
                offset = 0

            conn = _conn(ctx)
            try:
                where = []
                params = []
                join_fts = ""

                if q:
                    tokens = re.findall(r"[A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ]+", q)
                    if tokens:
                        if hide_hl_notes:
                            fts_q = " AND ".join(f'{{book_title author quote chapter}} : "{t}"*' for t in tokens)
                        else:
                            fts_q = " AND ".join(f'"{t}"*' for t in tokens)
                        join_fts = "JOIN highlights_fts fts ON fts.highlight_id = h.id"
                        where.append("highlights_fts MATCH ?")
                        params.append(fts_q)

                if color == "red":
                    where.append("h.color IN ('red', 'pink')")
                elif color == "none":
                    where.append("COALESCE(h.color, '') NOT IN ('red', 'pink', 'blue', 'green', 'yellow')")
                elif color:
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
                rows = [_sanitize_hl_for_visitor(_row_to_hl(r), v_prefs) for r in conn.execute(rows_sql, params + [eff_limit, eff_offset]).fetchall()]

                if export_fmt == "anki":
                    # Anki-ready TSV (Front \t Back \t Tags)
                    lines = []
                    for r in rows:
                        front = html_lib.escape((r["quote"] or "").replace("\t", " ")).replace("\n", "<br>")
                        back_parts = []
                        if (r.get("note") or "").strip():
                            back_parts.append(f"<b>Apunte:</b> {html_lib.escape(r['note'].strip())}")
                        meta_line = f"{r['book_title']} — {r['book_author']}"
                        if r.get("page_number"):
                            meta_line += f" (Pág. {r['page_number']})"
                        back_parts.append(f"<i>{html_lib.escape(meta_line)}</i>")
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
                body = self._read_credentials()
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
                body = self._read_credentials()
            except OverflowError:
                return self._send_json({"error": "Petición demasiado grande"}, 413)
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)

            code = (body.get("code") or "").strip()
            username = (body.get("username") or "").strip()
            display_name = (body.get("display_name") or "").strip()
            password = body.get("password") or ""
            if not code and AUTH.open_registration and USER_STORE.has_admin():
                user, err = USER_STORE.create_user(username, password, display_name=display_name)
            else:
                user, err = USER_STORE.redeem_invitation(code, username, password, display_name=display_name)
            if err:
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
            state = self._auth_state()
            if state["role"] == "setup":
                if not state.get("setup_local") or not self._check_same_origin() or self.headers.get_content_type() != "application/json":
                    return self._send_json({"error": "Crea la cuenta principal desde el servidor local."}, 403)
            elif not self._require_admin(write_op=True):
                return
            try:
                body = self._read_credentials()
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)
            username = (body.get("username") or "").strip()
            display_name = (body.get("display_name") or "").strip()
            password = body.get("password") or ""
            library_public = body.get("library_public") is True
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
            if not self._same_account(self._auth_state()):
                return
            AUTH.revoke_session(self._get_session_cookie())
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
                body = self._read_json_body(32 * 1024 * 1024)
                ctx, _ = self._resolve_library_context(for_write=True)
                res = _import_goodreads_csv_into_ctx(
                    ctx, body.get("csv_text"),
                    include_reviews=body.get("include_reviews", True) is True,
                    include_private_notes=body.get("include_private_notes") is True,
                    preview=body.get("preview") is True,
                )
                return self._send_json({"ok": True, **res})
            except OverflowError:
                return self._send_json({"error": "El CSV es demasiado grande (máximo 32 MB)."}, 413)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)
            except (OSError, sqlite3.Error):
                return self._send_json({"error": "No se pudo guardar la biblioteca. Vuelve a intentarlo."}, 500)

        if path == "/api/account/import-annotations":
            params = urllib.parse.parse_qs(parsed.query)
            ctx, _ = self._resolve_library_context(for_write=True)
            preview = params.get("preview") == ["1"]
            conn = _conn(ctx)
            try:
                raw = self._read_body(MAX_UPLOAD)
                with conn:
                    result = import_annotations(
                        conn, ctx, raw, params.get("source", [""])[0],
                        book_id=params.get("book_id", [""])[0], preview=preview,
                    )
                if not preview:
                    _invalidate_caches(ctx["db_path"])
                return self._send_json({"ok": True, **result})
            except OverflowError:
                return self._send_json({"error": "El archivo supera el límite de 48 MB."}, 413)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)
            except (OSError, sqlite3.Error):
                return self._send_json({"error": "No se pudieron guardar las anotaciones."}, 500)
            finally:
                conn.close()

        if path == "/api/account/sync-devices":
            body = self._read_json_or_400()
            if body is None:
                return
            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                result = sync_devices(conn, ctx)
                for book_id in result.pop("touched_ids", []):
                    _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                return self._send_json({"ok": True, **result})
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)
            except (OSError, sqlite3.Error):
                return self._send_json({"error": "No se pudo sincronizar el lector."}, 500)
            finally:
                conn.close()

        # Admin: create user directly
        if path == "/api/admin/users":
            if not self._require_admin(write_op=True):
                return
            try:
                body = self._read_credentials()
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)
            user, err = USER_STORE.create_user(
                body.get("username") or "",
                body.get("password") or "",
                display_name=body.get("display_name") or "",
                role=(body.get("role") or "user").strip(),
                is_primary=False,
                library_public=False,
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
            if not self._with_integrations(self._auth_state())["pipeline"]:
                return self._send_json({"error": "No hay una exportación local de Goodreads configurada."}, 422)
            body = self._read_json_or_400()
            if body is None:
                return
            skip_drive = bool(body.get("skip_drive", False))
            skip_enrich = bool(body.get("skip_enrich", False))
            with _pipeline_lock:
                if _pipeline_state["running"]:
                    busy_snap = _snapshot_pipeline_state()
                else:
                    busy_snap = None
                    _pipeline_state["running"] = True
                    _pipeline_state["started_at"] = datetime.now().isoformat(timespec="seconds")
                    _pipeline_state["finished_at"] = None
                    _pipeline_state["exit_code"] = None
                    _pipeline_state["logs"] = ["Iniciando actualización de biblioteca..."]
                    started_snap = _snapshot_pipeline_state()
            if busy_snap is not None:
                return self._send_json({"started": False, "message": "El pipeline ya está en ejecución", **busy_snap}, 409)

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
            return self._send_json({"started": True, **started_snap}, 202)

        # POST /api/goals -> Save or clear an annual reading goal
        if path == "/api/goals":
            body = self._read_json_or_400()
            if body is None:
                return
            year = str(body.get("year") or datetime.now().year).strip()
            if not re.match(r"^\d{4}$", year):
                return self._send_json({"error": "Año inválido"}, 400)
            raw_target = body.get("target")
            target_val = None
            if raw_target not in (None, "", 0, "0"):
                try:
                    target_val = int(raw_target)
                    if target_val < 1 or target_val > 1000:
                        return self._send_json({"error": "El objetivo debe estar entre 1 y 1000"}, 400)
                except (TypeError, ValueError):
                    return self._send_json({"error": "Objetivo inválido"}, 400)
            ctx, _ = self._resolve_library_context(for_write=True)
            edits_path = ctx["manual_edits_path"]
            def _mut_goal(edits):
                goals = edits.setdefault("reading_goals", {})
                if target_val is None:
                    goals.pop(year, None)
                else:
                    goals[year] = target_val
            saved = update_json(edits_path, lambda: {"book_overrides": {}, "manual_highlights": []}, _mut_goal)
            return self._send_json({"reading_goals": saved.get("reading_goals", {})})

        # POST /api/books -> Create a new book manually (e.g. physical book not yet in Goodreads)
        if path == "/api/books":
            body = self._read_json_or_400()
            if body is None:
                return
            raw_title = body.get("title")
            raw_author = body.get("author")
            if not isinstance(raw_title, str) or not isinstance(raw_author, str):
                return self._send_json({"error": "Título y autor deben ser texto"}, 400)
            title = raw_title.strip()
            author = raw_author.strip()
            if not title or not author:
                return self._send_json({"error": "Título y autor son obligatorios"}, 400)

            shelf = (body.get("shelf") if isinstance(body.get("shelf"), str) else "to-read").strip()
            if shelf not in ("read", "currently-reading", "to-read", "paused", "forgotten"):
                shelf = "to-read"
            platform = (body.get("platform") if isinstance(body.get("platform"), str) else "Físico").strip() or "Físico"
            primary_genre = (body.get("primary_genre") if isinstance(body.get("primary_genre"), str) else "").strip() or None
            nf_set = get_nonfiction_genres()
            is_fiction = (0 if primary_genre in nf_set else 1) if primary_genre else None
            language = (body.get("language") if isinstance(body.get("language"), str) else "es").strip().lower() or "es"
            pages = None
            if body.get("pages") not in (None, ""):
                try:
                    pg = int(body["pages"])
                    if 0 < pg <= 1000000:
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
            date_started = valid_date(body.get("date_started")) or None
            date_read = valid_date(body.get("date_read")) or None
            if (body.get("date_read") and not date_read) or (body.get("date_started") and not date_started):
                return self._send_json({"error": "La fecha de lectura no es válida."}, 400)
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
                insert_book(conn, new_book)
                conn.commit()
                update_json(
                    ctx["manual_edits_path"],
                    lambda: {"book_overrides": {}, "manual_highlights": []},
                    lambda e: e.setdefault("manual_books", []).append(new_book),
                )
                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                created = _row_to_book(conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())
                created["cover_missing"] = True
                return self._send_json(created, 201)
            finally:
                conn.close()

        # POST /api/bookdive/add-to-tbr -> Add an external catalog book from BookDive directly to user's TBR
        if path == "/api/bookdive/add-to-tbr":
            body = self._read_json_or_400()
            if body is None:
                return
            catalog_id = body.get("catalog_id")
            catalog_id = catalog_id.strip() if isinstance(catalog_id, str) else ""
            if not catalog_id:
                return self._send_json({"error": "catalog_id es obligatorio"}, 400)
            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                # Build/fetch corpus BEFORE acquiring BEGIN IMMEDIATE write lock
                corpus = _get_bookdive_corpus_cached(conn, ctx)
                entry = corpus["by_id"].get(catalog_id)
                if not entry:
                    return self._send_json({"error": "Libro no encontrado en el catálogo"}, 404)
                if entry.get("in_library"):
                    return self._send_json({
                        "already_in_library": True,
                        "book_id": entry["library_book_id"],
                        "shelf": entry["shelf"],
                    }, 200)

                conn.execute("BEGIN IMMEDIATE")
                # Re-check under write lock in case of concurrent add-to-tbr for same book
                existing = conn.execute(
                    "SELECT id, shelf FROM books WHERE (goodreads_id IS NOT NULL AND goodreads_id = ?) OR (LOWER(title) = LOWER(?) AND LOWER(author) = LOWER(?)) LIMIT 1",
                    (entry.get("goodreads_id") or "", entry["title"], entry["author"]),
                ).fetchone()
                if existing:
                    conn.rollback()
                    return self._send_json({
                        "already_in_library": True,
                        "book_id": existing["id"],
                        "shelf": existing["shelf"],
                    }, 200)

                title = entry["title"]
                author = entry["author"]
                primary_genre = entry.get("primary_genre")
                is_fiction = entry.get("is_fiction")
                from_seed = catalog_id.startswith("cat:seed:")
                book_id = stable_id("manual", title.lower(), author.lower(), str(time.time()))
                date_added = datetime.now().strftime("%Y-%m-%d")
                new_book = {
                    "id": book_id,
                    "goodreads_id": entry.get("goodreads_id"),
                    "title": title,
                    "original_title": entry.get("original_title"),
                    "author": author,
                    "additional_authors": None,
                    "author_country": None,
                    "author_country_code": None,
                    "author_gender": None,
                    "language": entry.get("language") or None,
                    "language_source": "catalog",
                    "isbn": None,
                    "isbn13": entry.get("isbn13"),
                    "publisher": None,
                    "binding": None,
                    "platform": None,
                    "shelf": "to-read",
                    "custom_shelves": [],
                    "my_rating": 0,
                    "decimal_rating": None,
                    "average_rating": entry.get("ext_rating") if from_seed else None,
                    "rating_delta": None,
                    "pages": entry.get("pages"),
                    "year_published": entry.get("year_published") or entry.get("original_pub_year"),
                    "original_pub_year": entry.get("original_pub_year"),
                    "date_read": None,
                    "date_added": date_added,
                    "date_started": None,
                    "read_count": 0,
                    "my_review": "",
                    "private_notes": "",
                    "synopsis": entry.get("synopsis") or "",
                    "primary_genre": primary_genre,
                    "genres": entry.get("genres") or ([primary_genre] if primary_genre else []),
                    "is_fiction": is_fiction,
                    "cover_path": None,
                    "kobo_percent_read": None,
                    "reading_seconds": 0,
                    "pages_per_hour": None,
                    "highlight_count": 0,
                    "note_count": 0,
                    "highlight_density": 0.0,
                    "sources": ["manual", "bookdive_catalog"],
                    "hc_book_id": entry.get("hc_book_id"),
                    "hc_slug": entry.get("hc_slug"),
                    "hc_rating": entry.get("ext_rating") if entry.get("hc_book_id") else None,
                    "hc_ratings_count": entry.get("ext_votes") if entry.get("hc_book_id") else 0,
                    "hc_user_book_id": None,
                    "hc_user_rating": None,
                    "hc_user_status": None,
                    "hc_moods": entry.get("hc_moods") or [],
                    "ol_rating": None,
                    "ol_ratings_count": 0,
                    "gb_rating": None,
                    "gb_ratings_count": 0,
                    "consensus_rating": entry.get("ext_rating"),
                    "progress_count": 0,
                    "series_name": entry.get("series_name"),
                    "series_position": entry.get("series_position"),
                    "series_total": None,
                    "series_catalog": {},
                }
                insert_book(conn, new_book)
                conn.commit()
                update_json(
                    ctx["manual_edits_path"],
                    lambda: {"book_overrides": {}, "manual_highlights": []},
                    lambda e: e.setdefault("manual_books", []).append(new_book),
                )
                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                created = _row_to_book(conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())
                created["cover_missing"] = True
                return self._send_json({"added": True, "book": created}, 201)
            finally:
                conn.close()

        # POST /api/hardcover/sync-batch -> Sync multiple books to user's Hardcover account (admin only)
        if path == "/api/hardcover/sync-batch":
            if not self._require_admin(write_op=True):
                return
            body = self._read_json_or_400()
            if body is None:
                return
            raw_ids = body.get("book_ids") or []
            book_ids = [bid for bid in raw_ids if isinstance(bid, str)] if isinstance(raw_ids, list) else []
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
            body = self._read_json_or_400()
            if body is None:
                return
            req_ids = [x for x in body.get("book_ids", []) if isinstance(x, str)] if isinstance(body.get("book_ids"), list) else None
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
                targets = [b for b in all_books if _is_bad_cover(b.get("cover_path"), ctx)]

            busy_snap = None
            done_snap = None
            with _covers_lock:
                cstate = _get_covers_state(scope_key)
                if cstate["running"]:
                    busy_snap = _snapshot_covers_state(scope_key)
                elif not targets:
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
                    done_snap = _snapshot_covers_state(scope_key)
                else:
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
                    start_snap = _snapshot_covers_state(scope_key)
            if busy_snap is not None:
                return self._send_json({"started": False, "message": "Ya hay una actualización de portadas en curso", **busy_snap}, 409)
            if done_snap is not None:
                return self._send_json({"started": False, "message": "Todos los libros ya tienen portada válida", **done_snap}, 200)

            def _run_covers_bg():
                token = get_hardcover_token() if ctx.get("is_admin") and ctx.get("is_primary") else ""

                def _worker(book):
                    res = fetch_cover_for_book(book, app_root=_library_root(ctx), token=token)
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
                                if not os.path.isfile(scope_key):
                                    # User DB was deleted while cover fetch was in flight
                                    continue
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
            return self._send_json({"started": True, **start_snap}, 202)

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
                hc_tok = get_hardcover_token() if ctx.get("is_admin") and ctx.get("is_primary") else ""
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
            body = self._read_json_or_400()
            if body is None:
                return
            skip_urls = {x for x in (body.get("skip_urls") or []) if isinstance(x, str)} if isinstance(body.get("skip_urls"), list) else set()
            exclude_hashes = {x for x in (body.get("exclude_hashes") or []) if isinstance(x, str)} if isinstance(body.get("exclude_hashes"), list) else set()
            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)
                cur_cov = book.get("cover_path")
                if cur_cov:
                    cur_abs = os.path.join(_library_root(ctx), cur_cov.replace("\\", "/"))
                    cur_md5 = file_md5(cur_abs)
                    if cur_md5:
                        exclude_hashes.add(cur_md5)

                res = fetch_cover_for_book(
                    book,
                    app_root=_library_root(ctx),
                    token=None if ctx.get("is_admin") and ctx.get("is_primary") else "",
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
            body = self._read_json_or_400()
            if body is None:
                return
            raw_note = body.get("note_text")
            note_text = raw_note.strip() if isinstance(raw_note, str) else ""
            page_val = _parse_pos_int(body.get("page"), min_val=0, max_val=1000000)
            pct_val = _parse_pos_int(body.get("percent"), min_val=0, max_val=100)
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

                raw_created = body.get("created_at")
                created_at = (raw_created.strip() if isinstance(raw_created, str) else "") or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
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

                update_json(
                    ctx["manual_edits_path"],
                    lambda: {"book_overrides": {}, "manual_highlights": []},
                    lambda e: e.setdefault("manual_progress", []).append(entry),
                )

                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                return self._send_json(entry, 201)
            finally:
                conn.close()

        # POST /api/books/<id>/highlights (supports single OR bulk `items` list + tags + favorite)
        m = re.match(r"^/api/books/(.+)/highlights$", path)
        if m:
            book_id = urllib.parse.unquote(m.group(1))
            body = self._read_json_or_400()
            if body is None:
                return
            raw_items = [x for x in body.get("items", []) if isinstance(x, dict)] if isinstance(body.get("items"), list) else [body]
            created_list = []

            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                brow = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not brow:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(brow)
                new_fav_ids = []
                new_tags_map = {}

                for idx, item in enumerate(raw_items):
                    quote = (item.get("quote") if isinstance(item.get("quote"), str) else "").strip()
                    note = (item.get("note") if isinstance(item.get("note"), str) else "").strip()
                    if not quote and not note:
                        continue
                    if not quote:
                        quote = "[Apunte personal de lectura]"

                    raw_col = item.get("color")
                    color = (raw_col if isinstance(raw_col, str) else "yellow").lower()
                    if color not in COLOR_MAP_HEX:
                        color = "yellow"
                    color_hex = COLOR_MAP_HEX[color]
                    chapter = (item.get("chapter") if isinstance(item.get("chapter"), str) else "").strip()
                    page_num = _parse_pos_int(item.get("page_number"), min_val=1, max_val=1000000)
                    raw_created = item.get("created_at")
                    created_at = (raw_created.strip() if isinstance(raw_created, str) else "") or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
                    is_fav = 1 if item.get("is_favorite") else 0
                    raw_tags = item.get("tags") or []
                    if isinstance(raw_tags, str):
                        raw_tags = [t.strip().lstrip("#").lower() for t in re.split(r"[,;\s]+", raw_tags) if t.strip()]
                    elif isinstance(raw_tags, list):
                        raw_tags = [str(t).strip().lstrip("#").lower() for t in raw_tags if isinstance(t, (str, int, float))]
                    else:
                        raw_tags = []
                    tags = sorted({t for t in raw_tags if t})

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
                    if is_fav:
                        new_fav_ids.append(hl_id)
                    if tags:
                        new_tags_map[hl_id] = tags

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

                update_json(
                    ctx["manual_edits_path"],
                    lambda: {"book_overrides": {}, "manual_highlights": []},
                    lambda e: e.setdefault("manual_highlights", []).extend(created_list),
                )
                if new_fav_ids or new_tags_map:
                    def _mut_hl_meta(hm):
                        for fid in new_fav_ids:
                            hm.setdefault("favorites", {})[fid] = True
                        for tid, tlist in new_tags_map.items():
                            hm.setdefault("tags", {})[tid] = tlist
                    update_json(ctx["highlight_meta_path"], lambda: {"favorites": {}, "tags": {}}, _mut_hl_meta)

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
                body = self._read_credentials()
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)

            kwargs = {}
            if "display_name" in body:
                kwargs["display_name"] = body.get("display_name")
            if "library_public" in body:
                kwargs["library_public"] = body["library_public"]
            if "public_prefs" in body:
                kwargs["public_prefs"] = body["public_prefs"]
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
                state_after = self._auth_state(refresh=True)
            return self._send_json({"ok": True, "user": updated_u, "auth": self._with_integrations(state_after)}, 200, extra_headers=extra_headers)

        # Account credentials and visibility belong to the reader. A forgotten
        # password can be reset locally by the server operator.
        m_adm_u = re.match(r"^/api/admin/users/([^/]+)$", path)
        if m_adm_u:
            if not self._require_admin(write_op=True):
                return
            target_id = urllib.parse.unquote(m_adm_u.group(1))
            try:
                body = self._read_credentials()
            except Exception:
                return self._send_json({"error": "JSON inválido"}, 400)
            if {"password", "new_password", "library_public", "public_prefs"} & body.keys():
                return self._send_json({"error": "Solo el titular puede modificar estos datos desde su cuenta."}, 403)
            kwargs = {key: body[key] for key in ("display_name", "role", "is_active") if key in body}
            updated_u, err = USER_STORE.update_user(target_id, **kwargs)
            if err:
                return self._send_json({"error": err}, 400)
            return self._send_json({"ok": True, "user": updated_u})

        # PATCH /api/highlights/<hl_id>/meta -> toggle favorite, concept tags, and/or mark reviewed
        m_hl = re.match(r"^/api/highlights/(.+)/meta$", path)
        if m_hl:
            hl_id = urllib.parse.unquote(m_hl.group(1))
            body = self._read_json_or_400()
            if body is None:
                return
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
                    elif isinstance(raw_t, list):
                        raw_t = [str(t).strip().lstrip("#").lower() for t in raw_t if isinstance(t, (str, int, float))]
                    else:
                        raw_t = []
                    cur_tags = sorted({t for t in raw_t if t})
                if body.get("reviewed"):
                    cur_rev = datetime.now().isoformat(timespec="seconds")

                conn.execute(
                    "UPDATE highlights SET is_favorite = ?, tags = ?, last_reviewed_at = ? WHERE id = ?",
                    (cur_fav, json.dumps(cur_tags, ensure_ascii=False), cur_rev, hl_id),
                )
                conn.commit()

                def _mut_meta(hl_meta):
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
                update_json(ctx["highlight_meta_path"], lambda: {"favorites": {}, "tags": {}, "last_reviewed": {}}, _mut_meta)
                _invalidate_caches(ctx["db_path"])
                return self._send_json({"id": hl_id, "is_favorite": cur_fav, "tags": cur_tags, "last_reviewed_at": cur_rev})
            finally:
                conn.close()

        # PATCH /api/highlights/<hl_id> -> edit an existing manual highlight
        m_hl_edit = re.match(r"^/api/highlights/([^/]+)$", path)
        if m_hl_edit:
            hl_id = urllib.parse.unquote(m_hl_edit.group(1))
            body = self._read_json_or_400()
            if body is None:
                return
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

                if "quote" in body and body["quote"] is not None:
                    if not isinstance(body["quote"], str):
                        return self._send_json({"error": "La cita debe ser texto"}, 400)
                    quote = body["quote"].strip() or "[Apunte personal de lectura]"
                else:
                    quote = hl["quote"] or "[Apunte personal de lectura]"
                if "note" in body and body["note"] is not None:
                    if not isinstance(body["note"], str):
                        return self._send_json({"error": "El apunte debe ser texto"}, 400)
                    note = body["note"].strip()
                else:
                    note = hl.get("note") or ""
                raw_col = body.get("color")
                color = (raw_col if isinstance(raw_col, str) else (hl.get("color") or "yellow")).lower()
                if color not in COLOR_MAP_HEX:
                    color = "yellow"
                color_hex = COLOR_MAP_HEX[color]
                if "chapter" in body and body["chapter"] is not None:
                    if not isinstance(body["chapter"], str):
                        return self._send_json({"error": "El capítulo debe ser texto"}, 400)
                    chapter = body["chapter"].strip()
                else:
                    chapter = hl.get("chapter") or ""
                if "page_number" in body:
                    page_num = _parse_pos_int(body["page_number"], min_val=1, max_val=1000000)
                    progress = (
                        round(min(1.0, max(0.0, page_num / max(1, book["pages"]))), 4)
                        if (page_num and book.get("pages"))
                        else None
                    )
                else:
                    page_num = hl.get("page_number")
                    progress = (
                        round(min(1.0, max(0.0, page_num / max(1, book["pages"]))), 4)
                        if (page_num and book.get("pages"))
                        else hl.get("book_progress")
                    )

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

                def _mut_hl_edit(edits):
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
                update_json(ctx["manual_edits_path"], lambda: {"book_overrides": {}, "manual_highlights": []}, _mut_hl_edit)
                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                updated_hl = _row_to_hl(conn.execute("SELECT * FROM highlights WHERE id = ?", (hl_id,)).fetchone())
                return self._send_json(updated_hl)
            finally:
                conn.close()

        if path.startswith("/api/books/"):
            book_id = urllib.parse.unquote(path[len("/api/books/"):])
            body = self._read_json_or_400()
            if body is None:
                return
            allowed = {
                "platform", "my_review", "private_notes", "decimal_rating", "primary_genre",
                "synopsis", "date_started", "date_read", "shelf", "language", "pages", "custom_shelves",
                "dnf_reason", "dnf_page", "dnf_percent", "dnf_at", "paused_at",
                "paused_page", "paused_percent",
            }
            updates = {k: v for k, v in body.items() if k in allowed}
            if not updates:
                return self._send_json({"error": "Sin campos editables válidos"}, 400)
            for str_field in ("platform", "my_review", "private_notes", "primary_genre", "synopsis", "date_started", "date_read", "shelf", "language"):
                if str_field in updates and updates[str_field] is not None and not isinstance(updates[str_field], str):
                    return self._send_json({"error": f"El campo {str_field} debe ser texto"}, 400)

            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)

                if "shelf" in updates and updates["shelf"] not in ("read", "currently-reading", "to-read", "paused", "forgotten"):
                    return self._send_json({"error": "Estantería no válida."}, 400)

                for field in ("date_started", "date_read"):
                    if field in updates and updates[field]:
                        day = valid_date(updates[field])
                        if not day:
                            return self._send_json({"error": "La fecha de lectura no es válida."}, 400)
                        updates[field] = day
                if "decimal_rating" in updates and updates["decimal_rating"] not in (None, ""):
                    try:
                        rating = float(updates["decimal_rating"])
                    except (ValueError, TypeError, OverflowError):
                        rating = 0
                    if not 0.5 <= rating <= 5:
                        return self._send_json({"error": "La puntuación debe estar entre 0,5 y 5."}, 400)
                    updates["decimal_rating"] = round(rating, 2)

                if "pages" in updates:
                    if updates["pages"] in (None, ""):
                        updates.pop("pages", None)
                    else:
                        try:
                            pg = int(updates["pages"])
                        except (ValueError, TypeError, OverflowError):
                            pg = 0
                        if 0 < pg <= 1000000:
                            updates["pages"] = pg
                            updates["highlight_density"] = round((book.get("highlight_count") or 0) / (pg / 100.0), 2)
                            if book.get("reading_seconds") and book["reading_seconds"] >= 600:
                                hours = book["reading_seconds"] / 3600.0
                                pct = (book.get("kobo_percent_read") or 100.0) / 100.0
                                pph = round((pg * max(0.1, pct)) / hours, 1)
                                updates["pages_per_hour"] = pph if 5.0 <= pph <= 180.0 else None
                        else:
                            return self._send_json({"error": "El número de páginas no es válido."}, 400)

                err = _normalize_reading_state(updates, book)
                if err:
                    return self._send_json({"error": err}, 400)

                if not updates:
                    return self._send_json({"error": "Sin campos editables válidos"}, 400)

                if "custom_shelves" in updates:
                    raw_cs = updates["custom_shelves"]
                    if isinstance(raw_cs, str):
                        cs_list = [s.strip() for s in re.split(r"[,;]+", raw_cs) if s.strip()]
                    elif isinstance(raw_cs, list):
                        cs_list = [str(s).strip() for s in raw_cs if str(s).strip()]
                    else:
                        cs_list = []
                    updates["custom_shelves"] = cs_list

                # Recompute derived fields so my_rating, rating_delta, and genres stay in sync
                if "decimal_rating" in updates:
                    if updates["decimal_rating"] in (None, ""):
                        updates["decimal_rating"] = None
                        updates["my_rating"] = 0
                        updates["rating_delta"] = None
                    else:
                        dr = float(updates["decimal_rating"])
                        updates["decimal_rating"] = dr
                        updates["my_rating"] = max(1, min(5, int(round(dr))))
                        if book.get("average_rating"):
                            updates["rating_delta"] = round(dr - float(book["average_rating"]), 2)
                if "primary_genre" in updates and updates["primary_genre"]:
                    nf_set = get_nonfiction_genres()
                    pg_new = updates["primary_genre"]
                    updates["is_fiction"] = 0 if pg_new in nf_set else 1
                    existing_genres = [g for g in (book.get("genres") or []) if g != pg_new]
                    updates["genres"] = [pg_new] + existing_genres
                if "language" in updates and updates["language"]:
                    updates["language_source"] = "manual"

                db_updates = dict(updates)
                for _f in DNF_FIELDS:
                    if db_updates.get(_f) == "":
                        db_updates[_f] = None
                if "custom_shelves" in db_updates:
                    db_updates["custom_shelves"] = json.dumps(db_updates["custom_shelves"], ensure_ascii=False)
                if "genres" in db_updates:
                    db_updates["genres"] = json.dumps(db_updates["genres"], ensure_ascii=False)

                set_sql = ", ".join(f"{k} = ?" for k in db_updates.keys())
                conn.execute(f"UPDATE books SET {set_sql} WHERE id = ?", list(db_updates.values()) + [book_id])
                conn.commit()

                # Save to manual_edits.json AFTER DB commit (atomic update_json)
                cur_gr_source = (_get_meta_cached(conn, ctx) or {}).get("goodreads_source") or ""
                now_iso = datetime.now().isoformat(timespec="seconds")
                ov_fields = {k: v for k, v in updates.items() if k in allowed}
                def _mut_book_ov(edits):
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
                update_json(
                    ctx["manual_edits_path"],
                    lambda: {"book_overrides": {}, "book_overrides_meta": {}, "manual_highlights": []},
                    _mut_book_ov,
                )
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
            target_u = USER_STORE.get_user_by_id(target_id)
            target_db = USER_STORE.resolve_storage(target_u, create_if_missing=False)["db_path"] if target_u else None
            ok, err = USER_STORE.delete_user(target_id)
            if not ok:
                return self._send_json({"error": err or "No se pudo eliminar el usuario"}, 400)
            if target_db:
                _invalidate_caches(target_db)
                with _covers_lock:
                    _covers_states.pop(target_db, None)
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

        # DELETE /api/progress/<id> -> Quitar un avance añadido a mano (lo usa «Deshacer» en Inicio)
        if path.startswith("/api/progress/"):
            prog_id = urllib.parse.unquote(path[len("/api/progress/"):])
            ctx, _ = self._resolve_library_context(for_write=True)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT book_id, source FROM progress_updates WHERE id = ?", (prog_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "No encontrado"}, 404)
                if row["source"] != "manual":
                    return self._send_json({"error": "Solo se pueden borrar avances añadidos a mano"}, 403)
                book_id = row["book_id"]
                conn.execute("DELETE FROM progress_updates WHERE id = ?", (prog_id,))
                prog_cnt = conn.execute("SELECT COUNT(*) FROM progress_updates WHERE book_id = ?", (book_id,)).fetchone()[0]
                conn.execute("UPDATE books SET progress_count = ? WHERE id = ?", (prog_cnt, book_id))
                conn.commit()
                update_json(
                    ctx["manual_edits_path"],
                    lambda: {"book_overrides": {}, "manual_highlights": []},
                    lambda e: e.__setitem__("manual_progress", [p for p in e.get("manual_progress", []) if p.get("id") != prog_id]),
                )
                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                return self._send_json({"deleted": prog_id})
            finally:
                conn.close()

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

                update_json(
                    ctx["manual_edits_path"],
                    lambda: {"book_overrides": {}, "manual_highlights": []},
                    lambda e: e.__setitem__("manual_highlights", [h for h in e.get("manual_highlights", []) if h.get("id") != hl_id]),
                )
                def _clean_hl_meta(hm):
                    for bucket in ("favorites", "tags", "last_reviewed"):
                        if isinstance(hm.get(bucket), dict):
                            hm[bucket].pop(hl_id, None)
                update_json(ctx["highlight_meta_path"], lambda: {"favorites": {}, "tags": {}, "last_reviewed": {}}, _clean_hl_meta)

                _sync_book_markdown_from_db(conn, book_id, ctx=ctx)
                _invalidate_caches(ctx["db_path"])
                return self._send_json({"deleted": hl_id})
            finally:
                conn.close()

        if path.startswith("/api/books/"):
            book_id = urllib.parse.unquote(path[len("/api/books/"):])
            ctx, _ = self._resolve_library_context(for_write=True)
            if ctx.get("is_primary", True) and not book_id.startswith("manual:"):
                cur_edits = load_json(ctx["manual_edits_path"], {})
                retained_ids = {b.get("id") for b in cur_edits.get("manual_books", []) if isinstance(b, dict)}
                if book_id not in retained_ids:
                    return self._send_json({"error": "Solo se pueden eliminar libros añadidos manualmente"}, 403)
            conn = _conn(ctx)
            try:
                row = conn.execute("SELECT id FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                del_hl_ids = [r[0] for r in conn.execute("SELECT id FROM highlights WHERE book_id = ?", (book_id,)).fetchall()]
                conn.execute("DELETE FROM highlights_fts WHERE book_id = ?", (book_id,))
                conn.execute("DELETE FROM highlights WHERE book_id = ?", (book_id,))
                conn.execute("DELETE FROM progress_updates WHERE book_id = ?", (book_id,))
                conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
                conn.commit()

                def _mut_del_book(edits):
                    edits["manual_books"] = [b for b in edits.get("manual_books", []) if b.get("id") != book_id]
                    edits["manual_highlights"] = [h for h in edits.get("manual_highlights", []) if h.get("book_id") != book_id]
                    edits["manual_progress"] = [p for p in edits.get("manual_progress", []) if p.get("book_id") != book_id]
                    edits.get("book_overrides", {}).pop(book_id, None)
                    edits.get("book_overrides_meta", {}).pop(book_id, None)
                    if isinstance(edits.get("web_goodreads"), dict) and isinstance(edits["web_goodreads"].get("changes"), dict):
                        edits["web_goodreads"]["changes"].pop(book_id, None)
                update_json(ctx["manual_edits_path"], lambda: {"book_overrides": {}, "manual_highlights": []}, _mut_del_book)
                if del_hl_ids:
                    def _mut_del_hl_meta(hm):
                        for bucket in ("favorites", "tags", "last_reviewed"):
                            if isinstance(hm.get(bucket), dict):
                                for hid in del_hl_ids:
                                    hm[bucket].pop(hid, None)
                    update_json(ctx["highlight_meta_path"], lambda: {"favorites": {}, "tags": {}, "last_reviewed": {}}, _mut_del_hl_meta)
                _invalidate_caches(ctx["db_path"])
                return self._send_json({"deleted": book_id})
            finally:
                conn.close()

        self.send_error(404)


class ExclusiveThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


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
    parser.add_argument("--reset-password", metavar="USUARIO", help="Restablece localmente la contraseña y cierra las sesiones del usuario")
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

    if args.reset_password:
        account = USER_STORE.get_user_by_username(args.reset_password)
        if not account:
            parser.error("Usuario no encontrado")
        pwd = getpass.getpass(f"Nueva contraseña para @{account['username']} (mínimo 8 caracteres): ")
        if getpass.getpass("Repite la contraseña: ") != pwd:
            parser.error("Las contraseñas no coinciden")
        _, error = USER_STORE.update_user(account["id"], password=pwd)
        if error:
            parser.error(error)
        print("Contraseña actualizada. Se han cerrado todas las sesiones de la cuenta.")
        return

    if args.create_admin:
        uname = input("Nombre de usuario del administrador (ej. mario): ").strip()
        dname = input("Nombre visible (ej. Mario): ").strip()
        pwd = getpass.getpass("Contraseña (mínimo 8 caracteres): ")
        pwd2 = getpass.getpass("Repite la contraseña: ")
        if pwd != pwd2:
            print("ERROR: Las contraseñas no coinciden.")
            sys.exit(1)
        user, err = USER_STORE.bootstrap_primary_admin(uname, pwd, display_name=dname)
        if err:
            print(f"ERROR: {err}")
            sys.exit(1)
        print(f"Cuenta de administrador creada: @{user['username']} ({user['display_name']})")
        return

    if not os.path.exists(DB_PATH):
        init_empty_library_db(DB_PATH)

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
        mode_desc = "multiusuario (registro abierto)" if AUTH.open_registration else "multiusuario por invitación"
    elif AUTH.has_admin_password and AUTH.has_viewer_password:
        mode_desc = "privado con roles (visitantes con contraseña solo lectura · admin con contraseña)"
    elif AUTH.has_admin_password:
        mode_desc = "visitantes solo lectura · admin protegido por contraseña"
    elif AUTH.has_viewer_password:
        mode_desc = "privado solo lectura (requiere contraseña de visitante)"
    else:
        mode_desc = "configuración inicial pendiente en el servidor local"

    print(f"Biblioteca_App escuchando en http://{args.host}:{args.port}  (Ctrl+C para salir)")
    print(f"Seguridad: {mode_desc}")
    if args.host not in ("127.0.0.1", "localhost", "::1") and not AUTH.strict_read_only and not AUTH.has_admin_password and not AUTH.accounts_enabled:
        print("Configura el propietario en localhost o ejecuta python3 app/server.py --create-admin.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")


if __name__ == "__main__":
    main()
