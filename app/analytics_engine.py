import json
import os
import re
import threading
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Dict, List

_APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SERIES_ALIASES_PATH = os.path.join(_APP_ROOT, "config", "series_aliases.json")
_SERIES_IGNORE_PATH = os.path.join(_APP_ROOT, "config", "series_ignore.json")

DEFAULT_SERIES_ALIASES = {
    "the stormlight archive": "El archivo de las tormentas",
    "el archivo de las tormentas": "El archivo de las tormentas",
    "mistborn": "Nacidos de la bruma",
    "nacidos de la bruma": "Nacidos de la bruma",
    "remembrance of earth s past": "Trilogía de los tres cuerpos",
    "remembrance of earth’s past": "Trilogía de los tres cuerpos",
    "trilogía de los tres cuerpos": "Trilogía de los tres cuerpos",
    "trilogia de los tres cuerpos": "Trilogía de los tres cuerpos",
    "the witcher": "Saga de Geralt de Rivia",
    "saga de geralt de rivia": "Saga de Geralt de Rivia",
    "foundation": "Fundación (Foundation)",
    "fundación": "Fundación (Foundation)",
    "fundacion": "Fundación (Foundation)",
    "antonia scott": "Trilogía Reina Roja (Antonia Scott)",
    "reina roja": "Trilogía Reina Roja (Antonia Scott)",
    "southern reach": "Southern Reach",
    "blackwater": "Blackwater",
    "ender s saga": "La saga de Ender",
    "ender's saga": "La saga de Ender",
    "robot": "Serie de los Robots (Asimov)",
    "ciclo hainish": "Ciclo de Hainish",
    "hainish cycle": "Ciclo de Hainish",
    "hyperion cantos": "Los cantos de Hyperion",
    "imperial radch": "Imperial Radch",
    "wayward pines": "Wayward Pines",
    "harry potter": "Harry Potter",
    "los diablos": "Los diablos",
}


_SERIES_CONFIG_LOCK = threading.Lock()
_SERIES_ALIASES_CACHE = {"sig": None, "data": None}
_SERIES_IGNORE_CACHE = {"sig": None, "data": None}


def _file_sig(path: str):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def load_series_aliases() -> Dict[str, str]:
    sig = _file_sig(_SERIES_ALIASES_PATH)
    with _SERIES_CONFIG_LOCK:
        if _SERIES_ALIASES_CACHE["sig"] == sig and _SERIES_ALIASES_CACHE["data"] is not None:
            return _SERIES_ALIASES_CACHE["data"]
    aliases = dict(DEFAULT_SERIES_ALIASES)
    if sig is not None:
        try:
            with open(_SERIES_ALIASES_PATH, "r", encoding="utf-8") as f:
                custom = json.load(f)
            if isinstance(custom, dict):
                aliases.update({str(k).lower(): str(v) for k, v in custom.items() if k and v})
        except Exception:
            pass
    with _SERIES_CONFIG_LOCK:
        _SERIES_ALIASES_CACHE["sig"] = sig
        _SERIES_ALIASES_CACHE["data"] = aliases
    return aliases


SERIES_ALIASES = load_series_aliases()

STOPWORDS = {
    "que", "los", "las", "del", "una", "uno", "por", "con", "para", "como", "pero", "más", "mas",
    "este", "esta", "esto", "esos", "esas", "todo", "toda", "todos", "muy", "también", "tambien",
    "sobre", "entre", "cuando", "porque", "donde", "desde", "hasta", "hacia", "solo", "nada",
    "algo", "bien", "puede", "pueden", "hacer", "hecho", "sido", "está", "esta", "están", "eran",
    "había", "habia", "tiene", "tienen", "tener", "ser", "son", "fue", "sino", "aunque", "mismo",
    "misma", "otro", "otra", "otros", "otras", "cada", "sin", "sus", "nos", "les", "hay", "aquí",
    "the", "and", "that", "this", "with", "from", "have", "were", "been", "they", "their", "them",
    "what", "which", "when", "where", "there", "these", "those", "about", "into", "over", "after",
    "before", "other", "more", "most", "some", "such", "only", "very", "just", "than", "then",
    "also", "would", "could", "should", "will", "does", "didn", "doesn", "can", "not", "but", "for",
    "are", "was", "were", "has", "had", "you", "your", "our", "out", "all", "any", "one", "two",
}


