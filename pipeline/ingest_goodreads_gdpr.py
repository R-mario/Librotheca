import glob
import html
import io
import json
import os
import re
import zipfile
from typing import Dict, List, Tuple

from utils import CACHE_DIR, LECTURAS_DIR, norm_text, norm_title_core, stable_id


def _clean_utc_ts(raw: str) -> str:
    """Convert '2025-03-08 13:07:22 UTC' -> '2025-03-08T13:07:22'."""
    if not raw or raw == "(not provided)":
        return ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})[\sT](\d{2}:\d{2}:\d{2})", raw.strip())
    if m:
        return f"{m.group(1)}T{m.group(2)}"
    return raw.strip()[:19]


def _extract_book_title_from_activity(activity_str: str) -> str:
    if not activity_str or activity_str == "(not provided)":
        return ""
    m = re.search(r"(?:User status|Read status) for book\s+(.+)$", activity_str.strip(), re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _parse_progress_marker(activity_name: str) -> Tuple[object, object]:
    """Parse 'Reading Progress - page 360' or 'Reading Progress - 40%' -> (page, percent)."""
    if not activity_name:
        return None, None
    m_pg = re.search(r"page\s+(\d+)", activity_name, re.IGNORECASE)
    if m_pg:
        return int(m_pg.group(1)), None
    m_pct = re.search(r"(\d+)\s*%", activity_name)
    if m_pct:
        return None, int(m_pct.group(1))
    return None, None


def find_gdpr_zips(base_dir: str = LECTURAS_DIR) -> List[str]:
    patterns = [
        os.path.join(base_dir, "Goodreads_personal_data*.zip"),
        os.path.join(base_dir, "goodreads_personal_data*.zip"),
    ]
    if os.path.abspath(base_dir) == os.path.abspath(LECTURAS_DIR):
        patterns.extend([
            os.path.join(CACHE_DIR, "Goodreads_personal_data*.zip"),
            os.path.join(CACHE_DIR, "goodreads_personal_data*.zip"),
        ])
    else:
        patterns.append(os.path.join(base_dir, "Biblioteca_App", "cache", "Goodreads_personal_data*.zip"))
    found = []
    for pat in patterns:
        found.extend(glob.glob(pat))
    # Deduplicate & sort oldest -> newest so newer exports enrich without losing history
    unique = sorted(set(found), key=lambda p: os.path.getmtime(p))
    return unique


def _read_inner_json(outer_zf: zipfile.ZipFile, inner_zip_name: str, json_name: str):
    if inner_zip_name not in outer_zf.namelist():
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(outer_zf.read(inner_zip_name)), "r") as inner:
            if json_name not in inner.namelist():
                return None
            return json.loads(inner.read(json_name).decode("utf-8", errors="replace"))
    except Exception:
        return None


def ingest_goodreads_gdpr(base_dir: str = LECTURAS_DIR) -> Tuple[Dict, List[str]]:
    """
    Strictly ADDITIVE ingestion of Goodreads GDPR exports.
    NEVER overwrites book shelf, rating, review, or date_read from newer Goodreads CSVs.
    Extracts:
      - progress_updates: live reading notes (notes.json) + page/percent checkpoints (activity.json)
      - start_dates: earliest BookStatusReading timestamp per book title (only used as fallback)
    """
    zips = find_gdpr_zips(base_dir)
    if not zips:
        return {"updates": [], "start_dates": {}}, []

    updates_by_key: Dict[str, Dict] = {}
    start_dates: Dict[str, str] = {}

    for zp in zips:
        with zipfile.ZipFile(zp, "r") as outer:
            # 1. ReadingProgressWithNote from notes.zip/notes.json
            notes_raw = _read_inner_json(outer, "notes.zip", "notes.json")
            if isinstance(notes_raw, list) and len(notes_raw) >= 2 and isinstance(notes_raw[1], dict):
                for n in notes_raw[1].get("notes", []):
                    if str(n.get("is_deleted", "No")).lower() == "yes":
                        continue
                    text = html.unescape((n.get("note_text") or "").strip())
                    if not text or text == "(not provided)":
                        continue
                    product = (n.get("product") or "").strip()
                    alt_title = _extract_book_title_from_activity(n.get("activity") or "")
                    ts = _clean_utc_ts(n.get("created_at") or "")
                    if not product and not alt_title:
                        continue
                    dedup_key = stable_id("gr_prog", norm_title_core(product or alt_title), ts[:16], text[:80])
                    updates_by_key[dedup_key] = {
                        "id": dedup_key,
                        "source": "goodreads_gdpr",
                        "product_title": product or alt_title,
                        "alt_title": alt_title,
                        "page": None,
                        "percent": None,
                        "note_text": text,
                        "created_at": ts,
                    }

            # 2. ReadingProgress & BookStatusReading from activity.zip/activity.json
            act_raw = _read_inner_json(outer, "activity.zip", "activity.json")
            if isinstance(act_raw, list) and len(act_raw) >= 2 and isinstance(act_raw[1], dict):
                for a in act_raw[1].get("activities", []):
                    atype = a.get("activity_type") or ""
                    product = (a.get("product") or "").strip()
                    alt_title = _extract_book_title_from_activity(a.get("activity") or "")
                    title = product or alt_title
                    ts = _clean_utc_ts(a.get("created_at") or "")
                    if not title or title == "(not provided)":
                        continue

                    if atype == "BookStatusReading" and ts:
                        k = norm_title_core(title)
                        d10 = ts[:10]
                        if k and (k not in start_dates or d10 < start_dates[k]):
                            start_dates[k] = d10
                    elif atype == "ReadingProgress":
                        pg, pct = _parse_progress_marker(a.get("activity_name") or "")
                        if pg is None and pct is None:
                            continue
                        dedup_key = stable_id("gr_prog", norm_title_core(title), ts[:16], str(pg), str(pct))
                        if dedup_key not in updates_by_key:
                            updates_by_key[dedup_key] = {
                                "id": dedup_key,
                                "source": "goodreads_gdpr",
                                "product_title": title,
                                "alt_title": alt_title,
                                "page": pg,
                                "percent": pct,
                                "note_text": "",
                                "created_at": ts,
                            }

    updates = sorted(updates_by_key.values(), key=lambda x: x["created_at"] or "")
    return {"updates": updates, "start_dates": start_dates}, [os.path.basename(z) for z in zips]


