import difflib
import os
from typing import Dict, List, Optional, Tuple

from utils import CONFIG_DIR, author_last_name, load_json, norm_text, norm_title_core, stable_id


def _build_aliases() -> Dict[str, str]:
    cfg = load_json(os.path.join(CONFIG_DIR, "manual_matches.json"), {})
    raw = cfg.get("title_aliases", {})
    return {norm_text(k): norm_text(v) for k, v in raw.items()}


def _find_matching_book(
    source_title: str,
    source_author: str,
    source_isbn: str,
    source_gr_id: Optional[str],
    books: List[Dict],
    aliases: Dict[str, str],
) -> Optional[Dict]:
    # 1. Exact Goodreads ID
    if source_gr_id:
        for b in books:
            if b.get("goodreads_id") == str(source_gr_id):
                return b

    # 2. Exact ISBN / ISBN13
    if source_isbn and len(source_isbn) >= 10:
        for b in books:
            if source_isbn in (b.get("isbn", ""), b.get("isbn13", "")):
                return b

    nt = norm_text(source_title)
    nc = norm_title_core(source_title)
    alt_nt = aliases.get(nt, "")
    alt_nc = aliases.get(nc, "")
    candidates_t = {x for x in (nt, nc, alt_nt, alt_nc) if x}
    s_last = author_last_name(source_author)

    # 3. Exact normalized title or core title or alias match
    exact_hits = []
    for b in books:
        bt = norm_text(b["title"])
        bc = norm_title_core(b["title"])
        if bt in candidates_t or bc in candidates_t:
            exact_hits.append(b)
    if len(exact_hits) == 1:
        return exact_hits[0]
    if len(exact_hits) > 1:
        # Disambiguate by author last name or prefer 'read' shelf
        for b in exact_hits:
            if s_last and s_last == author_last_name(b["author"]):
                return b
        for b in exact_hits:
            if b["shelf"] == "read":
                return b
        return exact_hits[0]

    # 4. Containment / high fuzzy ratio with author check
    best_book = None
    best_score = 0.0
    for b in books:
        bt = norm_text(b["title"])
        bc = norm_title_core(b["title"])
        b_last = author_last_name(b["author"])
        author_ok = (not s_last) or (not b_last) or (s_last == b_last) or (s_last in norm_text(b["author"])) or (b_last in norm_text(source_author))

        score = 0.0
        for ct in candidates_t:
            if len(ct) >= 6 and (ct in bt or bt in ct or ct in bc or bc in ct):
                if author_ok:
                    score = max(score, 0.92)
            r1 = difflib.SequenceMatcher(None, ct, bt).ratio()
            r2 = difflib.SequenceMatcher(None, ct, bc).ratio()
            r = max(r1, r2)
            if author_ok and r >= 0.82:
                score = max(score, r)
            elif r >= 0.93:
                score = max(score, r)

        if score > best_score:
            best_score = score
            best_book = b

    return best_book


def _merge_highlights(book: Dict, new_hls: List[Dict]):
    existing_keys = {
        (norm_text(h["quote"])[:80], h.get("source", ""))
        for h in book["highlights"]
    }
    for h in new_hls:
        key = (norm_text(h["quote"])[:80], h.get("source", ""))
        if key in existing_keys:
            continue
        existing_keys.add(key)
        # Estimate page number for Kobo highlights using Goodreads page count
        if h.get("source") == "kobo" and h.get("page_number") is None and h.get("book_progress") is not None and book.get("pages"):
            h["page_number"] = max(1, round(h["book_progress"] * book["pages"]))
            h["page_is_estimated"] = 1
        # Estimate book_progress for GPB highlights using exact page / Goodreads pages
        if h.get("source") == "gpb" and h.get("book_progress") is None and h.get("page_number") and book.get("pages"):
            h["book_progress"] = round(min(1.0, max(0.0, h["page_number"] / max(1, book["pages"]))), 4)
        book["highlights"].append(h)


def _refine_platform(book: Dict):
    sources = set(book.get("sources", []))
    has_kobo = "kobo" in sources
    has_gpb = "gpb" in sources
    if has_kobo and has_gpb:
        book["platform"] = "Kobo + Play Libros"
    elif has_kobo:
        book["platform"] = "Kobo"
    elif has_gpb:
        book["platform"] = "Google Play Libros"
    else:
        b_low = (book.get("binding") or "").lower()
        if "kindle" in b_low or "ebook" in b_low:
            book["platform"] = "Digital"
        else:
            book["platform"] = "Físico"