def _day(value):
    """Only real calendar dates count. The import date is not a completion date."""
    try:
        return date.fromisoformat((value or "")[:10]).isoformat()
    except (ValueError, TypeError):
        return ""


def _rating(book):
    rating = book.get("decimal_rating") or book.get("my_rating")
    return rating if rating and 0 < rating <= 5 else None


def compute_activity_calendar(books: List[Dict], highlights: List[Dict], progress_updates: List[Dict]) -> Dict:
    """Build daily activity map grouped by year for GitHub-style 365-day contribution heatmap."""
    daily = defaultdict(lambda: {"highlights": 0, "progress": 0, "finished": 0, "total": 0})

    for h in highlights:
        d = _day(h.get("created_at"))
        if d:
            daily[d]["highlights"] += 1
            daily[d]["total"] += 1

    for p in progress_updates:
        d = _day(p.get("created_at"))
        if d:
            daily[d]["progress"] += 1
            daily[d]["total"] += 2

    for b in books:
        if b.get("shelf") == "read":
            d = _day(b.get("date_read"))
            if d:
                daily[d]["finished"] += 1
                daily[d]["total"] += 5

    by_year: Dict[str, Dict] = {}
    years = sorted({d[:4] for d in daily.keys()}, reverse=True)

    for yr in years:
        days_in_yr = {d: v for d, v in daily.items() if d.startswith(yr + "-")}
        sorted_dates = sorted(days_in_yr.keys())
        longest_streak = 0
        cur_streak = 0
        prev_dt = None
        busiest = None
        for ds in sorted_dates:
            dt = date.fromisoformat(ds)
            if prev_dt and (dt - prev_dt) == timedelta(days=1):
                cur_streak += 1
            else:
                cur_streak = 1
            if cur_streak > longest_streak:
                longest_streak = cur_streak
            prev_dt = dt
            if busiest is None or days_in_yr[ds]["total"] > busiest["total"]:
                busiest = {"date": ds, **days_in_yr[ds]}

        by_year[yr] = {
            "days": days_in_yr,
            "active_days": len(days_in_yr),
            "longest_streak": longest_streak,
            "total_highlights": sum(v["highlights"] for v in days_in_yr.values()),
            "total_progress": sum(v["progress"] for v in days_in_yr.values()),
            "total_finished": sum(v["finished"] for v in days_in_yr.values()),
            "busiest_day": busiest,
        }

    return {"years": years, "by_year": by_year}


def compute_monthly_timeline(books: List[Dict]) -> Dict:
    """Group finished books by year and month (1-12) for the monthly cover timeline."""
    by_yr_month = defaultdict(lambda: defaultdict(list))

    for b in books:
        if b.get("shelf") != "read":
            continue
        dr = _day(b.get("date_read"))
        m = re.match(r"^(\d{4})-(\d{2})", dr)
        if not m:
            continue
        yr = m.group(1)
        mo = int(m.group(2))
        if not (1 <= mo <= 12):
            continue
        by_yr_month[yr][mo].append({
            "id": b["id"],
            "title": b.get("title") or "",
            "author": b.get("author") or "",
            "cover_path": b.get("cover_path"),
            "date_read": dr[:10],
            "pages": b.get("pages") or 0,
            "decimal_rating": _rating(b),
            "my_rating": b.get("my_rating"),
            "primary_genre": b.get("primary_genre"),
            "platform": b.get("platform"),
        })

    years = sorted(by_yr_month.keys(), reverse=True)
    by_year: Dict[str, Dict] = {}

    for yr in years:
        months_list = []
        total_books = 0
        total_pages = 0
        active_months = 0
        best_month = None

        for mo in range(1, 13):
            mlist = sorted(
                by_yr_month[yr].get(mo, []),
                key=lambda x: (x["date_read"], x["title"].lower()),
            )
            cnt = len(mlist)
            pages = sum(x["pages"] for x in mlist)
            rated = [x["decimal_rating"] for x in mlist if x.get("decimal_rating")]
            avg_r = round(sum(rated) / len(rated), 2) if rated else None

            if cnt > 0:
                active_months += 1
                total_books += cnt
                total_pages += pages
                if best_month is None or (cnt, pages) > (best_month["books_count"], best_month["pages"]):
                    best_month = {"month": mo, "books_count": cnt, "pages": pages}

            months_list.append({
                "month": mo,
                "books_count": cnt,
                "pages": pages,
                "avg_rating": avg_r,
                "books": mlist,
            })

        by_year[yr] = {
            "year": yr,
            "total_books": total_books,
            "total_pages": total_pages,
            "active_months": active_months,
            "best_month": best_month,
            "months": months_list,
        }

    return {"years": years, "by_year": by_year}


