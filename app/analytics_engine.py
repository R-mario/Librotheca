import json
import os
import re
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


def load_series_aliases() -> Dict[str, str]:
    aliases = dict(DEFAULT_SERIES_ALIASES)
    if os.path.isfile(_SERIES_ALIASES_PATH):
        try:
            with open(_SERIES_ALIASES_PATH, "r", encoding="utf-8") as f:
                custom = json.load(f)
            if isinstance(custom, dict):
                aliases.update({str(k).lower(): str(v) for k, v in custom.items() if k and v})
        except Exception:
            pass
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


def compute_activity_calendar(books: List[Dict], highlights: List[Dict], progress_updates: List[Dict]) -> Dict:
    """Build daily activity map grouped by year for GitHub-style 365-day contribution heatmap."""
    daily = defaultdict(lambda: {"highlights": 0, "progress": 0, "finished": 0, "total": 0})

    for h in highlights:
        d = (h.get("created_at") or "")[:10]
        if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            daily[d]["highlights"] += 1
            daily[d]["total"] += 1

    for p in progress_updates:
        d = (p.get("created_at") or "")[:10]
        if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            daily[d]["progress"] += 1
            daily[d]["total"] += 2

    for b in books:
        if b.get("shelf") == "read":
            d = (b.get("date_read") or "")[:10]
            if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
                daily[d]["finished"] += 1
                daily[d]["total"] += 5

    by_year: Dict[str, Dict] = {}
    years = sorted({d[:4] for d in daily.keys() if d[:4] >= "2020"}, reverse=True)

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
        dr = (b.get("date_read") or "").strip()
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
            "decimal_rating": b.get("decimal_rating"),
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
    """Year-in-Review ('Wrapped') summary per reading year."""
    read_books = [b for b in books if b.get("shelf") == "read"]
    by_yr_books = defaultdict(list)
    for b in read_books:
        yr = (b.get("date_read") or "")[:4]
        if yr.isdigit():
            by_yr_books[yr].append(b)

    hl_by_yr = Counter()
    for h in highlights:
        yr = (h.get("created_at") or "")[:4]
        if yr.isdigit():
            hl_by_yr[yr] += 1

    years = sorted(by_yr_books.keys(), reverse=True)
    result = {}

    def _slim(b):
        return {
            "id": b["id"],
            "title": b["title"],
            "author": b["author"],
            "cover_path": b.get("cover_path"),
            "decimal_rating": b.get("decimal_rating"),
            "average_rating": b.get("average_rating"),
            "pages": b.get("pages"),
            "primary_genre": b.get("primary_genre"),
            "highlight_count": b.get("highlight_count") or 0,
            "date_read": b.get("date_read"),
        }

    for yr in years:
        blist = by_yr_books[yr]
        prev_yr = str(int(yr) - 1)
        prev_cnt = len(by_yr_books.get(prev_yr, []))
        rated = [b for b in blist if b.get("decimal_rating")]
        avg_r = round(sum(b["decimal_rating"] for b in rated) / len(rated), 2) if rated else None
        total_pages = sum(b.get("pages") or 0 for b in blist)
        total_hours = round(sum(b.get("reading_seconds") or 0 for b in blist) / 3600.0, 1)
        genres = Counter(b.get("primary_genre") or "Sin género" for b in blist)
        moods = Counter(m for b in blist for m in (b.get("hc_moods") or []))
        langs = Counter(b.get("language") or "es" for b in blist)

        top_books = sorted(rated, key=lambda b: (b["decimal_rating"], b.get("rating_delta") or 0, b.get("highlight_count") or 0), reverse=True)[:5]
        low_books = sorted(rated, key=lambda b: (b["decimal_rating"], b.get("rating_delta") or 0))[:2]
        with_pages = [b for b in blist if b.get("pages")]
        longest = max(with_pages, key=lambda b: b["pages"]) if with_pages else None
        shortest = min(with_pages, key=lambda b: b["pages"]) if with_pages else None
        most_hl = max(blist, key=lambda b: b.get("highlight_count") or 0) if blist else None
        if most_hl and (most_hl.get("highlight_count") or 0) == 0:
            most_hl = None

        result[yr] = {
            "year": yr,
            "books_count": len(blist),
            "prev_year_count": prev_cnt,
            "total_pages": total_pages,
            "avg_pages": round(total_pages / len(blist)) if blist else 0,
            "avg_rating": avg_r,
            "kobo_hours": total_hours,
            "highlights_created": hl_by_yr.get(yr, 0),
            "top_genre": genres.most_common(1)[0][0] if genres else None,
            "top_mood": moods.most_common(1)[0][0] if moods else None,
            "languages": dict(langs),
            "top_books": [_slim(b) for b in top_books],
            "lowest_books": [_slim(b) for b in low_books if b["decimal_rating"] <= 3.0],
            "longest_book": _slim(longest) if longest else None,
            "shortest_book": _slim(shortest) if shortest else None,
            "most_highlighted": _slim(most_hl) if most_hl else None,
        }

    return {"years": years, "by_year": result}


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
            "decimal_rating": b.get("decimal_rating"),
            "pages": b.get("pages"),
        })
    items.sort(key=lambda x: x["end"], reverse=True)
    return items[:45]


def _load_series_ignore() -> set:
    raw = []
    if os.path.isfile(_SERIES_IGNORE_PATH):
        try:
            with open(_SERIES_IGNORE_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f) or []
        except Exception:
            raw = []
    return {" ".join(re.sub(r"[^a-záéíóúüñ0-9\s]", " ", str(x).lower()).split()) for x in raw if x}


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
        m = pat.search(title) or pat_alt.search(title)
        if not m:
            return None
        return m.group(1).strip(), float(m.group(2))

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
                "decimal_rating": b.get("decimal_rating"),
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
        total = max(len(lib_positions), main_total + len(extra_positions))
        missing = [n for n in range(1, main_total + 1) if n not in lib_positions]
        n_read = len({x["num"] for x in read_items})
        catalog = series_catalogs.get(sname) or {}
        next_missing = missing[0] if missing else None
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