def merge_gdpr_into_books(books: List[Dict], gdpr_data: Dict, aliases: Dict[str, str]) -> Dict:
    """
    Attach GDPR progress updates and missing start_dates to matched books.
    STRICT GUARANTEE: Never modifies shelf, my_rating, decimal_rating, my_review, or date_read.
    """
    updates = gdpr_data.get("updates") or []
    start_dates = gdpr_data.get("start_dates") or {}

    # Build fast lookup maps
    by_norm = {}
    by_core = {}
    for b in books:
        nt = norm_text(b["title"])
        nc = norm_title_core(b["title"])
        # Prefer read / currently-reading if duplicates
        if nt and (nt not in by_norm or b["shelf"] == "read"):
            by_norm[nt] = b
        if nc and (nc not in by_core or b["shelf"] == "read"):
            by_core[nc] = b
        b.setdefault("progress_updates", [])

    def _resolve_book(title_a: str, title_b: str = ""):
        for raw_t in (title_a, title_b):
            if not raw_t:
                continue
            nt = norm_text(raw_t)
            nc = norm_title_core(raw_t)
            for cand in (nt, nc, aliases.get(nt, ""), aliases.get(nc, "")):
                if not cand:
                    continue
                if cand in by_norm:
                    return by_norm[cand]
                if cand in by_core:
                    return by_core[cand]
        # Substring fallback for series subtitles
        for raw_t in (title_a, title_b):
            nc = norm_title_core(raw_t)
            if len(nc) >= 6:
                for k, b in by_core.items():
                    if len(k) >= 6 and (nc in k or k in nc):
                        return b
        return None

    matched_updates = 0
    unmatched_titles = set()

    for u in updates:
        book = _resolve_book(u["product_title"], u.get("alt_title", ""))
        if not book:
            unmatched_titles.add(u["product_title"])
            continue
        matched_updates += 1
        entry = {
            "id": u["id"],
            "source": "goodreads_gdpr",
            "page": u["page"],
            "percent": u["percent"],
            "note_text": u["note_text"],
            "created_at": u["created_at"],
        }
        # Compute percent from page or page from percent if book has pages
        if book.get("pages") and book["pages"] > 0:
            if entry["page"] is not None and entry["percent"] is None:
                entry["percent"] = min(100, max(0, round(entry["page"] / book["pages"] * 100)))
            elif entry["percent"] is not None and entry["page"] is None:
                entry["page"] = max(1, round(entry["percent"] / 100.0 * book["pages"]))

        existing_ids = {x["id"] for x in book["progress_updates"]}
        if entry["id"] not in existing_ids:
            book["progress_updates"].append(entry)

        # Fill date_started ONLY if empty (strictly non-overwriting!)
        if not book.get("date_started") and entry["created_at"]:
            book["date_started"] = entry["created_at"][:10]

        # Also promote notes with text into highlights? No, keep in dedicated progress_updates
        # (and index in FTS5 in build_outputs.py!)

    # Fill missing date_started from BookStatusReading (strictly fallback only)
    filled_starts = 0
    for b in books:
        if not b.get("date_started"):
            nc = norm_title_core(b["title"])
            d = start_dates.get(nc) or start_dates.get(aliases.get(nc, ""))
            if d:
                b["date_started"] = d
                filled_starts += 1
        # Sort progress_updates chronologically and merge near-duplicate page+note within 3 min
        b["progress_updates"].sort(key=lambda x: x.get("created_at") or "")
        b["progress_count"] = len(b["progress_updates"])

    return {
        "total_gdpr_updates": len(updates),
        "matched_updates": matched_updates,
        "notes_with_text": sum(1 for u in updates if u["note_text"]),
        "unmatched_titles": sorted(unmatched_titles),
        "start_dates_filled": filled_starts,
    }