def compute_wrapped(books: List[Dict], highlights: List[Dict]) -> Dict:
    """Summarise dated finishes. Send IDs, never personal text, for review selection."""
    groups = defaultdict(list)
    undated = 0
    for book in books:
        if book.get("shelf") != "read":
            continue
        day = _day(book.get("date_read"))
        if day:
            groups[day[:4]].append((day, book))
        else:
            undated += 1
    highlights_by_year = Counter(_day(h.get("created_at"))[:4] for h in highlights)

    def slim(book):
        if not book:
            return None
        return {key: book.get(key) for key in ("id", "title", "author", "cover_path", "pages", "date_read",
                                                "primary_genre", "average_rating", "highlight_count")} | {
            "decimal_rating": _rating(book),
        }

    result = {}
    years = sorted(groups, reverse=True)
    for yr in years:
        finished_pairs = sorted(groups[yr], key=lambda pair: (pair[0], pair[1]["id"]))
        finished = [b for _, b in finished_pairs]
        rated = [b for b in finished if _rating(b)]
        paged = [b for b in finished if b.get("pages") and b["pages"] > 0]
        pages = sum(b["pages"] for b in paged)
        genres = Counter(b["primary_genre"] for b in finished if b.get("primary_genre"))
        authors = Counter(b["author"] for b in finished if b.get("author"))
        moods = Counter(m for b in finished for m in (b.get("hc_moods") or []))
        languages = Counter(b["language"] for b in finished if b.get("language"))
        months = [0] * 12
        for day_str, _book in finished_pairs:
            months[int(day_str[5:7]) - 1] += 1
        ranked_pairs = sorted(finished_pairs, key=lambda pair: (
            _rating(pair[1]) or 0, bool((pair[1].get("my_review") or "").strip()),
            pair[1].get("highlight_count") or 0, pair[0]
        ), reverse=True)
        ranked = [b for _, b in ranked_pairs]
        reviews = [b["id"] for b in ranked if (b.get("my_review") or "").strip()]
        highlighted = max(finished, key=lambda b: b.get("highlight_count") or 0)
        result[yr] = {
            "year": yr,
            "books_count": len(finished),
            "prev_year_count": len(groups.get(str(int(yr) - 1), [])),
            "total_pages": pages,
            "books_with_pages": len(paged),
            "avg_pages": round(pages / len(paged)) if paged else None,
            "rated_count": len(rated),
            "avg_rating": round(sum(_rating(b) for b in rated) / len(rated), 2) if rated else None,
            "kobo_hours": round(sum(b.get("reading_seconds") or 0 for b in finished) / 3600, 1),
            "highlights_created": highlights_by_year[yr],
            "authors_count": len(authors),
            "top_authors": [{"name": a, "count": n} for a, n in authors.most_common(3) if n > 1],
            "top_genre": genres.most_common(1)[0][0] if genres else None,
            "genres": dict(genres.most_common()),
            "top_mood": moods.most_common(1)[0][0] if moods else None,
            "languages": dict(languages),
            "months": months,
            "active_months": sum(bool(n) for n in months),
            "review_ids": reviews,
            "finished_ids": [b["id"] for b in finished],
            "top_books": [slim(b) for b in ranked[:5] if _rating(b)],
            "latest_ids": [b["id"] for b in finished[-5:][::-1]],
            "lowest_books": [slim(b) for b in ranked[::-1] if _rating(b) and _rating(b) <= 3][:2],
            "longest_book": slim(max(paged, key=lambda b: b["pages"], default=None)),
            "shortest_book": slim(min(paged, key=lambda b: b["pages"], default=None)),
            "most_highlighted": slim(highlighted) if highlighted.get("highlight_count") else None,
        }
    return {"years": years, "by_year": result, "undated": undated}


