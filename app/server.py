import argparse
import base64
import concurrent.futures
import getpass
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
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
SECRETS_PATH = os.environ.get("BIBLIOTECA_SECRETS_PATH") or os.path.join(CONFIG_DIR, "secrets.json")

SESSION_COOKIE_NAME = "ml_session"
SESSION_TTL_SECONDS = 30 * 24 * 3600
MAX_JSON_BODY_BYTES = 2 * 1024 * 1024
LOGIN_RATE_WINDOW_SECONDS = 300
LOGIN_RATE_MAX_FAILURES = 8
PBKDF2_ITERATIONS = 260000

sys.path.insert(0, PIPELINE_DIR)
sys.path.insert(0, APP_DIR)
from analytics_engine import (  # noqa: E402
    compute_activity_calendar,
    compute_gantt_reads,
    compute_series,
    compute_wrapped,
    find_related_highlights,
)
from build_outputs import write_book_markdown  # noqa: E402
from cover_fetcher import fetch_cover_for_book, file_md5, is_cover_missing_or_placeholder  # noqa: E402
from enrich_ratings import HC_STATUS_MAP, fetch_hardcover_my_library, get_hardcover_token, hc_graphql  # noqa: E402
from quote_context import get_quote_context  # noqa: E402
from utils import COLOR_MAP_HEX, load_json, save_json, stable_id  # noqa: E402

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
_covers_state = {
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
_cover_check_cache = {}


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


def _persist_book_cover(conn, book_id: str, rel_cover_path: str):
    conn.execute("UPDATE books SET cover_path = ? WHERE id = ?", (rel_cover_path, book_id))
    conn.commit()
    edits = load_json(MANUAL_EDITS_PATH, {"book_overrides": {}, "manual_highlights": []})
    edits.setdefault("book_overrides", {}).setdefault(book_id, {})["cover_path"] = rel_cover_path
    save_json(MANUAL_EDITS_PATH, edits)
    _cover_check_cache[rel_cover_path.replace("\\", "/")] = False
    try:
        _sync_book_markdown_from_db(conn, book_id)
    except Exception:
        pass


def _row_to_hl(row) -> dict:
    d = dict(row)
    try:
        d["tags"] = json.loads(d.get("tags") or "[]")
    except Exception:
        d["tags"] = []
    d["is_favorite"] = int(d.get("is_favorite") or 0)
    return d


def _conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def _row_to_book(row) -> dict:
    d = dict(row)
    for jf in ("custom_shelves", "genres", "sources", "hc_moods"):
        try:
            d[jf] = json.loads(d.get(jf) or "[]")
        except Exception:
            d[jf] = []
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
        "wrapped": compute_wrapped(books, hls),
        "gantt_reads": compute_gantt_reads(books),
        "series": compute_series(books),
        "concept_tags": sorted({t for h in hls for t in (h.get("tags") or [])}),
        "favorites_count": sum(1 for h in hls if h.get("is_favorite")),
    }


def _sync_book_markdown_from_db(conn, book_id: str):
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


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("ascii"),
        PBKDF2_ITERATIONS,
    ).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk}"


def verify_password(candidate: str, stored: str) -> bool:
    if not candidate or not stored:
        return False
    if stored.startswith("pbkdf2_sha256$"):
        parts = stored.split("$")
        if len(parts) != 4:
            return False
        _, iters_s, salt, expected_hex = parts
        try:
            iters = int(iters_s)
            if iters < 10000:
                return False
        except ValueError:
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            candidate.encode("utf-8"),
            salt.encode("ascii"),
            iters,
        ).hex()
        return hmac.compare_digest(dk, expected_hex)
    return hmac.compare_digest(candidate.encode("utf-8"), stored.encode("utf-8"))


