import os
import re
import sqlite3
import tempfile
import zipfile
from typing import Dict, List, Optional, Tuple

from utils import KOBO_COLOR_MAP, LECTURAS_DIR, clean_isbn, stable_id


def find_latest_kobo_backup(base_dir: str = LECTURAS_DIR) -> Optional[Tuple[str, str]]:
    kobo_dir = os.path.join(base_dir, "kobo_bbdd")
    if not os.path.isdir(kobo_dir):
        return None
    candidates = []
    for entry in os.listdir(kobo_dir):
        full = os.path.join(kobo_dir, entry)
        m = re.search(r"(\d{8}-\d{6})", entry)
        sort_key = m.group(1) if m else entry
        if os.path.isdir(full) and os.path.exists(os.path.join(full, "KoboReader.sqlite")):
            candidates.append((sort_key, "dir", os.path.join(full, "KoboReader.sqlite")))
        elif entry.lower().endswith(".zip"):
            candidates.append((sort_key, "zip", full))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    _, kind, path = candidates[-1]
    return kind, path


def _clean_chapter_title(raw_title: str) -> str:
    if not raw_title:
        return ""
    t = raw_title.strip()
    if re.search(r"\.(x?html?|htm)$", t, re.IGNORECASE):
        t = os.path.basename(t)
        t = re.sub(r"\.(x?html?|htm)$", "", t, flags=re.IGNORECASE)
        t = t.replace("_", " ").strip()
    t = re.sub(r"\s+", " ", t)
    if len(t) > 100:
        t = t[:97].rstrip() + "..."
    return t


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    txt = re.sub(r"<br\s*/?>", "\n", raw, flags=re.IGNORECASE)
    txt = re.sub(r"</p>\s*<p[^>]*>", "\n\n", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", "", txt)
    return re.sub(r"\n{3,}", "\n\n", txt).strip()


def _normalize_iso_ts(ts: str) -> str:
    if not ts:
        return ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", ts.strip())
    if m:
        return m.group(1)
    return ts.strip()[:19]


def _table_columns(conn, table: str) -> set:
    try:
        return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.Error:
        return set()


def _col(columns: set, name: str, default: str = "NULL") -> str:
    return name if name in columns else default


def _to_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def read_kobo_db(db_path: str) -> List[Dict]:
    conn = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cur = conn.cursor()

        content_cols = _table_columns(conn, "content")
        if not {"ContentID", "Title"}.issubset(content_cols):
            return []

        type_filter = "ContentType = 6" if "ContentType" in content_cols else "1"
        active = []
        if "TimeSpentReading" in content_cols:
            active.append("COALESCE(TimeSpentReading, 0) > 0")
        if "ReadStatus" in content_cols:
            active.append("COALESCE(ReadStatus, 0) > 0")
        bookmark_cols = _table_columns(conn, "Bookmark")
        if "VolumeID" in bookmark_cols:
            active.append("ContentID IN (SELECT DISTINCT VolumeID FROM Bookmark)")
        active_sql = " OR ".join(active) if active else "1"

        book_rows = cur.execute(f"""
            SELECT ContentID, Title, {_col(content_cols, "Attribution")},
                   {_col(content_cols, "ReadStatus", "0")}, {_col(content_cols, "___PercentRead", "0")},
                   {_col(content_cols, "TimeSpentReading", "0")}, {_col(content_cols, "DateLastRead")},
                   {_col(content_cols, "WordCount")}, {_col(content_cols, "ISBN")},
                   {_col(content_cols, "Publisher")}, {_col(content_cols, "Description")},
                   {_col(content_cols, "Language")}
            FROM content
            WHERE {type_filter}
              AND ({active_sql})
        """).fetchall()

        spine_by_book: Dict[str, List[Tuple[int, str, str]]] = {}
        if {"ContentID", "BookID", "Title", "VolumeIndex", "ContentType"}.issubset(content_cols):
            try:
                for cid, bid, title, vidx in cur.execute("""
                    SELECT ContentID, BookID, Title, VolumeIndex
                    FROM content
                    WHERE ContentType = 9 AND BookID IS NOT NULL
                    ORDER BY BookID, VolumeIndex
                """).fetchall():
                    spine_by_book.setdefault(bid, []).append((vidx or 0, cid or "", title or ""))
            except sqlite3.Error:
                spine_by_book = {}

        toc_by_file: Dict[str, str] = {}
        if {"ContentID", "BookID", "Title", "VolumeIndex", "ContentType"}.issubset(content_cols):
            try:
                for cid, bid, title, vidx in cur.execute("""
                    SELECT ContentID, BookID, Title, VolumeIndex
                    FROM content
                    WHERE ContentType = 899 AND BookID IS NOT NULL
                    ORDER BY BookID, VolumeIndex
                """).fetchall():
                    if not cid or not title:
                        continue
                    base_cid = re.sub(r"(-\d+|#.*)$", "", cid)
                    clean_t = _clean_chapter_title(title)
                    if clean_t and base_cid not in toc_by_file:
                        toc_by_file[base_cid] = clean_t
                    if clean_t and cid not in toc_by_file:
                        toc_by_file[cid] = clean_t
            except sqlite3.Error:
                toc_by_file = {}

        first_event_by_book: Dict[str, str] = {}
        event_cols = _table_columns(conn, "Event")
        if {"ContentID", "FirstOccurrence"}.issubset(event_cols):
            try:
                for cid, first_occ in cur.execute("""
                    SELECT ContentID, MIN(FirstOccurrence)
                    FROM Event
                    WHERE ContentID IS NOT NULL AND FirstOccurrence IS NOT NULL
                    GROUP BY ContentID
                """).fetchall():
                    first_event_by_book[cid] = _normalize_iso_ts(first_occ)
            except sqlite3.Error:
                first_event_by_book = {}

        bm_rows = []
        if "VolumeID" in bookmark_cols:
            try:
                bm_rows = cur.execute(f"""
                    SELECT {_col(bookmark_cols, "BookmarkID")}, VolumeID, {_col(bookmark_cols, "ContentID")},
                           {_col(bookmark_cols, "Text")}, {_col(bookmark_cols, "Annotation")},
                           {_col(bookmark_cols, "DateCreated")}, {_col(bookmark_cols, "DateModified")},
                           {_col(bookmark_cols, "ChapterProgress")}, {_col(bookmark_cols, "Color")},
                           {_col(bookmark_cols, "Type")}, {_col(bookmark_cols, "Hidden")}
                    FROM Bookmark
                """).fetchall()
            except sqlite3.Error:
                bm_rows = []

        spine_pos_map: Dict[str, Tuple[int, int, str]] = {}
        for bid, items in spine_by_book.items():
            total = max(len(items), 1)
            for idx, (vidx, cid, title) in enumerate(items):
                spine_pos_map[cid] = (idx, total, title)

        bms_by_vol: Dict[str, List[Dict]] = {}
        for row in bm_rows:
            bm_id, vol_id, cid, text, note, created, modified, ch_prog, color_code, bm_type, hidden = row
            if str(hidden).lower() in ("true", "1"):
                continue
            quote = re.sub(r"\s+", " ", (text or "").strip())
            note_clean = (note or "").strip()
            if not quote and not note_clean:
                continue
            if not quote:
                quote = "[Marcador / Apunte sin cita seleccionada]"

            color_key = _to_int(color_code, 0)
            color_name, color_hex = KOBO_COLOR_MAP.get(color_key, ("yellow", "#fde096"))

            chapter_name = ""
            book_progress = None
            base_cid = re.sub(r"(-\d+|#.*)$", "", cid or "")
            if cid in toc_by_file:
                chapter_name = toc_by_file[cid]
            elif base_cid in toc_by_file:
                chapter_name = toc_by_file[base_cid]

            if cid in spine_pos_map:
                idx, total, stitle = spine_pos_map[cid]
                if not chapter_name:
                    chapter_name = _clean_chapter_title(stitle)
                cp = _to_float(ch_prog, 0.5) if ch_prog is not None else 0.5
                cp = max(0.0, min(1.0, cp))
                book_progress = round((idx + cp) / total, 4)
            elif base_cid in spine_pos_map:
                idx, total, stitle = spine_pos_map[base_cid]
                if not chapter_name:
                    chapter_name = _clean_chapter_title(stitle)
                cp = _to_float(ch_prog, 0.5) if ch_prog is not None else 0.5
                cp = max(0.0, min(1.0, cp))
                book_progress = round((idx + cp) / total, 4)
            elif ch_prog is not None:
                book_progress = round(max(0.0, min(1.0, _to_float(ch_prog, 0.0))), 4)

            ts = _normalize_iso_ts(created or modified or "")
            bms_by_vol.setdefault(vol_id, []).append({
                "id": stable_id("kobo_hl", bm_id or f"{vol_id}|{quote[:40]}|{ts}"),
                "source": "kobo",
                "quote": quote,
                "note": note_clean,
                "color": color_name,
                "color_hex": color_hex,
                "chapter": chapter_name,
                "page_number": None,
                "page_is_estimated": 1,
                "book_progress": book_progress,
                "created_at": ts,
                "source_url": None,
            })

        kobo_books: List[Dict] = []
        for row in book_rows:
            cid, title, auth, rstat, pct, tsec, dlast, wc, isbn, pub, desc, lang = row
            if not title:
                continue
            hls = bms_by_vol.get(cid, [])
            if _to_int(tsec) == 0 and len(hls) == 0 and _to_int(rstat) == 0:
                continue
            hls.sort(key=lambda h: (h["book_progress"] if h["book_progress"] is not None else 2.0, h["created_at"]))

            hl_dates = [h["created_at"] for h in hls if h["created_at"]]
            candidates_start = [d for d in [first_event_by_book.get(cid, ""), min(hl_dates) if hl_dates else ""] if d]
            date_started = min(candidates_start)[:10] if candidates_start else ""
            date_last_ts = _normalize_iso_ts(dlast or "")
            date_last = date_last_ts[:10]
            word_count = _to_int(wc) if wc is not None else 0

            kobo_books.append({
                "kobo_id": cid,
                "title": title.strip(),
                "author": (auth or "").strip(),
                "read_status": _to_int(rstat),
                "percent_read": _to_float(pct),
                "reading_seconds": _to_int(tsec),
                "date_started": date_started,
                "date_last_read": date_last,
                "date_last_read_ts": date_last_ts,
                "word_count": word_count or None,
                "isbn": clean_isbn(isbn or ""),
                "publisher": (pub or "").strip(),
                "synopsis": _strip_html(desc or ""),
                "language": (lang or "").strip().lower()[:2] or None,
                "highlights": hls,
            })

        return kobo_books
    finally:
        if conn is not None:
            conn.close()


def ingest_kobo(base_dir: str = LECTURAS_DIR) -> Tuple[List[Dict], Optional[str]]:
    found = find_latest_kobo_backup(base_dir)
    if not found:
        return [], None

    kind, path = found
    tmp_path = None
    try:
        if kind == "zip":
            with zipfile.ZipFile(path, "r") as zf:
                members = [m for m in zf.namelist() if m.lower().endswith("koboreader.sqlite")]
                if not members:
                    return [], path
                with tempfile.NamedTemporaryFile(delete=False, suffix=".sqlite") as tf:
                    tf.write(zf.read(members[0]))
                    tmp_path = tf.name
            db_path = tmp_path
        else:
            db_path = path
        return read_kobo_db(db_path), path
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