def compute_gantt_reads(books: List[Dict]) -> List[Dict]:
    """Return books with both date_started and date_read for parallel reading Gantt chart."""
    items = []
    for b in books:
        ds = (b.get("date_started") or "")[:10]
        de = (b.get("date_read") or "")[:10]
        if not (re.match(r"^\d{4}-\d{2}-\d{2}$", ds) and re.match(r"^\d{4}-\d{2}-\d{2}$", de)):
            continue
        try:
            d1 = date.fromisoformat(ds)
            d2 = date.fromisoformat(de)
        except ValueError:
            continue
        if d2 < d1:
            d1, d2 = d2, d1
            ds, de = de, ds
        dur = (d2 - d1).days + 1
        if dur > 365:
            continue
        items.append({
            "id": b["id"],
            "title": b["title"],
            "author": b["author"],
            "start": ds,
            "end": de,
            "duration_days": dur,
            "platform": b.get("platform") or "Físico",
            "primary_genre": b.get("primary_genre"),
            "decimal_rating": _rating(b),
            "pages": b.get("pages"),
        })
    items.sort(key=lambda x: x["end"], reverse=True)
    return items[:45]


def _load_series_ignore() -> set:
    sig = _file_sig(_SERIES_IGNORE_PATH)
    with _SERIES_CONFIG_LOCK:
        if _SERIES_IGNORE_CACHE["sig"] == sig and _SERIES_IGNORE_CACHE["data"] is not None:
            return _SERIES_IGNORE_CACHE["data"]
    raw = []
    if sig is not None:
        try:
            with open(_SERIES_IGNORE_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f) or []
        except Exception:
            raw = []
    data = {" ".join(re.sub(r"[^a-záéíóúüñ0-9\s]", " ", str(x).lower()).split()) for x in raw if x}
    with _SERIES_CONFIG_LOCK:
        _SERIES_IGNORE_CACHE["sig"] = sig
        _SERIES_IGNORE_CACHE["data"] = data
    return data