def match_and_merge(
    gr_books: List[Dict],
    kobo_books: List[Dict],
    gpb_books: List[Dict],
    calibre_books: List[Dict],
    gr_export_cutoff: str = "2026-01-05",
) -> Tuple[List[Dict], Dict]:
    aliases = _build_aliases()
    books = list(gr_books)
    report = {
        "goodreads_total": len(gr_books),
        "kobo_matched": 0,
        "kobo_added_new": [],
        "gpb_matched": 0,
        "gpb_added_new": [],
        "gpb_shelf_mismatches": [],
        "calibre_matched": 0,
        "calibre_unmatched": [],
        "id_aliases": {},
    }

    # --- 1. Merge Kobo ---
    for kb in kobo_books:
        match = _find_matching_book(kb["title"], kb["author"], kb.get("isbn", ""), None, books, aliases)
        if match is not None:
            report["kobo_matched"] += 1
            kobo_syn_id = stable_id("kobo", kb["title"], kb["author"])
            if kobo_syn_id != match["id"]:
                report["id_aliases"][kobo_syn_id] = match["id"]
            if "kobo" not in match["sources"]:
                match["sources"].append("kobo")
            match["kobo_percent_read"] = max(match.get("kobo_percent_read") or 0, kb["percent_read"])
            match["reading_seconds"] = max(match.get("reading_seconds") or 0, kb["reading_seconds"])
            if kb["date_started"] and (not match["date_started"] or kb["date_started"] < match["date_started"]):
                match["date_started"] = kb["date_started"]
            # Only promote to 'read' if Kobo finished STRICTLY AFTER the latest Goodreads CSV export!
            if kb["read_status"] == 2 and kb["date_last_read"] > gr_export_cutoff and match["shelf"] != "read":
                match["shelf"] = "read"
                if not match["date_read"]:
                    match["date_read"] = kb["date_last_read"]
            elif not match["date_read"] and match["shelf"] == "read" and kb["read_status"] == 2 and kb["date_last_read"]:
                match["date_read"] = kb["date_last_read"]
            if not match["synopsis"] and kb["synopsis"]:
                match["synopsis"] = kb["synopsis"]
            if kb["language"] and not match["language"]:
                match["language"] = kb["language"]
            _merge_highlights(match, kb["highlights"])
        else:
            # Book read on Kobo after Goodreads export (or not yet logged on Goodreads)
            shelf = "read" if kb["read_status"] == 2 or kb["percent_read"] >= 95 else ("currently-reading" if kb["read_status"] == 1 else "to-read")
            new_b = {
                "id": stable_id("kobo", kb["title"], kb["author"]),
                "goodreads_id": None,
                "title": kb["title"],
                "original_title": None,
                "author": kb["author"] or "Autor desconocido",
                "additional_authors": "",
                "author_country": None,
                "author_country_code": None,
                "author_gender": None,
                "language": kb["language"] or "es",
                "isbn": kb.get("isbn", ""),
                "isbn13": kb.get("isbn", "") if len(kb.get("isbn", "")) == 13 else "",
                "publisher": kb.get("publisher", ""),
                "binding": "Kobo eBook",
                "platform": "Kobo",
                "shelf": shelf,
                "custom_shelves": ["kobo-post-export"] if kb["date_last_read"] > gr_export_cutoff else [],
                "my_rating": 0,
                "decimal_rating": None,
                "average_rating": None,
                "rating_delta": None,
                "pages": round(kb["word_count"] / 275) if kb.get("word_count") else None,
                "year_published": None,
                "original_pub_year": None,
                "date_read": kb["date_last_read"] if shelf == "read" else "",
                "date_added": kb["date_started"] or kb["date_last_read"],
                "date_started": kb["date_started"],
                "read_count": 1 if shelf == "read" else 0,
                "my_review": "",
                "private_notes": "",
                "synopsis": kb.get("synopsis", ""),
                "primary_genre": None,
                "genres": [],
                "is_fiction": None,
                "cover_path": None,
                "kobo_percent_read": kb["percent_read"],
                "reading_seconds": kb["reading_seconds"],
                "pages_per_hour": None,
                "sources": ["kobo"],
                "raw_tags": [],
                "highlights": [],
            }
            _merge_highlights(new_b, kb["highlights"])
            books.append(new_b)
            report["kobo_added_new"].append(kb["title"])

    # --- 2. Merge Google Play Books ---
    for gb in gpb_books:
        match = _find_matching_book(gb["title"], gb["author"], "", None, books, aliases)
        if match is not None:
            report["gpb_matched"] += 1
            gpb_syn_id = stable_id("gpb", gb["title"], gb["author"])
            if gpb_syn_id != match["id"]:
                report["id_aliases"][gpb_syn_id] = match["id"]
            if "gpb" not in match["sources"]:
                match["sources"].append("gpb")
            if not match.get("cover_path") and gb.get("cover_path"):
                match["cover_path"] = gb["cover_path"]
            hl_dates = [h["created_at"] for h in gb["highlights"] if h.get("created_at")]
            if match["shelf"] in ("currently-reading", "read") and not match.get("date_started") and hl_dates:
                match["date_started"] = min(hl_dates)[:10]
            if match["shelf"] == "to-read" and gb["highlights"]:
                # Goodreads is source of truth: preserve shelf, attach all highlights, and flag mismatch
                report["gpb_shelf_mismatches"].append({
                    "book_id": match["id"],
                    "title": match["title"],
                    "shelf": match["shelf"],
                    "gpb_highlights": len(gb["highlights"]),
                    "latest_highlight_at": max(hl_dates)[:10] if hl_dates else "",
                })
            _merge_highlights(match, gb["highlights"])
        else:
            # Play Books book not yet in Goodreads — add only if it has highlights
            if gb["highlights"]:
                hl_dates = [h["created_at"] for h in gb["highlights"] if h.get("created_at")]
                earliest_hl = min(hl_dates)[:10] if hl_dates else ""
                latest_hl = max(hl_dates)[:10] if hl_dates else ""
                # Highlights strictly after the latest Goodreads CSV export indicate an active reading
                # not yet logged on Goodreads (avoid assuming it's finished). Older pre-cutoff ones remain 'read'.
                is_active_post_export = bool(latest_hl and gr_export_cutoff and latest_hl > gr_export_cutoff)
                shelf = "currently-reading" if is_active_post_export else "read"
                new_b = {
                    "id": stable_id("gpb", gb["title"], gb["author"]),
                    "goodreads_id": None,
                    "title": gb["title"],
                    "original_title": None,
                    "author": gb["author"] or "Autor desconocido",
                    "additional_authors": "",
                    "author_country": None,
                    "author_country_code": None,
                    "author_gender": None,
                    "language": "es",
                    "isbn": "",
                    "isbn13": "",
                    "publisher": gb.get("publisher", ""),
                    "binding": "Google Play Books",
                    "platform": "Google Play Libros",
                    "shelf": shelf,
                    "custom_shelves": ["solo-play-libros"],
                    "my_rating": 0,
                    "decimal_rating": None,
                    "average_rating": None,
                    "rating_delta": None,
                    "pages": None,
                    "year_published": None,
                    "original_pub_year": None,
                    "date_read": "" if is_active_post_export else latest_hl,
                    "date_added": earliest_hl,
                    "date_started": earliest_hl,
                    "read_count": 0 if is_active_post_export else 1,
                    "my_review": "",
                    "private_notes": "",
                    "synopsis": "",
                    "primary_genre": None,
                    "genres": [],
                    "is_fiction": None,
                    "cover_path": gb.get("cover_path"),
                    "kobo_percent_read": None,
                    "reading_seconds": 0,
                    "pages_per_hour": None,
                    "sources": ["gpb"],
                    "raw_tags": [],
                    "highlights": [],
                }
                _merge_highlights(new_b, gb["highlights"])
                books.append(new_b)
                report["gpb_added_new"].append(gb["title"])

    # --- 3. Merge Calibre (covers, tags, synopsis) ---
    for cb in calibre_books:
        match = _find_matching_book(cb["title"], cb["author"], cb.get("isbn", ""), cb.get("goodreads_id"), books, aliases)
        if match is not None:
            report["calibre_matched"] += 1
            if "calibre" not in match["sources"]:
                match["sources"].append("calibre")
            if cb.get("cover_path"):
                # Calibre local covers are high-res and reliable
                match["cover_path"] = cb["cover_path"]
            if cb.get("synopsis") and len(cb["synopsis"]) > len(match.get("synopsis") or ""):
                match["synopsis"] = cb["synopsis"]
            if cb.get("tags"):
                match["raw_tags"] = list(dict.fromkeys(match["raw_tags"] + cb["tags"]))
            if cb.get("language"):
                match["language"] = cb["language"]
        else:
            report["calibre_unmatched"].append(cb["title"])

    # --- 4. Compute derived metrics per book ---
    for b in books:
        _refine_platform(b)
        # Re-estimate Kobo page numbers if pages were enriched
        if b.get("pages"):
            for h in b["highlights"]:
                if h.get("source") == "kobo" and h.get("page_number") is None and h.get("book_progress") is not None:
                    h["page_number"] = max(1, round(h["book_progress"] * b["pages"]))
                    h["page_is_estimated"] = 1
                elif h.get("source") == "gpb" and h.get("book_progress") is None and h.get("page_number"):
                    h["book_progress"] = round(min(1.0, max(0.0, h["page_number"] / max(1, b["pages"]))), 4)

        b["highlights"].sort(
            key=lambda h: (
                h["book_progress"] if h.get("book_progress") is not None else 2.0,
                h.get("page_number") if h.get("page_number") is not None else 99999,
                h.get("created_at") or "",
            )
        )
        b["highlight_count"] = len(b["highlights"])
        b["note_count"] = sum(1 for h in b["highlights"] if (h.get("note") or "").strip())
        if b.get("pages") and b["pages"] > 0:
            b["highlight_density"] = round(b["highlight_count"] / (b["pages"] / 100.0), 2)
        else:
            b["highlight_density"] = 0.0

        if b.get("reading_seconds") and b["reading_seconds"] >= 600 and b.get("pages"):
            hours = b["reading_seconds"] / 3600.0
            pct = (b.get("kobo_percent_read") or 100.0) / 100.0
            eff_pages = b["pages"] * max(0.1, pct)
            pph = round(eff_pages / hours, 1)
            # Sanity clamp (ignore outliers where Kobo was left open or only 1 chapter read)
            b["pages_per_hour"] = pph if 5.0 <= pph <= 180.0 else None
        else:
            b["pages_per_hour"] = None

    return books, report
