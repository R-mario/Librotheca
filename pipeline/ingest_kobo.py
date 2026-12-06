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
    # If it looks like a raw filename (OPS/EL_RIO_0011.htm), strip path and extension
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
    # e.g. '2025-06-29T08:33:32.759' or '2025-06-29T07:44:40Z' -> '2025-06-29T08:33:32'
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", ts.strip())
    if m:
        return m.group(1)
    return ts.strip()[:19]


def ingest_kobo(base_dir: str = LECTURAS_DIR) -> Tuple[List[Dict], Optional[str]]:
    found = find_latest_kobo_backup(base_dir)
    if not found:
        return [], None

    kind, path = found
    tmp_path = None
    conn = None
    try:
        if kind == "zip":
            with zipfile.ZipFile(path, "r") as zf:
                members = [m for m in zf.namelist() if m.endswith("KoboReader.sqlite")]
                if not members:
                    return [], path
                with tempfile.NamedTemporaryFile(delete=False, suffix=".sqlite") as tf:
                    tf.write(zf.read(members[0]))
                    tmp_path = tf.name
            db_path = tmp_path
        else:
            db_path = path

        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cur = conn.cursor()

        # 1. Fetch active books (have reading time, bookmarks, or read status > 0)
        book_rows = cur.execute("""
            SELECT ContentID, Title, Attribution, ReadStatus, ___PercentRead, TimeSpentReading,
                   DateLastRead, WordCount, ISBN, Publisher, Description, Language
            FROM content
            WHERE ContentType = 6
              AND (
                  TimeSpentReading > 0
                  OR ReadStatus > 0
                  OR ContentID IN (SELECT DISTINCT VolumeID FROM Bookmark)
              )
        """).fetchall()

        # 2. Build spine & TOC lookup per BookID/VolumeID
        # Spine items: ContentType = 9 (ordered by VolumeIndex)
        spine_by_book: Dict[str, List[Tuple[int, str, str]]] = {}
        for cid, bid, title, vidx in cur.execute("""
            SELECT ContentID, BookID, Title, VolumeIndex
            FROM content
            WHERE ContentType = 9 AND BookID IS NOT NULL
            ORDER BY BookID, VolumeIndex
        """).fetchall():
            spine_by_book.setdefault(bid, []).append((vidx or 0, cid or "", title or ""))

        # TOC items: ContentType = 899 (human-readable chapter titles)
        toc_by_file: Dict[str, str] = {}
        for cid, bid, title, vidx in cur.execute("""
            SELECT ContentID, BookID, Title, VolumeIndex
            FROM content
            WHERE ContentType = 899 AND BookID IS NOT NULL
            ORDER BY BookID, VolumeIndex
        """).fetchall():
            if not cid or not title:
                continue
            # Strip fragment like '-1' or '#anchor' at end to match spine file path
            base_cid = re.sub(r"(-\d+|#.*)$", "", cid)
            clean_t = _clean_chapter_title(title)
            if clean_t and base_cid not in toc_by_file:
                toc_by_file[base_cid] = clean_t
            if clean_t and cid not in toc_by_file:
                toc_by_file[cid] = clean_t

        # 3. Earliest event per ContentID (start reading timestamp)
        first_event_by_book: Dict[str, str] = {}
        for cid, first_occ in cur.execute("""
            SELECT ContentID, MIN(FirstOccurrence)
            FROM Event
            WHERE ContentID IS NOT NULL AND FirstOccurrence IS NOT NULL
            GROUP BY ContentID
        """).fetchall():
            first_event_by_book[cid] = _normalize_iso_ts(first_occ)

        # 4. Bookmarks & Highlights
        bms_by_vol: Dict[str, List[Dict]] = {}
        bm_rows = cur.execute("""
            SELECT BookmarkID, VolumeID, ContentID, Text, Annotation, DateCreated, DateModified,
                   ChapterProgress, Color, Type, Hidden
            FROM Bookmark
            WHERE (Hidden IS NULL OR LOWER(CAST(Hidden AS TEXT)) != 'true')
        """).fetchall()

        # Precompute spine index lookup
        spine_pos_map: Dict[str, Tuple[int, int, str]] = {}
        for bid, items in spine_by_book.items():
            total = max(len(items), 1)
            for idx, (vidx, cid, title) in enumerate(items):
                spine_pos_map[cid] = (idx, total, title)

        for row in bm_rows:
            bm_id, vol_id, cid, text, note, created, modified, ch_prog, color_code, bm_type, _ = row
            quote = re.sub(r"\s+", " ", (text or "").strip())
            note_clean = (note or "").strip()
            if not quote and not note_clean:
                continue
            if not quote:
                quote = "[Marcador / Apunte sin cita seleccionada]"

            color_name, color_hex = KOBO_COLOR_MAP.get(color_code if color_code is not None else 0, ("yellow", "#fde096"))

            # Resolve chapter name and book progress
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
                cp = float(ch_prog) if ch_prog is not None else 0.5
                cp = max(0.0, min(1.0, cp))
                book_progress = round((idx + cp) / total, 4)
            elif base_cid in spine_pos_map:
                idx, total, stitle = spine_pos_map[base_cid]
                if not chapter_name:
                    chapter_name = _clean_chapter_title(stitle)
                cp = float(ch_prog) if ch_prog is not None else 0.5
                cp = max(0.0, min(1.0, cp))
                book_progress = round((idx + cp) / total, 4)
            elif ch_prog is not None:
                book_progress = round(max(0.0, min(1.0, float(ch_prog))), 4)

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
            # Skip unread store promos with 0 time and 0 highlights
            if (tsec or 0) == 0 and len(hls) == 0 and (rstat or 0) == 0:
                continue
            # Sort highlights by book_progress then timestamp
            hls.sort(key=lambda h: (h["book_progress"] if h["book_progress"] is not None else 2.0, h["created_at"]))

            # Earliest date: min of first event and earliest highlight
            hl_dates = [h["created_at"] for h in hls if h["created_at"]]
            candidates_start = [d for d in [first_event_by_book.get(cid, ""), min(hl_dates) if hl_dates else ""] if d]
            date_started = min(candidates_start)[:10] if candidates_start else ""
            date_last = _normalize_iso_ts(dlast or "")[:10]

            kobo_books.append({
                "kobo_id": cid,
                "title": title.strip(),
                "author": (auth or "").strip(),
                "read_status": int(rstat or 0),  # 2=finished, 1=reading, 0=unread
                "percent_read": float(pct or 0),
                "reading_seconds": int(tsec or 0),
                "date_started": date_started,
                "date_last_read": date_last,
                "word_count": int(wc or 0) if wc else None,
                "isbn": clean_isbn(isbn or ""),
                "publisher": (pub or "").strip(),
                "synopsis": _strip_html(desc or ""),
                "language": (lang or "").strip().lower()[:2] or None,
                "highlights": hls,
            })

        return kobo_books, path
    finally:
        if conn is not None:
            conn.close()
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