def compute_series(books: List[Dict]) -> List[Dict]:
    """Detect sagas/series and unify bilingual names.

    Sources, in priority order:
      1. Hardcover series metadata (series_name / series_position / series_total / series_catalog),
         fetched by the pipeline for every book matched in Hardcover.
      2. Goodreads-style title tag "Título (Serie, #N)".
    Names are unified through config/series_aliases.json; sagas listed in
    config/series_ignore.json are hidden.
    """
    series_aliases = load_series_aliases()
    ignored = _load_series_ignore()
    series_map = defaultdict(list)
    series_totals: Dict[str, int] = {}
    series_catalogs: Dict[str, Dict[str, str]] = {}
    pat = re.compile(r"\(([^()]+?)(?:,\s*|\s+)#(\d+(?:\.\d+)?)\)\s*$")
    pat_alt = re.compile(r"\(([^()]+?)\s+(\d+)\)")

    def _norm_key(name: str) -> str:
        k = re.sub(r"[^a-záéíóúüñ0-9\s]", " ", name.lower())
        return " ".join(k.split())

    def _alias(name: str):
        return series_aliases.get(_norm_key(name)) or series_aliases.get(name.lower())

    def _title_tag(title: str):
        m = pat.search(title)
        is_alt = False
        if not m:
            m = pat_alt.search(title)
            is_alt = True
        if not m:
            return None
        try:
            num = float(m.group(2))
        except ValueError:
            return None
        if num <= 0 or num > 200:
            return None
        if is_alt and 1800 <= num <= 2100:
            return None
        return m.group(1).strip(), num

    # Learn equivalences between Hardcover names and title tags (e.g. "The Mistborn Saga"
    # <-> "Mistborn" -> alias "Nacidos de la bruma") so every book lands in the same saga.
    hc_to_canon: Dict[str, str] = {}
    tag_to_canon: Dict[str, str] = {}
    for b in books:
        hc_name = (b.get("series_name") or "").strip()
        tag = _title_tag(b.get("title") or "")
        if hc_name and tag:
            canon = _alias(hc_name) or _alias(tag[0]) or hc_name
            hc_to_canon.setdefault(_norm_key(hc_name), canon)
            tag_to_canon.setdefault(_norm_key(tag[0]), canon)

    for b in books:
        hc_name = (b.get("series_name") or "").strip()
        hc_pos = b.get("series_position")
        tag = _title_tag(b.get("title") or "")
        if hc_name and hc_pos is not None:
            canon = hc_to_canon.get(_norm_key(hc_name)) or _alias(hc_name) or hc_name
            num = float(hc_pos)
        elif tag:
            raw_series, num = tag
            canon = tag_to_canon.get(_norm_key(raw_series)) or _alias(raw_series) or raw_series
        else:
            continue
        if _norm_key(canon) in ignored or (hc_name and _norm_key(hc_name) in ignored):
            continue
        series_map[canon].append((num, b))
        tot = b.get("series_total")
        if hc_name and tot:
            series_totals[canon] = max(series_totals.get(canon, 0), int(tot))
        cat = b.get("series_catalog")
        if hc_name and isinstance(cat, dict) and len(cat) > len(series_catalogs.get(canon, {})):
            series_catalogs[canon] = cat

    series_list = []
    for sname, entries in series_map.items():
        known_total = series_totals.get(sname) or 0
        positions = {num for num, _ in entries}
        has_read = any(b.get("shelf") in ("read", "currently-reading") for _, b in entries)
        # Show sagas with 2+ installments in the library, or a single one you have read
        # when Hardcover says the saga continues (skip huge publisher collections).
        if len(positions) < 2:
            if known_total < 2 or not has_read or known_total > 40:
                continue
        entries.sort(key=lambda x: (x[0], x[1].get("original_pub_year") or 9999))
        items = []
        for num, b in entries:
            items.append({
                "id": b["id"],
                "num": int(num) if num.is_integer() else num,
                "title": b["title"],
                "author": b["author"],
                "shelf": b["shelf"],
                "decimal_rating": _rating(b),
                "average_rating": b.get("average_rating"),
                "pages": b.get("pages"),
                "cover_path": b.get("cover_path"),
                "date_read": b.get("date_read"),
            })
        read_items = [x for x in items if x["shelf"] == "read"]
        rated = [x["decimal_rating"] for x in read_items if x.get("decimal_rating")]
        next_unread = next((x for x in items if x["shelf"] != "read"), None)
        lib_positions = {x["num"] for x in items}
        main_positions = {p for p in lib_positions if isinstance(p, int) and p >= 1}
        extra_positions = lib_positions - main_positions  # novellas (#2.5), prequels (#0.5)...
        main_total = max(known_total, max(main_positions) if main_positions else 0)
        bounded_total = min(main_total, 200)
        total = max(len(lib_positions), main_total + len(extra_positions))
        n_read = len({x["num"] for x in read_items})
        catalog = series_catalogs.get(sname) or {}
        next_missing = next((n for n in range(1, bounded_total + 1) if n not in lib_positions), None)
        series_list.append({
            "name": sname,
            "author": items[0]["author"],
            "total": total,
            "in_library": len(lib_positions),
            "read": n_read,
            "pct": min(100, round(n_read / total * 100)) if total else 0,
            "avg_rating": round(sum(rated) / len(rated), 2) if rated else None,
            "next_unread": next_unread,
            "next_missing": next_missing,
            "next_missing_title": catalog.get(str(next_missing)) if next_missing else None,
            "books": items,
        })

    series_list.sort(key=lambda s: (-s["read"], -s["total"], s["name"]))
    return series_list


def find_related_highlights(conn, hl_id: str, limit: int = 5) -> List[Dict]:
    """Find conceptually related highlights in OTHER books using FTS5 BM25 keyword overlap."""
    row = conn.execute("SELECT book_id, quote, note, tags FROM highlights WHERE id = ?", (hl_id,)).fetchone()
    if not row:
        return []
    book_id = row["book_id"]
    text = f"{row['quote'] or ''} {row['note'] or ''} {row['tags'] or ''}"
    raw_words = re.findall(r"[a-zA-Záéíóúüñ]{4,}", text.lower())
    freq = Counter(w for w in raw_words if w not in STOPWORDS)
    if not freq:
        return []
    # Top 8 distinctive terms (prefer longer / repeated terms)
    keywords = [w for w, _ in sorted(freq.items(), key=lambda kv: (-kv[1], -len(kv[0])))[:8]]
    fts_expr = " OR ".join(f'"{k}"' for k in keywords)

    try:
        rows = conn.execute("""
            SELECT h.*, b.title AS book_title, b.author AS book_author, b.primary_genre
            FROM highlights_fts fts
            JOIN highlights h ON h.id = fts.highlight_id
            JOIN books b ON b.id = h.book_id
            WHERE highlights_fts MATCH ?
              AND h.book_id != ?
            ORDER BY bm25(highlights_fts)
            LIMIT ?
        """, (fts_expr, book_id, limit)).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