class AuthManager:
    def __init__(self):
        self.strict_read_only = False
        self.admin_secret = ""
        self.viewer_secret = ""
        self.session_key = secrets.token_bytes(32)
        self.config_ver = "open"
        self._rate_lock = threading.Lock()
        self._failures = defaultdict(list)

    def configure(
        self,
        *,
        strict_read_only: bool = False,
        admin_secret: str = "",
        viewer_secret: str = "",
        session_secret: str = "",
    ):
        self.strict_read_only = bool(strict_read_only)
        self.admin_secret = "" if self.strict_read_only else (admin_secret or "").strip()
        self.viewer_secret = (viewer_secret or "").strip()
        ver_src = f"{int(self.strict_read_only)}|{self.admin_secret}|{self.viewer_secret}".encode("utf-8")
        self.config_ver = hashlib.sha256(ver_src).hexdigest()[:12]
        if (session_secret or "").strip():
            self.session_key = hashlib.sha256(b"ml-sess-v1:" + session_secret.strip().encode("utf-8")).digest()
        elif self.admin_secret or self.viewer_secret:
            seed = f"{self.admin_secret}\0{self.viewer_secret}".encode("utf-8")
            self.session_key = hashlib.sha256(b"ml-sess-v1:" + seed).digest()
        else:
            self.session_key = secrets.token_bytes(32)
        with self._rate_lock:
            self._failures.clear()

    @property
    def has_admin_password(self) -> bool:
        return bool(self.admin_secret) and not self.strict_read_only

    @property
    def has_viewer_password(self) -> bool:
        return bool(self.viewer_secret)

    def sign_session(self, role: str) -> str:
        payload = {
            "role": role,
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
            "ver": self.config_ver,
        }
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        sig = hmac.new(self.session_key, b64.encode("ascii"), hashlib.sha256).digest()
        sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
        return f"{b64}.{sig_b64}"

    def verify_session(self, token: str):
        if not token or "." not in token:
            return None
        try:
            b64, sig_b64 = token.split(".", 1)
            expected = hmac.new(self.session_key, b64.encode("ascii"), hashlib.sha256).digest()
            expected_b64 = base64.urlsafe_b64encode(expected).decode("ascii").rstrip("=")
            if not hmac.compare_digest(sig_b64, expected_b64):
                return None
            padded = b64 + "=" * (-len(b64) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            if payload.get("ver") != self.config_ver:
                return None
            if int(payload.get("exp") or 0) <= int(time.time()):
                return None
            role = payload.get("role")
            if role not in ("admin", "viewer"):
                return None
            if role == "admin" and not self.has_admin_password:
                return None
            if role == "viewer" and not self.has_viewer_password:
                return None
            return role
        except Exception:
            return None

    def resolve_state(self, cookie_token: str) -> dict:
        session_role = self.verify_session(cookie_token) if cookie_token else None
        if self.strict_read_only:
            can_write = False
            can_read = (session_role in ("viewer", "admin")) if self.has_viewer_password else True
            role = session_role if (self.has_viewer_password and session_role) else ("guest" if self.has_viewer_password else "readonly")
        elif self.has_admin_password:
            can_write = session_role == "admin"
            can_read = (session_role in ("viewer", "admin")) if self.has_viewer_password else True
            role = session_role or "guest"
        elif self.has_viewer_password:
            can_write = False
            can_read = session_role in ("viewer", "admin")
            role = session_role or "guest"
        else:
            can_write = True
            can_read = True
            role = "local"

        return {
            "read_only": not can_write,
            "strict_read_only": self.strict_read_only,
            "can_read": can_read,
            "can_write": can_write,
            "role": role,
            "authenticated": session_role is not None,
            "requires_login": not can_read,
            "admin_login_available": self.has_admin_password,
            "viewer_login_required": self.has_viewer_password,
        }

    def authenticate(self, password: str):
        if not isinstance(password, str) or not password:
            return None
        if self.has_admin_password and verify_password(password, self.admin_secret):
            return "admin"
        if self.has_viewer_password and verify_password(password, self.viewer_secret):
            return "viewer"
        return None

    def check_rate_limit(self, client_key: str) -> int:
        now = time.monotonic()
        with self._rate_lock:
            stamps = [t for t in self._failures.get(client_key, []) if now - t < LOGIN_RATE_WINDOW_SECONDS]
            self._failures[client_key] = stamps
            if len(stamps) >= LOGIN_RATE_MAX_FAILURES:
                return max(1, int(LOGIN_RATE_WINDOW_SECONDS - (now - stamps[0])))
        return 0

    def record_failure(self, client_key: str):
        now = time.monotonic()
        with self._rate_lock:
            stamps = [t for t in self._failures.get(client_key, []) if now - t < LOGIN_RATE_WINDOW_SECONDS]
            stamps.append(now)
            self._failures[client_key] = stamps

    def clear_failures(self, client_key: str):
        with self._rate_lock:
            self._failures.pop(client_key, None)


AUTH = AuthManager()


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


def _parse_bool_env(val: str) -> bool:
    return str(val or "").strip().lower() in ("1", "true", "yes", "on")


def _load_auth_config(args) -> dict:
    sec = load_json(SECRETS_PATH, {}) if os.path.isfile(SECRETS_PATH) else {}
    if not isinstance(sec, dict):
        sec = {}

    strict_ro = bool(args.read_only) or _parse_bool_env(os.environ.get("BIBLIOTECA_READ_ONLY", "")) or bool(sec.get("read_only"))
    admin_secret = (
        args.admin_password
        or os.environ.get("BIBLIOTECA_ADMIN_PASSWORD", "")
        or sec.get("admin_password_hash")
        or sec.get("admin_password")
        or ""
    )
    viewer_secret = (
        args.viewer_password
        or os.environ.get("BIBLIOTECA_VIEWER_PASSWORD", "")
        or sec.get("viewer_password_hash")
        or sec.get("viewer_password")
        or ""
    )
    session_secret = os.environ.get("BIBLIOTECA_SESSION_SECRET", "") or sec.get("session_secret") or ""
    return {
        "strict_read_only": strict_ro,
        "admin_secret": str(admin_secret),
        "viewer_secret": str(viewer_secret),
        "session_secret": str(session_secret),
    }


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
        xff = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if xff:
            return xff
        return self.client_address[0] if self.client_address else "unknown"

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
                "Modo solo lectura: inicia sesión como administrador para hacer cambios"
                if st["admin_login_available"]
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

    def _send_file(self, path: str, no_cache: bool = False):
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
                self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return
        ctype, _ = mimetypes.guess_type(path)
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self._send_security_headers()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", etag)
        if no_cache:
            self.send_header("Cache-Control", "no-cache")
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

        # Auth status (always accessible)
        if path == "/api/auth/status":
            return self._send_json(self._auth_state())

        # Static shell assets (always accessible so SPA can render login gate)
        if path == "/" or path == "/index.html":
            return self._send_file(os.path.join(STATIC_DIR, "index.html"), no_cache=True)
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

        # API routes
        if path == "/api/library":
            conn = _conn()
            try:
                books = [_row_to_book(r) for r in conn.execute("SELECT * FROM books").fetchall()]
                for b in books:
                    b["cover_missing"] = _is_bad_cover(b.get("cover_path"))
                if not auth["can_write"]:
                    books = [_sanitize_book_for_visitor(b) for b in books]
                analytics = _compute_analytics(conn)
                meta = load_json(JSON_PATH, {}).get("meta", {})
                return self._send_json({"books": books, "analytics": analytics, "meta": meta})
            finally:
                conn.close()

        if path.startswith("/api/books/"):
            book_id = urllib.parse.unquote(path[len("/api/books/"):])
            conn = _conn()
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)
                if not auth["can_write"]:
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

        if path == "/api/progress":
            q = (qs.get("q", [""])[0] or "").strip().lower()
            only_notes = (qs.get("has_note", [""])[0] or "").strip() == "1"
            conn = _conn()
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
            if not auth["can_write"]:
                return self._send_json({"error": "Acceso de administrador requerido"}, 403)
            with _pipeline_lock:
                return self._send_json(dict(_pipeline_state))

        if path == "/api/covers/status":
            if not auth["can_write"]:
                return self._send_json({"error": "Acceso de administrador requerido"}, 403)
            with _covers_lock:
                return self._send_json(dict(_covers_state))

        if path == "/api/hardcover/diff":
            if not auth["can_write"]:
                return self._send_json({"error": "Acceso de administrador requerido"}, 403)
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
            hl_id = urllib.parse.unquote(m_rel.group(1))
            conn = _conn()
            try:
                items = [_row_to_hl(r) for r in find_related_highlights(conn, hl_id, limit=5)]
                return self._send_json({"items": items})
            finally:
                conn.close()

        m_ctx = re.match(r"^/api/highlights/(.+)/context$", path)
        if m_ctx:
            hl_id = urllib.parse.unquote(m_ctx.group(1))
            try:
                radius = max(1, min(12, int((qs.get("radius", ["2"])[0] or "2"))))
            except Exception:
                radius = 2
            conn = _conn()
            try:
                hrow = conn.execute("SELECT * FROM highlights WHERE id = ?", (hl_id,)).fetchone()
                if not hrow:
                    return self._send_json({"error": "Subrayado no encontrado"}, 404)
                hl = _row_to_hl(hrow)
                brow = conn.execute("SELECT * FROM books WHERE id = ?", (hl["book_id"],)).fetchone()
                if not brow:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(brow)

                # Adjacent highlights in the same book (always useful, especially when no local EPUB exists)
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
                ctx["book_title"] = book.get("title")
                ctx["source_url"] = hl.get("source_url") or ""
                ctx["neighbors"] = {"prev": prev_hl, "next": next_hl}
                return self._send_json(ctx)
            finally:
                conn.close()

        if path == "/api/highlights":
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

            conn = _conn()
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
                    # Daily Flashbacks: 5 quotes prioritizing favorites & personal notes, randomized
                    order_sql = "ORDER BY (CASE WHEN COALESCE(h.is_favorite,0)=1 THEN 0 WHEN TRIM(COALESCE(h.note,''))!='' THEN 1 ELSE 2 END), RANDOM()"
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
            password = body.get("password") or ""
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

        # POST /api/pipeline/run -> Re-run pipeline asynchronously from the Web App
        if path == "/api/pipeline/run":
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

            threading.Thread(target=_run_bg, daemon=True).start()
            return self._send_json({"started": True, **_pipeline_state}, 202)

        # POST /api/hardcover/sync-batch -> Sync multiple books to @mari0 Hardcover account
        if path == "/api/hardcover/sync-batch":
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
                return self._send_json({"synced": synced, "errors": errors})
            finally:
                conn.close()

        # POST /api/hardcover/pull -> Refresh @mari0 Hardcover status & ratings into SQLite (non-destructive!)
        if path == "/api/hardcover/pull":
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
                return self._send_json({"username": prof.get("username"), "hardcover_total": len(my_hc), "books_updated": updated})
            finally:
                conn.close()

        # POST /api/covers/refresh-missing -> Automatically fetch covers for all missing or placeholder books
        if path == "/api/covers/refresh-missing":
            body = self._read_json_body()
            req_ids = body.get("book_ids") if isinstance(body.get("book_ids"), list) else None
            conn = _conn()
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
                if _covers_state["running"]:
                    return self._send_json({"started": False, "message": "Ya hay una actualización de portadas en curso", **_covers_state}, 409)
                if not targets:
                    _covers_state.update({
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
                    return self._send_json({"started": False, "message": "Todos los libros ya tienen portada válida", **_covers_state}, 200)
                _covers_state.update({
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
                token = get_hardcover_token()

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
                                    _covers_state["processed"] += 1
                                    _covers_state["failed"] += 1
                                    _covers_state["recent"] = (_covers_state["recent"] + [{"title": "Error", "ok": False, "error": str(exc)}])[-20:]
                                continue

                            if res.get("ok"):
                                c = _conn()
                                try:
                                    _persist_book_cover(c, bk["id"], res["cover_path"])
                                finally:
                                    c.close()
                                with _covers_lock:
                                    _covers_state["processed"] += 1
                                    _covers_state["updated"] += 1
                                    _covers_state["current_title"] = bk["title"]
                                    _covers_state["updated_ids"].append(bk["id"])
                                    _covers_state["recent"] = (_covers_state["recent"] + [{
                                        "id": bk["id"],
                                        "title": bk["title"],
                                        "ok": True,
                                        "source": res.get("source", ""),
                                    }])[-20:]
                            else:
                                with _covers_lock:
                                    _covers_state["processed"] += 1
                                    _covers_state["failed"] += 1
                                    _covers_state["current_title"] = bk["title"]
                                    _covers_state["recent"] = (_covers_state["recent"] + [{
                                        "id": bk["id"],
                                        "title": bk["title"],
                                        "ok": False,
                                        "error": res.get("error", ""),
                                    }])[-20:]
                finally:
                    with _covers_lock:
                        _covers_state["running"] = False
                        _covers_state["finished_at"] = datetime.now().isoformat(timespec="seconds")
                        _covers_state["current_title"] = ""

            threading.Thread(target=_run_covers_bg, daemon=True).start()
            with _covers_lock:
                return self._send_json({"started": True, **_covers_state}, 202)

        # POST /api/books/<id>/refresh-cover -> Automatically find and update cover for a single book
        m_cov = re.match(r"^/api/books/(.+)/refresh-cover$", path)
        if m_cov:
            book_id = urllib.parse.unquote(m_cov.group(1))
            body = self._read_json_body()
            skip_urls = set(body.get("skip_urls") or [])
            exclude_hashes = set(body.get("exclude_hashes") or [])
            conn = _conn()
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

                _persist_book_cover(conn, book_id, res["cover_path"])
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

        # POST /api/books/<id>/hardcover-sync -> Push rating & shelf status to @mari0 Hardcover account
        m_hc = re.match(r"^/api/books/(.+)/hardcover-sync$", path)
        if m_hc:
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
                return self._send_json({
                    "synced": True,
                    "hc_user_book_id": new_ub_id,
                    "hc_user_rating": new_rating,
                    "hc_user_status": new_status,
                })
            finally:
                conn.close()

        # POST /api/books/<id>/highlights (supports single OR bulk `items` list + tags + favorite)
        m = re.match(r"^/api/books/(.+)/highlights$", path)
        if m:
            book_id = urllib.parse.unquote(m.group(1))
            body = self._read_json_body()
            raw_items = body.get("items") if isinstance(body.get("items"), list) else [body]
            created_list = []

            conn = _conn()
            try:
                brow = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not brow:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(brow)
                edits = load_json(MANUAL_EDITS_PATH, {"book_overrides": {}, "manual_highlights": []})
                hl_meta = load_json(HIGHLIGHT_META_PATH, {"favorites": {}, "tags": {}})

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
                        INSERT OR REPLACE INTO highlights VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """, (
                        new_hl["id"], book_id, "manual", quote, note, color, color_hex,
                        chapter, page_num, 0, progress, created_at, None, is_fav, json.dumps(tags, ensure_ascii=False)
                    ))
                    conn.execute("""
                        INSERT INTO highlights_fts (highlight_id, book_id, book_title, author, quote, note, chapter)
                        VALUES (?,?,?,?,?,?,?)
                    """, (new_hl["id"], book_id, book["title"], book["author"], quote, note, chapter))
                    created_list.append(new_hl)

                if not created_list:
                    return self._send_json({"error": "Debes escribir una cita o un apunte."}, 400)

                save_json(MANUAL_EDITS_PATH, edits)
                save_json(HIGHLIGHT_META_PATH, hl_meta)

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

                _sync_book_markdown_from_db(conn, book_id)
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

        # PATCH /api/highlights/<hl_id>/meta -> toggle favorite and/or concept tags
        m_hl = re.match(r"^/api/highlights/(.+)/meta$", path)
        if m_hl:
            hl_id = urllib.parse.unquote(m_hl.group(1))
            body = self._read_json_body()
            conn = _conn()
            try:
                row = conn.execute("SELECT id, is_favorite, tags FROM highlights WHERE id = ?", (hl_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Subrayado no encontrado"}, 404)
                cur_fav = int(row["is_favorite"] or 0)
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

                conn.execute("UPDATE highlights SET is_favorite = ?, tags = ? WHERE id = ?", (cur_fav, json.dumps(cur_tags, ensure_ascii=False), hl_id))
                conn.commit()

                hl_meta = load_json(HIGHLIGHT_META_PATH, {"favorites": {}, "tags": {}})
                if cur_fav:
                    hl_meta.setdefault("favorites", {})[hl_id] = True
                else:
                    hl_meta.setdefault("favorites", {}).pop(hl_id, None)
                if cur_tags:
                    hl_meta.setdefault("tags", {})[hl_id] = cur_tags
                else:
                    hl_meta.setdefault("tags", {}).pop(hl_id, None)
                save_json(HIGHLIGHT_META_PATH, hl_meta)
                return self._send_json({"id": hl_id, "is_favorite": cur_fav, "tags": cur_tags})
            finally:
                conn.close()

        if path.startswith("/api/books/"):
            book_id = urllib.parse.unquote(path[len("/api/books/"):])
            body = self._read_json_body()
            allowed = {"platform", "my_review", "private_notes", "decimal_rating", "primary_genre", "synopsis", "date_read", "shelf", "language", "pages"}
            updates = {k: v for k, v in body.items() if k in allowed}
            if not updates:
                return self._send_json({"error": "Sin campos editables válidos"}, 400)

            conn = _conn()
            try:
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Libro no encontrado"}, 404)
                book = _row_to_book(row)

                if "pages" in updates and updates["pages"] not in (None, ""):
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

                # Save to manual_edits.json
                edits = load_json(MANUAL_EDITS_PATH, {"book_overrides": {}, "manual_highlights": []})
                edits.setdefault("book_overrides", {}).setdefault(book_id, {}).update({k: v for k, v in updates.items() if k in allowed})
                save_json(MANUAL_EDITS_PATH, edits)

                # Recompute rating_delta if decimal_rating changed
                if "decimal_rating" in updates and updates["decimal_rating"] not in (None, ""):
                    dr = float(updates["decimal_rating"])
                    updates["decimal_rating"] = dr
                    if book.get("average_rating"):
                        updates["rating_delta"] = round(dr - float(book["average_rating"]), 2)
                if "primary_genre" in updates and updates["primary_genre"]:
                    nf_set = {"Filosofía", "Psicología y Ciencia Cognitiva", "Ciencia y Divulgación", "Política, Economía y Sociedad", "Historia y Memorias"}
                    updates["is_fiction"] = 0 if updates["primary_genre"] in nf_set else 1
                if "language" in updates and updates["language"]:
                    updates["language_source"] = "manual"

                set_sql = ", ".join(f"{k} = ?" for k in updates.keys())
                conn.execute(f"UPDATE books SET {set_sql} WHERE id = ?", list(updates.values()) + [book_id])
                conn.commit()
                _sync_book_markdown_from_db(conn, book_id)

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

        if path.startswith("/api/highlights/"):
            hl_id = urllib.parse.unquote(path[len("/api/highlights/"):])
            conn = _conn()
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

                edits = load_json(MANUAL_EDITS_PATH, {"book_overrides": {}, "manual_highlights": []})
                edits["manual_highlights"] = [h for h in edits.get("manual_highlights", []) if h.get("id") != hl_id]
                save_json(MANUAL_EDITS_PATH, edits)

                _sync_book_markdown_from_db(conn, book_id)
                return self._send_json({"deleted": hl_id})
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
    args = parser.parse_args()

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
    if args.host not in ("127.0.0.1", "localhost", "::1") and not AUTH.strict_read_only and not AUTH.has_admin_password:
        print("AVISO: El servidor escucha fuera de 127.0.0.1 sin contraseña ni --read-only.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")


if __name__ == "__main__":
    main()
