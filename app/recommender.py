import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from typing import Dict, List, Optional, Set, Tuple

from analytics_engine import compute_series, load_series_aliases

FAVORITE_SHELF_NAMES = {
    "favoritos",
    "favorito",
    "favorites",
    "favorite",
    "favourites",
    "favourite",
    "top",
    "top-favorites",
    "all-time-favorites",
    "mis-favoritos",
}

from discovery import profile_for, tune_queue

MODES = {
    "balanced": {
        "label": "Recomendado",
        "description": "Equilibra el ADN de tus favoritos, el momento actual de tus lecturas y tus preferencias históricas.",
    },
    "change_pace": {
        "label": "Cambio de aires",
        "description": "Rompe la inercia reciente y rescata géneros, formatos o extensiones que llevas tiempo sin tocar.",
    },
    "favorites": {
        "label": "ADN Favoritos",
        "description": "Prioriza libros con mayor afinidad directa hacia tus favoritos marcados en Goodreads.",
    },
    "safe_bet": {
        "label": "Apuesta segura",
        "description": "Autores que ya te conquistaron, continuaciones de sagas queridas y títulos de alto consenso.",
    },
    "rescue": {
        "label": "Rescate del TBR",
        "description": "Saca a la superficie joyas que llevan meses o años esperando en tu lista pendiente.",
    },
    "quick_read": {
        "label": "Lectura ágil",
        "description": "Obras breves o de ritmo accesible que encajan bien con tu gusto sin exigir un gran compromiso.",
    },
}

MOOD_LABELS_ES = {
    "challenging": "exigente",
    "reflective": "reflexivo",
    "mysterious": "misterioso",
    "dark": "oscuro",
    "emotional": "emotivo",
    "tense": "tenso",
    "inspiring": "inspirador",
    "adventurous": "aventurero",
    "informative": "informativo",
    "sad": "melancólico",
    "hopeful": "esperanzador",
    "funny": "irónico/divertido",
    "lighthearted": "ligero",
    "relaxing": "pausado",
}

_SERIES_PAT = re.compile(r"\(([^()]+?)(?:,\s*|\s+)#(\d+(?:\.\d+)?)\)\s*$")
_SERIES_PAT_ALT = re.compile(r"\(([^()]+?)\s+(\d+)\)")


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _norm_text(text: str) -> str:
    s = _strip_accents(text).lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return " ".join(s.split())


def _norm_title_core(title: str) -> str:
    t = re.sub(r"\([^)]*\)", " ", title or "")
    t = t.split(":", 1)[0]
    return _norm_text(t)


def _norm_author(author: str) -> str:
    return _norm_text(author or "")


def _parse_iso_date(raw: Optional[str]) -> Optional[date]:
    if not raw or len(raw) < 10:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def is_favorite_book(book: Dict) -> bool:
    shelves = book.get("custom_shelves") or []
    for s in shelves:
        if _norm_text(str(s)).replace(" ", "-") in FAVORITE_SHELF_NAMES or _norm_text(str(s)) in FAVORITE_SHELF_NAMES:
            return True
    return False


def _effective_rating(book: Dict) -> Optional[float]:
    dr = book.get("decimal_rating")
    mr = book.get("my_rating")
    val = dr if (dr is not None and dr > 0) else (mr if (mr is not None and mr > 0) else None)
    return float(val) if val else None


def _community_rating_and_votes(book: Dict) -> Tuple[Optional[float], int]:
    """Return best available external rating and approximate vote weight."""
    hc_votes = int(book.get("hc_ratings_count") or 0)
    ol_votes = int(book.get("ol_ratings_count") or 0)
    gb_votes = int(book.get("gb_ratings_count") or 0)
    votes = max(hc_votes, ol_votes, gb_votes)
    for key in ("consensus_rating", "hc_rating", "average_rating", "ol_rating", "gb_rating"):
        v = book.get(key)
        if v is not None and float(v) > 0:
            return float(v), votes
    return None, 0


def _length_bucket(pages: Optional[int]) -> Optional[str]:
    if not pages or pages <= 0:
        return None
    if pages < 200:
        return "short"
    if pages < 350:
        return "medium"
    if pages < 550:
        return "substantial"
    return "epic"


def _length_bucket_label(bucket: str) -> str:
    return {
        "short": "menos de 200 págs.",
        "medium": "200–350 págs.",
        "substantial": "350–550 págs.",
        "epic": "más de 550 págs.",
    }.get(bucket, bucket)


def _era_bucket(year: Optional[int]) -> Optional[str]:
    if not year:
        return None
    if year < 1950:
        return "classic"
    if year < 1990:
        return "mid_century"
    if year < 2015:
        return "modern"
    return "contemporary"


def _parse_series_tag(title: str, series_aliases: Optional[Dict[str, str]] = None) -> Optional[Tuple[str, float]]:
    if not title:
        return None
    m = _SERIES_PAT.search(title) or _SERIES_PAT_ALT.search(title)
    if not m:
        return None
    raw_series = m.group(1).strip()
    try:
        num = float(m.group(2))
    except ValueError:
        return None
    aliases = series_aliases if series_aliases is not None else load_series_aliases()
    key_norm = " ".join(re.sub(r"[^a-záéíóúüñ0-9\s]", " ", raw_series.lower()).split())
    canon = aliases.get(key_norm) or aliases.get(raw_series.lower()) or _norm_text(raw_series)
    return _norm_text(canon), num


def _detect_already_read_tbr_ids(read_books: List[Dict], tbr_books: List[Dict]) -> Set[str]:
    """Identify TBR entries that duplicate a book already marked as read (e.g. another edition/translation)."""
    series_aliases = load_series_aliases()
    read_by_author_titles: Dict[str, Set[str]] = defaultdict(set)
    read_series_nums: Set[Tuple[str, float]] = set()
    read_by_author_series: Dict[str, Set[Tuple[str, float]]] = defaultdict(set)

    for b in read_books:
        auth = _norm_author(b.get("author"))
        if auth:
            for field in ("title", "original_title"):
                tc = _norm_title_core(b.get(field) or "")
                if len(tc) >= 4:
                    read_by_author_titles[auth].add(tc)
        st = _parse_series_tag(b.get("title") or "", series_aliases)
        if st:
            read_series_nums.add(st)
            if auth:
                read_by_author_series[auth].add(st)

    dup_ids: Set[str] = set()
    for b in tbr_books:
        auth = _norm_author(b.get("author"))
        if auth and auth in read_by_author_titles:
            for field in ("title", "original_title"):
                tc = _norm_title_core(b.get(field) or "")
                if len(tc) >= 4 and tc in read_by_author_titles[auth]:
                    dup_ids.add(b["id"])
                    break
        if b["id"] in dup_ids:
            continue
        st = _parse_series_tag(b.get("title") or "", series_aliases)
        if st and auth and st in read_by_author_series.get(auth, set()):
            dup_ids.add(b["id"])
        elif st and st in read_series_nums:
            # Same canonical series + same installment number -> duplicate edition
            dup_ids.add(b["id"])

    return dup_ids


def _format_months(days: Optional[int]) -> str:
    if days is None:
        return "mucho tiempo"
    months = max(1, round(days / 30.4))
    if months >= 24:
        yrs = months // 12
        return f"{yrs} años"
    if months >= 12:
        rem = months - 12
        return "1 año" if rem <= 1 else f"1 año y {rem} m."
    return f"{months} mes" if months == 1 else f"{months} meses"


def build_reader_profile(
    books: List[Dict],
    series_list: Optional[List[Dict]] = None,
    reference_date: Optional[date] = None,
) -> Dict:
    """Build a multi-dimensional reader profile from read history, Goodreads favorites, and current activity."""
    read_books = [b for b in books if b.get("shelf") == "read"]
    tbr_books = [b for b in books if b.get("shelf") == "to-read"]
    currently_reading = [b for b in books if b.get("shelf") == "currently-reading"]
    dnf_books = [b for b in books if b.get("shelf") in ("forgotten", "did-not-finish")]

    dated_reads = []
    for b in read_books:
        d = _parse_iso_date(b.get("date_read"))
        if d:
            dated_reads.append((d, b))
    dated_reads.sort(key=lambda x: (x[0], x[1].get("id") or ""), reverse=True)

    today = reference_date or date.today()
    if dated_reads and dated_reads[0][0] > today and reference_date is None:
        today = dated_reads[0][0]

    # 1. Favorites core (Goodreads 'favoritos' shelf as anchor, fallback to >=4.75 only if none)
    explicit_favs = [b for b in books if is_favorite_book(b) and b.get("shelf") == "read"]
    if explicit_favs:
        fav_source = "goodreads_shelf"
        favorites = explicit_favs
    else:
        fav_source = "top_rated_fallback"
        favorites = sorted(
            [b for b in read_books if (_effective_rating(b) or 0) >= 4.75],
            key=lambda b: (_effective_rating(b) or 0, b.get("highlight_count") or 0),
            reverse=True,
        )[:10]

    fav_ids = {b["id"] for b in favorites}
    top_rated_extra = [
        b for b in read_books
        if b["id"] not in fav_ids and (_effective_rating(b) or 0) >= 4.5
    ]

    # Global rating stats
    rated_reads = [(b, _effective_rating(b)) for b in read_books if _effective_rating(b) is not None]
    global_mean = (
        sum(r for _, r in rated_reads) / len(rated_reads)
        if rated_reads
        else 3.9
    )

    # Reading speed
    speeds = [b["pages_per_hour"] for b in books if b.get("pages_per_hour")]
    avg_pph = round(sum(speeds) / len(speeds), 1) if speeds else None

    # 2. Favorite DNA extraction
    fav_genre_weights = Counter()
    fav_mood_counts = Counter()
    fav_country_weights = Counter()
    fav_era_weights = Counter()
    fav_authors: Dict[str, List[str]] = defaultdict(list)
    fav_pages = []

    def _accumulate_fav(b: Dict, weight: float, is_explicit: bool):
        pg = b.get("primary_genre")
        if pg:
            fav_genre_weights[pg] += weight
        for g in (b.get("genres") or []):
            if g and g != pg:
                fav_genre_weights[g] += weight * 0.42
        for m in (b.get("hc_moods") or []):
            fav_mood_counts[m] += weight
        if b.get("author_country"):
            fav_country_weights[b["author_country"]] += weight
        eb = _era_bucket(b.get("original_pub_year"))
        if eb:
            fav_era_weights[eb] += weight
        if is_explicit:
            auth = _norm_author(b.get("author"))
            if auth:
                fav_authors[auth].append(b["title"])
            if b.get("pages"):
                fav_pages.append(b["pages"])

    for b in favorites:
        _accumulate_fav(b, 1.0, True)
    for b in top_rated_extra:
        _accumulate_fav(b, 0.28, False)

    # Normalize favorite genre & mood weights
    max_fg = max(fav_genre_weights.values()) if fav_genre_weights else 1.0
    fav_genre_norm = {g: round(v / max_fg, 3) for g, v in fav_genre_weights.items()}

    # Mood affinity: combines explicit favorites (heavy) + high vs low rated read books (lift)
    mood_pos = Counter()
    mood_neg = Counter()
    mood_total = Counter()
    for b in read_books:
        r = _effective_rating(b)
        moods = b.get("hc_moods") or []
        if not moods:
            continue
        is_fav = b["id"] in fav_ids
        for m in moods:
            mood_total[m] += 1
            if is_fav:
                mood_pos[m] += 3.2
            elif r is not None and r >= 4.25:
                mood_pos[m] += 1.25
            elif r is not None and r >= 3.75:
                mood_pos[m] += 0.35
            elif r is not None and r <= 3.0:
                mood_neg[m] += 1.35

    mood_affinity: Dict[str, float] = {}
    for m, tot in mood_total.items():
        # Bayesian smoothed balance in [-1, 1]
        pos = mood_pos[m]
        neg = mood_neg[m]
        score = (pos - neg) / (pos + neg + 4.0)
        mood_affinity[m] = round(score, 3)

    # Favorite-only moods for display
    explicit_fav_moods = Counter(m for b in favorites for m in (b.get("hc_moods") or []))
    top_fav_moods = [m for m, _ in explicit_fav_moods.most_common(6)]

    # 3. Genre statistics & recency/drought
    tbr_genre_counts = Counter(b.get("primary_genre") or "Sin clasificar" for b in tbr_books)
    read_genre_books = defaultdict(list)
    for b in read_books:
        read_genre_books[b.get("primary_genre") or "Sin clasificar"].append(b)

    genre_last_date: Dict[str, date] = {}
    genre_books_ago: Dict[str, int] = {}
    for idx, (d, b) in enumerate(dated_reads):
        g = b.get("primary_genre") or "Sin clasificar"
        if g not in genre_last_date:
            genre_last_date[g] = d
            genre_books_ago[g] = idx

    # Recent window (last 10 dated reads)
    recent_window = [b for _, b in dated_reads[:10]]
    recent_weights = [1.0, 0.92, 0.84, 0.76, 0.68, 0.60, 0.52, 0.45, 0.38, 0.32]
    recent_genre_weighted = Counter()
    recent_genre_counts = Counter()
    total_rw = 0.0
    for idx, b in enumerate(recent_window):
        w = recent_weights[idx] if idx < len(recent_weights) else 0.25
        g = b.get("primary_genre") or "Sin clasificar"
        recent_genre_weighted[g] += w
        recent_genre_counts[g] += 1
        total_rw += w

    currently_reading_genres = {b.get("primary_genre") for b in currently_reading if b.get("primary_genre")}
    currently_reading_langs = {(b.get("language") or "es").lower() for b in currently_reading}
    currently_reading_nonfic = any(b.get("is_fiction") == 0 for b in currently_reading)

    total_read_n = max(1, len(read_books))
    genre_stats: Dict[str, Dict] = {}
    all_genres = set(read_genre_books.keys()) | set(tbr_genre_counts.keys())

    for g in all_genres:
        gbooks = read_genre_books.get(g, [])
        grats = [_effective_rating(b) for b in gbooks if _effective_rating(b) is not None]
        avg_r = round(sum(grats) / len(grats), 2) if grats else None
        # Empirical Bayes shrinkage toward global_mean (m=3)
        m_prior = 3.0
        bayes_r = round((sum(grats) + m_prior * global_mean) / (len(grats) + m_prior), 3) if grats else round(global_mean, 3)
        densities = [b["highlight_density"] for b in gbooks if (b.get("highlight_count") or 0) > 0 and b.get("highlight_density")]
        avg_dens = round(sum(densities) / len(densities), 2) if densities else 0.0
        fav_cnt = sum(1 for b in favorites if b.get("primary_genre") == g)
        last_dt = genre_last_date.get(g)
        days_since = (today - last_dt).days if last_dt else None
        books_ago = genre_books_ago.get(g)

        hist_share = len(gbooks) / total_read_n
        rec_share = (recent_genre_weighted.get(g, 0.0) / total_rw) if total_rw > 0 else 0.0
        rec_cnt = recent_genre_counts.get(g, 0)

        # Saturation score (0..1)
        sat = 0.0
        if rec_cnt >= 2:
            # High absolute recent dominance OR strong spike over baseline
            abs_sat = max(0.0, (rec_share - 0.16) / 0.30)
            rel_sat = max(0.0, (rec_share / max(0.06, hist_share) - 1.25) / 1.5) if rec_cnt >= 2 else 0.0
            # Immediate back-to-back repetition boost
            last_3_cnt = sum(1 for b in recent_window[:3] if (b.get("primary_genre") or "Sin clasificar") == g)
            streak_sat = 0.45 if last_3_cnt >= 2 else (0.18 if recent_window and recent_window[0].get("primary_genre") == g else 0.0)
            sat = min(1.0, max(abs_sat, rel_sat * 0.75) + streak_sat)
        elif recent_window and recent_window[0].get("primary_genre") == g:
            sat = 0.22

        # Drought score (0..1) — only meaningful if user has affinity with this genre and hasn't read it recently
        drought = 0.0
        has_interest = (len(gbooks) >= 3 or fav_cnt >= 1) and (bayes_r >= global_mean - 0.28)
        if has_interest and tbr_genre_counts.get(g, 0) > 0 and g not in currently_reading_genres:
            if days_since is not None and days_since >= 105:
                time_factor = min(1.0, (days_since - 90) / 360.0)
                love_factor = min(1.25, 0.65 + 0.12 * min(5, len(gbooks)) + 0.25 * min(2, fav_cnt) + max(0.0, bayes_r - global_mean))
                drought = min(1.0, time_factor * love_factor)
            elif books_ago is not None and books_ago >= 14:
                drought = min(0.75, (books_ago - 10) / 25.0)

        genre_stats[g] = {
            "genre": g,
            "read_count": len(gbooks),
            "tbr_count": tbr_genre_counts.get(g, 0),
            "avg_rating": avg_r,
            "bayes_rating": bayes_r,
            "avg_density": avg_dens,
            "fav_count": fav_cnt,
            "last_read": last_dt.isoformat() if last_dt else None,
            "days_since_last": days_since,
            "books_since_last": books_ago,
            "recent_count_10": rec_cnt,
            "recent_share": round(rec_share, 3),
            "historical_share": round(hist_share, 3),
            "saturation": round(sat, 3),
            "drought": round(drought, 3),
        }

    # 4. Author stats (read ratings, favorites, DNF, recent cooldown)
    author_stats: Dict[str, Dict] = {}
    author_reads = defaultdict(list)
    author_dnfs = Counter()
    for b in read_books:
        a = _norm_author(b.get("author"))
        if a:
            author_reads[a].append(b)
    for b in dnf_books:
        a = _norm_author(b.get("author"))
        if a:
            author_dnfs[a] += 1

    recent_author_pos: Dict[str, int] = {}
    for idx, (_, b) in enumerate(dated_reads[:8]):
        a = _norm_author(b.get("author"))
        if a and a not in recent_author_pos:
            recent_author_pos[a] = idx

    for a in set(author_reads.keys()) | set(author_dnfs.keys()) | set(fav_authors.keys()):
        abooks = author_reads.get(a, [])
        arats = [_effective_rating(b) for b in abooks if _effective_rating(b) is not None]
        avg_r = round(sum(arats) / len(arats), 2) if arats else None
        max_r = max(arats) if arats else None
        author_stats[a] = {
            "read_count": len(abooks),
            "avg_rating": avg_r,
            "max_rating": max_r,
            "dnf_count": author_dnfs.get(a, 0),
            "is_favorite": a in fav_authors,
            "favorite_titles": fav_authors.get(a, []),
            "recent_pos": recent_author_pos.get(a),
        }

    # 5. Empirical length, era, country, fiction, language preferences
    def _bayes_bucket_affinity(items_by_bucket: Dict[str, List[float]], prior_m: float = 5.0) -> Dict[str, Dict]:
        out = {}
        for k, vals in items_by_bucket.items():
            if not vals:
                continue
            avg_v = sum(vals) / len(vals)
            bayes_v = (sum(vals) + prior_m * global_mean) / (len(vals) + prior_m)
            out[k] = {
                "count": len(vals),
                "avg": round(avg_v, 2),
                "delta": round(bayes_v - global_mean, 3),
            }
        return out

    len_buckets = defaultdict(list)
    era_buckets = defaultdict(list)
    country_buckets = defaultdict(list)
    for b, r in rated_reads:
        lb = _length_bucket(b.get("pages"))
        if lb:
            len_buckets[lb].append(r)
        eb = _era_bucket(b.get("original_pub_year"))
        if eb:
            era_buckets[eb].append(r)
        ctry = b.get("author_country")
        if ctry:
            country_buckets[ctry].append(r)

    length_affinity = _bayes_bucket_affinity(len_buckets, prior_m=6.0)
    era_affinity = _bayes_bucket_affinity(era_buckets, prior_m=6.0)
    country_affinity = _bayes_bucket_affinity(country_buckets, prior_m=4.0)

    # Fiction vs Non-fiction rhythm
    fic_known = [b for b in read_books if b.get("is_fiction") is not None]
    fiction_ratio = (
        sum(1 for b in fic_known if b.get("is_fiction") == 1) / len(fic_known)
        if fic_known
        else 0.85
    )
    consec_fiction = 0
    consec_nonfiction = 0
    for _, b in dated_reads:
        if b.get("is_fiction") == 1:
            if consec_nonfiction > 0:
                break
            consec_fiction += 1
        elif b.get("is_fiction") == 0:
            if consec_fiction > 0:
                break
            consec_nonfiction += 1
        else:
            break

    # Recent length & rating momentum
    recent_5 = [b for _, b in dated_reads[:5]]
    recent_5_pages = [b["pages"] for b in recent_5 if b.get("pages")]
    recent_avg_pages = round(sum(recent_5_pages) / len(recent_5_pages)) if recent_5_pages else None
    all_read_pages = [b["pages"] for b in read_books if b.get("pages")]
    hist_avg_pages = round(sum(all_read_pages) / len(all_read_pages)) if all_read_pages else 300

    length_momentum = "balanced"
    if len(recent_5_pages) >= 4:
        if recent_avg_pages <= 245 and max(recent_5_pages) <= 330:
            length_momentum = "short_streak"
        elif recent_avg_pages >= 460:
            length_momentum = "heavy_streak"

    recent_5_ratings = [_effective_rating(b) for b in recent_5 if _effective_rating(b) is not None]
    recent_avg_rating = round(sum(recent_5_ratings) / len(recent_5_ratings), 2) if recent_5_ratings else None
    low_recent_count = sum(1 for r in recent_5_ratings if r <= 3.0)
    in_slump = bool(
        recent_avg_rating is not None
        and len(recent_5_ratings) >= 3
        and (recent_avg_rating <= global_mean - 0.35 or low_recent_count >= 2)
    )

    # Language distribution & recent streak
    lang_counts = Counter((b.get("language") or "es").lower() for b in read_books)
    lang_share = {lg: round(cnt / total_read_n, 3) for lg, cnt in lang_counts.items()}
    recent_lang_streak_lang = None
    recent_lang_streak_n = 0
    for _, b in dated_reads[:10]:
        lg = (b.get("language") or "es").lower()
        if recent_lang_streak_lang is None:
            recent_lang_streak_lang = lg
            recent_lang_streak_n = 1
        elif lg == recent_lang_streak_lang:
            recent_lang_streak_n += 1
        else:
            break

    # 6. Series continuations
    if series_list is None:
        series_list = compute_series(books)
    series_next_map: Dict[str, Dict] = {}
    for s in series_list:
        nu = s.get("next_unread")
        if nu and nu.get("shelf") == "to-read" and s.get("read", 0) >= 1:
            series_next_map[nu["id"]] = {
                "series_name": s["name"],
                "num": nu["num"],
                "read": s["read"],
                "total": s["total"],
                "avg_rating": s.get("avg_rating"),
            }

    # 7. TBR external rating baseline (for Bayesian damping)
    tbr_ext_ratings = []
    for b in tbr_books:
        r, _ = _community_rating_and_votes(b)
        if r is not None:
            tbr_ext_ratings.append(r)
    tbr_ext_mean = round(sum(tbr_ext_ratings) / len(tbr_ext_ratings), 3) if tbr_ext_ratings else 3.9

    # 8. Build concise human-readable context insights
    saturated_sorted = sorted(
        [st for st in genre_stats.values() if st["saturation"] >= 0.45 and st["recent_count_10"] >= 2],
        key=lambda x: (-x["saturation"], -x["recent_count_10"]),
    )
    drought_sorted = sorted(
        [st for st in genre_stats.values() if st["drought"] >= 0.30],
        key=lambda x: (-x["drought"], -(x["days_since_last"] or 0)),
    )

    insights = []
    if saturated_sorted:
        top_sat = saturated_sorted[0]
        insights.append({
            "kind": "saturation",
            "title": f"Mucha {top_sat['genre']} últimamente",
            "detail": f"{top_sat['recent_count_10']} de tus últimas {len(recent_window)} lecturas — buen momento para cambiar de aire.",
            "genre": top_sat["genre"],
        })
    if drought_sorted:
        top_dr = drought_sorted[:3]
        names = ", ".join(f"{d['genre']} ({_format_months(d['days_since_last'])})" for d in top_dr)
        insights.append({
            "kind": "drought",
            "title": "Géneros en pausa con libros en tu TBR",
            "detail": f"Hace tiempo que no lees: {names}.",
            "genres": [d["genre"] for d in top_dr],
        })
    if consec_fiction >= 6:
        if currently_reading_nonfic:
            cr_title = next((b["title"] for b in currently_reading if b.get("is_fiction") == 0), "")
            insights.append({
                "kind": "complement",
                "title": f"Equilibrio con tu lectura actual",
                "detail": f"Llevas {consec_fiction} ficciones terminadas seguidas, pero ya estás leyendo no ficción ({cr_title}).",
            })
        else:
            insights.append({
                "kind": "nonfiction_gap",
                "title": f"{consec_fiction} libros seguidos de ficción",
                "detail": "Tu histórico incluye no ficción bien puntuada; un ensayo o divulgación aportaría contraste.",
            })
    if length_momentum == "short_streak":
        best_len = max(length_affinity.items(), key=lambda kv: kv[1]["delta"], default=(None, None))
        extra = ""
        if best_len[0] in ("substantial", "epic") and best_len[1]["delta"] > 0.05:
            extra = f" Además, puntúas más alto los libros de {_length_bucket_label(best_len[0])} ({best_len[1]['avg']})."
        insights.append({
            "kind": "length",
            "title": f"Racha de lecturas breves (media {recent_avg_pages} p.)",
            "detail": f"Tus últimos 5 libros fueron cortos.{extra}",
        })
    elif length_momentum == "heavy_streak":
        insights.append({
            "kind": "length",
            "title": f"Racha de novelas extensas (media {recent_avg_pages} p.)",
            "detail": "Un título más ágil (< 250 págs.) puede servir de respiro.",
        })
    if in_slump:
        insights.append({
            "kind": "slump",
            "title": f"Últimas lecturas algo más flojas ({recent_avg_rating} vs. {round(global_mean, 2)})",
            "detail": "Conviene priorizar apuestas seguras: autores queridos o títulos muy alineados con tus favoritos.",
        })

    return {
        "today": today,
        "favorites": favorites,
        "fav_ids": fav_ids,
        "fav_source": fav_source,
        "fav_genre_norm": fav_genre_norm,
        "fav_mood_counts": dict(explicit_fav_moods),
        "top_fav_moods": top_fav_moods,
        "fav_country_weights": dict(fav_country_weights),
        "fav_era_weights": dict(fav_era_weights),
        "fav_authors": dict(fav_authors),
        "fav_pages_median": sorted(fav_pages)[len(fav_pages) // 2] if fav_pages else hist_avg_pages,
        "global_mean_rating": round(global_mean, 2),
        "avg_pph": avg_pph,
        "mood_affinity": mood_affinity,
        "genre_stats": genre_stats,
        "author_stats": author_stats,
        "length_affinity": length_affinity,
        "era_affinity": era_affinity,
        "country_affinity": country_affinity,
        "fiction_ratio": round(fiction_ratio, 3),
        "consec_fiction": consec_fiction,
        "consec_nonfiction": consec_nonfiction,
        "recent_avg_pages": recent_avg_pages,
        "hist_avg_pages": hist_avg_pages,
        "length_momentum": length_momentum,
        "recent_avg_rating": recent_avg_rating,
        "in_slump": in_slump,
        "lang_share": lang_share,
        "recent_lang_streak": {"lang": recent_lang_streak_lang, "count": recent_lang_streak_n},
        "currently_reading": [
            {
                "id": b["id"],
                "title": b["title"],
                "author": b["author"],
                "primary_genre": b.get("primary_genre"),
                "is_fiction": b.get("is_fiction"),
                "language": (b.get("language") or "es").lower(),
                "pages": b.get("pages"),
            }
            for b in currently_reading
        ],
        "currently_reading_genres": currently_reading_genres,
        "currently_reading_langs": currently_reading_langs,
        "currently_reading_nonfic": currently_reading_nonfic,
        "series_next_map": series_next_map,
        "tbr_ext_mean": tbr_ext_mean,
        "saturated_genres": saturated_sorted[:3],
        "drought_genres": drought_sorted[:4],
        "recent_reads": [
            {
                "id": b["id"],
                "title": b["title"],
                "author": b["author"],
                "primary_genre": b.get("primary_genre"),
                "decimal_rating": _effective_rating(b),
                "date_read": b.get("date_read"),
                "pages": b.get("pages"),
            }
            for b in recent_window[:6]
        ],
        "insights": insights,
    }


def _pairwise_favorite_similarity(candidate: Dict, fav: Dict) -> Tuple[float, List[str]]:
    """Compute interpretable similarity (0..1) between a TBR book and one favorite book."""
    score = 0.0
    traits = []

    c_auth = _norm_author(candidate.get("author"))
    f_auth = _norm_author(fav.get("author"))
    if c_auth and c_auth == f_auth:
        score += 0.55
        traits.append("mismo autor")

    c_pg = candidate.get("primary_genre")
    f_pg = fav.get("primary_genre")
    c_genres = set(candidate.get("genres") or ([] if not c_pg else [c_pg]))
    f_genres = set(fav.get("genres") or ([] if not f_pg else [f_pg]))
    if c_pg and c_pg == f_pg:
        score += 0.28
        traits.append(c_pg)
    elif c_genres and f_genres:
        inter = c_genres & f_genres
        if inter:
            jacc = len(inter) / len(c_genres | f_genres)
            score += 0.22 * jacc + 0.06
            traits.append(sorted(inter)[0])

    c_moods = set(candidate.get("hc_moods") or [])
    f_moods = set(fav.get("hc_moods") or [])
    if c_moods and f_moods:
        shared_m = c_moods & f_moods
        if shared_m:
            # Cosine-like overlap normalized by sqrt sizes
            m_sim = len(shared_m) / math.sqrt(len(c_moods) * len(f_moods))
            score += 0.34 * m_sim
            if len(shared_m) >= 2:
                nice = [MOOD_LABELS_ES.get(m, m) for m in sorted(shared_m)[:2]]
                traits.append(" / ".join(nice))
    elif not f_moods and c_pg and c_pg == f_pg:
        # Compensate slightly when a favorite lacks Hardcover moods (e.g. Spanish-only editions)
        score += 0.08

    if candidate.get("is_fiction") is not None and candidate.get("is_fiction") == fav.get("is_fiction"):
        score += 0.05

    c_ctry = candidate.get("author_country")
    f_ctry = fav.get("author_country")
    if c_ctry and f_ctry and c_ctry == f_ctry:
        score += 0.07

    c_era = _era_bucket(candidate.get("original_pub_year"))
    f_era = _era_bucket(fav.get("original_pub_year"))
    if c_era and f_era and c_era == f_era:
        score += 0.06

    c_pages = candidate.get("pages")
    f_pages = fav.get("pages")
    if c_pages and f_pages:
        ratio = min(c_pages, f_pages) / max(c_pages, f_pages)
        if ratio >= 0.65:
            score += 0.05 * ratio

    return min(1.0, score), traits


def _score_candidate(book: Dict, profile: Dict, mode: str) -> Dict:
    """Compute multi-dimensional score breakdown and human-readable reasons for one TBR book."""
    pg = book.get("primary_genre") or "Sin clasificar"
    g_st = profile["genre_stats"].get(pg, {})
    auth_key = _norm_author(book.get("author"))
    a_st = profile["author_stats"].get(auth_key)
    series_info = profile["series_next_map"].get(book["id"])
    moods = book.get("hc_moods") or []
    genres = book.get("genres") or ([pg] if pg else [])
    pages = book.get("pages")
    lang = (book.get("language") or "es").lower()
    is_fic = book.get("is_fiction")

    reasons: List[Dict] = []  # {"tag": str, "text": str, "weight": float, "kind": str}
    cautions: List[str] = []

    # ------------------------------------------------------------------
    # 1. FAVORITES DNA (0..100)
    # ------------------------------------------------------------------
    anchor_scores = []
    for fav in profile["favorites"]:
        sim, traits = _pairwise_favorite_similarity(book, fav)
        anchor_scores.append((sim, fav, traits))
    anchor_scores.sort(key=lambda x: x[0], reverse=True)

    top_anchors = [
        {
            "id": fav["id"],
            "title": fav["title"],
            "author": fav["author"],
            "similarity": round(sim, 3),
            "traits": traits[:2],
        }
        for sim, fav, traits in anchor_scores[:2]
        if sim >= 0.42
    ]

    # Best anchor + average of top 3 anchors
    best_sim = anchor_scores[0][0] if anchor_scores else 0.0
    top3_sim = (
        sum(s for s, _, _ in anchor_scores[:3]) / min(3, len(anchor_scores))
        if anchor_scores
        else 0.0
    )

    # Mood DNA match against empirical mood_affinity (weighted toward favorites)
    mood_dna_pts = 0.0
    positive_moods = []
    if moods:
        m_vals = [profile["mood_affinity"].get(m, 0.0) for m in moods]
        avg_m = sum(m_vals) / len(m_vals)
        mood_dna_pts = avg_m * 36.0  # approx -15 .. +24
        positive_moods = [
            m for m in moods
            if m in profile["fav_mood_counts"] and profile["mood_affinity"].get(m, 0.0) > 0.12
        ]
    else:
        # Neutral slight dampening when Hardcover moods are missing, not a harsh penalty
        mood_dna_pts = 2.0

    # Genre overlap with favorite genre profile
    fg_norm = profile["fav_genre_norm"]
    genre_dna = fg_norm.get(pg, 0.0)
    sec_dna = max((fg_norm.get(g, 0.0) for g in genres if g != pg), default=0.0)
    genre_dna_pts = (genre_dna * 16.0) + (sec_dna * 7.0)

    fav_dna_raw = 22.0 + (best_sim * 38.0) + (top3_sim * 20.0) + mood_dna_pts + genre_dna_pts
    if a_st and a_st["is_favorite"]:
        fav_dna_raw += 22.0
    favorites_dna = _clamp(fav_dna_raw, 5.0, 100.0)

    if a_st and a_st["is_favorite"]:
        ftitle = a_st["favorite_titles"][0]
        reasons.append({
            "kind": "favorite",
            "tag": "Autor favorito",
            "text": f"Mismo autor que tu favorito «{ftitle}»",
            "weight": 10.0,
        })
    elif top_anchors:
        names = " y ".join(f"«{a['title']}»" for a in top_anchors[:2])
        if positive_moods:
            m_str = ", ".join(MOOD_LABELS_ES.get(m, m) for m in positive_moods[:3])
            txt = f"En la línea de tus favoritos {names} (tono {m_str})"
        else:
            txt = f"Conecta con tus favoritos {names}"
        reasons.append({
            "kind": "favorite",
            "tag": "ADN Favoritos",
            "text": txt,
            "weight": 7.5 + best_sim * 2.0,
        })
    elif len(positive_moods) >= 2:
        m_str = ", ".join(MOOD_LABELS_ES.get(m, m) for m in positive_moods[:3])
        reasons.append({
            "kind": "favorite",
            "tag": "Tono afín",
            "text": f"Comparte el tono de tus libros mejor valorados ({m_str})",
            "weight": 5.0,
        })

    # ------------------------------------------------------------------
    # 2. RECENT BALANCE & MOMENTUM (0..100)
    # ------------------------------------------------------------------
    bal = 52.0
    sat = g_st.get("saturation", 0.0)
    drought = g_st.get("drought", 0.0)
    rec_cnt_10 = g_st.get("recent_count_10", 0)
    days_since = g_st.get("days_since_last")

    if sat >= 0.40:
        pen = sat * 34.0
        bal -= pen
        if rec_cnt_10 >= 3:
            cautions.append(f"Género muy repetido últimamente ({rec_cnt_10} de las últimas 10 lecturas)")
    elif sat >= 0.20:
        bal -= sat * 16.0

    if drought >= 0.25:
        bonus = drought * 34.0
        bal += bonus
        hist_avg = g_st.get("avg_rating")
        avg_bit = f" · tu media {hist_avg}" if hist_avg else ""
        reasons.append({
            "kind": "drought",
            "tag": f"Sin leer hace {_format_months(days_since)}",
            "text": f"Llevas {_format_months(days_since)} sin leer {pg}{avg_bit}",
            "weight": 6.5 + drought * 3.0,
        })
    elif sat == 0.0 and profile["saturated_genres"] and pg not in profile["currently_reading_genres"]:
        top_sat_g = profile["saturated_genres"][0]
        bal += 10.0
        if top_sat_g["recent_count_10"] >= 3:
            reasons.append({
                "kind": "contrast",
                "tag": "Cambio de registro",
                "text": f"Cambia el ritmo tras {top_sat_g['recent_count_10']} lecturas recientes de {top_sat_g['genre']}",
                "weight": 5.2,
            })

    # Currently-reading complementarity
    if pg in profile["currently_reading_genres"]:
        bal -= 20.0
        cautions.append(f"Ya estás leyendo un libro de {pg} ahora mismo")
    elif profile["currently_reading"]:
        cr_nonfic = profile["currently_reading_nonfic"]
        if cr_nonfic and is_fic == 1:
            bal += 7.0
        elif (not cr_nonfic) and is_fic == 0:
            bal += 7.0

    # Fiction vs Non-Fiction streak
    if profile["consec_fiction"] >= 6 and is_fic == 0:
        if profile["currently_reading_nonfic"]:
            bal += 4.0
        else:
            bal += 16.0
            reasons.append({
                "kind": "contrast",
                "tag": "Contraste no ficción",
                "text": f"Rompe tu racha de {profile['consec_fiction']} libros seguidos de ficción",
                "weight": 6.2,
            })
    elif profile["consec_nonfiction"] >= 3 and is_fic == 1:
        bal += 12.0

    # Length contrast with recent streak
    if pages:
        if profile["length_momentum"] == "short_streak" and 300 <= pages <= 600:
            bal += 11.0
            lb = _length_bucket(pages)
            la = profile["length_affinity"].get(lb or "")
            if la and la["delta"] > 0.04:
                reasons.append({
                    "kind": "pace",
                    "tag": "Más inmersivo",
                    "text": f"Salto de profundidad ({pages} p.) tras varias lecturas breves; sueles puntuar alto esta extensión ({la['avg']})",
                    "weight": 4.8,
                })
        elif profile["length_momentum"] == "heavy_streak" and pages <= 240:
            bal += 15.0
            reasons.append({
                "kind": "pace",
                "tag": "Respiro breve",
                "text": f"Lectura ágil ({pages} p.) para descansar tras novelas muy extensas",
                "weight": 5.5,
            })

    # Language streak refresh
    lstreak = profile["recent_lang_streak"]
    if (
        lstreak["count"] >= 5
        and lang != lstreak["lang"]
        and profile["lang_share"].get(lang, 0.0) >= 0.12
        and lang not in profile["currently_reading_langs"]
    ):
        bal += 7.0

    # Author recent cooldown (unless direct series continuation of a liked series)
    if a_st and a_st.get("recent_pos") is not None and a_st["recent_pos"] <= 3:
        is_good_seq = series_info and (series_info.get("avg_rating") or 0) >= 3.8
        if not is_good_seq:
            bal -= 20.0
            cautions.append("Acabas de leer a este autor muy recientemente")

    recent_balance = _clamp(bal, 5.0, 100.0)

    # ------------------------------------------------------------------
    # 3. PERSONAL TASTE (empirical ratings, authors, series, length, era)
    # ------------------------------------------------------------------
    taste = 50.0
    g_delta = (g_st.get("bayes_rating", profile["global_mean_rating"]) - profile["global_mean_rating"])
    taste += g_delta * 22.0

    # Author history
    if a_st:
        if a_st["is_favorite"]:
            taste += 28.0
        elif a_st["dnf_count"] > 0 and (a_st["avg_rating"] or 0) < 3.5:
            taste -= 36.0
            cautions.append("Autor con un libro abandonado previamente")
        elif a_st["avg_rating"] is not None:
            if a_st["avg_rating"] >= 4.25:
                taste += 22.0
                reasons.append({
                    "kind": "author",
                    "tag": f"Autor {a_st['avg_rating']}★",
                    "text": f"Ya te encantó este autor ({a_st['avg_rating']} de media en {a_st['read_count']} lectura{'s' if a_st['read_count'] != 1 else ''})",
                    "weight": 8.4,
                })
            elif a_st["avg_rating"] >= 3.85:
                taste += 11.0
                reasons.append({
                    "kind": "author",
                    "tag": f"Autor {a_st['avg_rating']}★",
                    "text": f"Buen historial con este autor (media {a_st['avg_rating']} en {a_st['read_count']} libro{'s' if a_st['read_count'] != 1 else ''})",
                    "weight": 5.8,
                })
            elif a_st["avg_rating"] <= 3.0:
                taste -= 32.0
                cautions.append(f"Tu experiencia previa con este autor fue baja ({a_st['avg_rating']})")

    # Series continuation
    if series_info:
        sr = series_info.get("avg_rating")
        if sr is not None and sr >= 3.8:
            taste += 22.0
            reasons.append({
                "kind": "series",
                "tag": f"Sigue saga #{series_info['num']}",
                "text": f"Siguiente entrega de «{series_info['series_name']}» (media {sr})",
                "weight": 8.6,
            })
        elif sr is not None and sr <= 3.0:
            taste -= 28.0
            cautions.append(f"La entrega anterior de «{series_info['series_name']}» te pareció floja ({sr})")
        else:
            taste += 10.0
            reasons.append({
                "kind": "series",
                "tag": f"Sigue saga #{series_info['num']}",
                "text": f"Continúa la saga «{series_info['series_name']}» ({series_info['read']}/{series_info['total']} leídos)",
                "weight": 6.0,
            })

    # Length empirical affinity
    lb = _length_bucket(pages)
    if lb and lb in profile["length_affinity"]:
        taste += profile["length_affinity"][lb]["delta"] * 18.0

    # Era & country empirical affinity
    eb = _era_bucket(book.get("original_pub_year"))
    if eb and eb in profile["era_affinity"]:
        taste += profile["era_affinity"][eb]["delta"] * 12.0
    ctry = book.get("author_country")
    if ctry and ctry in profile["country_affinity"]:
        taste += profile["country_affinity"][ctry]["delta"] * 10.0

    # Highlight engagement in this genre
    if g_st.get("avg_density", 0.0) >= 2.5:
        taste += 4.0

    personal_taste = _clamp(taste, 5.0, 100.0)

    # ------------------------------------------------------------------
    # 4. QUALITY, AVAILABILITY & TBR VINTAGE
    # ------------------------------------------------------------------
    ext_r, votes = _community_rating_and_votes(book)
    prior_c = profile["tbr_ext_mean"]
    prior_m = 25.0
    if ext_r is not None:
        support = votes or prior_m  # neutral shrinkage when the number of votes is unknown
        damped_r = (support * ext_r + prior_m * prior_c) / (support + prior_m)
    else:
        damped_r = prior_c

    # Map ~3.2..4.5 -> ~20..92
    qual = 55.0 + (damped_r - prior_c) * 70.0
    if ext_r is not None and ext_r >= 4.15 and votes >= 40:
        reasons.append({
            "kind": "quality",
            "tag": f"Consenso {ext_r:.2f}",
            "text": f"Muy bien valorado por la comunidad ({ext_r:.2f} con {votes} votos)",
            "weight": 4.4,
        })

    # Owned / ready locally bonus
    sources = set(book.get("sources") or [])
    shelves = set(book.get("custom_shelves") or [])
    owned_ready = bool(sources & {"kobo", "gpb", "calibre"}) or ("physical-copy" in shelves)
    if owned_ready:
        qual += 10.0
        reasons.append({
            "kind": "ready",
            "tag": "Listo en tu biblioteca",
            "text": "Ya lo tienes disponible en tu dispositivo o colección local",
            "weight": 4.2,
        })

    # TBR waiting time
    added_dt = _parse_iso_date(book.get("date_added"))
    wait_days = max(0, (profile["today"] - added_dt).days) if added_dt else 0
    wait_months = round(wait_days / 30.4, 1)
    # Vintage score 0..100 (saturates smoothly around 36 months)
    tbr_age_score = _clamp((wait_months / 30.0) * 100.0, 0.0, 100.0)
    if wait_months >= 14:
        qual += min(7.0, (wait_months - 12) * 0.35)
        reasons.append({
            "kind": "vintage",
            "tag": f"En cola {_format_months(wait_days)}",
            "text": f"Lleva {_format_months(wait_days)} esperando en tu lista pendiente",
            "weight": 4.0 if mode != "rescue" else 7.8,
        })

    quality_readiness = _clamp(qual, 5.0, 100.0)

    # Quick-read fitness (for quick_read mode)
    if pages:
        if pages <= 220:
            quick_fit = 94.0
        elif pages <= 265:
            quick_fit = 82.0
        elif pages <= 320:
            quick_fit = 62.0
        elif pages <= 400:
            quick_fit = 36.0
        else:
            quick_fit = 12.0
    else:
        quick_fit = 48.0

    # ------------------------------------------------------------------
    # 5. MODE-SPECIFIC WEIGHTED SCORE
    # ------------------------------------------------------------------
    if mode == "change_pace":
        total = (
            0.18 * favorites_dna
            + 0.52 * recent_balance
            + 0.18 * personal_taste
            + 0.12 * quality_readiness
        )
    elif mode == "favorites":
        total = (
            0.56 * favorites_dna
            + 0.10 * recent_balance
            + 0.22 * personal_taste
            + 0.12 * quality_readiness
        )
    elif mode == "safe_bet":
        total = (
            0.26 * favorites_dna
            + 0.10 * recent_balance
            + 0.38 * personal_taste
            + 0.26 * quality_readiness
        )
    elif mode == "rescue":
        total = (
            0.22 * favorites_dna
            + 0.16 * recent_balance
            + 0.18 * personal_taste
            + 0.12 * quality_readiness
            + 0.32 * tbr_age_score
        )
    elif mode == "quick_read":
        total = (
            0.25 * favorites_dna
            + 0.19 * recent_balance
            + 0.20 * personal_taste
            + 0.12 * quality_readiness
            + 0.24 * quick_fit
        )
    else:  # balanced (default)
        if profile["in_slump"]:
            total = (
                0.33 * favorites_dna
                + 0.25 * recent_balance
                + 0.28 * personal_taste
                + 0.14 * quality_readiness
            )
        else:
            total = (
                0.34 * favorites_dna
                + 0.30 * recent_balance
                + 0.24 * personal_taste
                + 0.12 * quality_readiness
            )

    # Hard cap for disliked/DNF authors so they never sneak to the top in any mode
    if a_st and (a_st["dnf_count"] > 0 or (a_st["avg_rating"] is not None and a_st["avg_rating"] <= 2.75)):
        total = min(total, 42.0)

    # Sort reasons by importance (boost mode-relevant kinds slightly)
    mode_boost_kind = {
        "change_pace": {"drought", "contrast", "pace"},
        "favorites": {"favorite"},
        "safe_bet": {"author", "series", "quality", "favorite"},
        "rescue": {"vintage"},
        "quick_read": {"pace"},
    }.get(mode, set())

    reasons.sort(
        key=lambda r: r["weight"] + (2.2 if r["kind"] in mode_boost_kind else 0.0),
        reverse=True,
    )
    if not reasons:
        reasons.append({
            "kind": "taste",
            "tag": pg,
            "text": f"Encaja con tu perfil en {pg}" + (f" (nota comunitaria {ext_r:.2f})" if ext_r else ""),
            "weight": 2.0,
        })

    est_hours = round(pages / profile["avg_pph"], 1) if pages and profile["avg_pph"] else None

    return {
        "book": book,
        "id": book["id"],
        "title": book["title"],
        "author": book["author"],
        "cover_path": book.get("cover_path"),
        "primary_genre": pg,
        "genres": genres,
        "is_fiction": is_fic,
        "language": lang,
        "pages": pages,
        "est_hours": est_hours,
        "original_pub_year": book.get("original_pub_year"),
        "author_country": book.get("author_country"),
        "date_added": book.get("date_added"),
        "wait_months": wait_months,
        "hc_moods": moods,
        "synopsis": book.get("synopsis") or "",
        "average_rating": book.get("average_rating"),
        "hc_rating": book.get("hc_rating"),
        "hc_ratings_count": book.get("hc_ratings_count") or 0,
        "consensus_rating": book.get("consensus_rating"),
        "ext_rating": round(ext_r, 2) if ext_r is not None else None,
        "owned_ready": owned_ready,
        "series_info": series_info,
        "score": round(_clamp(total, 1.0, 99.0), 1),
        "breakdown": {
            "favorites_dna": round(favorites_dna),
            "recent_balance": round(recent_balance),
            "personal_taste": round(personal_taste),
            "quality_readiness": round(quality_readiness),
            "tbr_age": round(tbr_age_score),
            "quick_fit": round(quick_fit),
        },
        "similar_favorites": top_anchors,
        "reasons": reasons[:4],
        "primary_badge": reasons[0]["tag"],
        "cautions": cautions[:2],
    }


def _diversity_rerank(scored: List[Dict], top_k: int = 12) -> List[Dict]:
    """Apply gentle MMR-style diversity re-ranking across top_k so authors & genres don't clump."""
    if len(scored) <= 2:
        return scored
    pool = list(scored)
    selected: List[Dict] = []
    author_counts = Counter()
    genre_counts = Counter()

    limit = min(top_k, len(pool))
    for _ in range(limit):
        best_idx = 0
        best_eff = -1e9
        # Only inspect top 35 remaining candidates for speed and quality preservation
        for idx, item in enumerate(pool[:35]):
            eff = item["score"]
            ak = _norm_author(item["author"])
            g = item["primary_genre"]
            if author_counts[ak] >= 1:
                eff -= 14.0 * author_counts[ak]
            if genre_counts[g] >= 2:
                eff -= 7.5 * (genre_counts[g] - 1)
            elif genre_counts[g] == 1 and len(selected) < 3:
                eff -= 4.0
            if eff > best_eff:
                best_eff = eff
                best_idx = idx
        chosen = pool.pop(best_idx)
        selected.append(chosen)
        author_counts[_norm_author(chosen["author"])] += 1
        genre_counts[chosen["primary_genre"]] += 1

    return selected + pool


def _build_curated_angles(scored_all: List[Dict], hero_id: Optional[str]) -> List[Dict]:
    """Pick 4 distinct thematic spotlight angles from the full candidate pool."""
    used: Set[str] = {hero_id} if hero_id else set()
    used_authors: Set[str] = set()
    if hero_id:
        for x in scored_all:
            if x["id"] == hero_id:
                used_authors.add(_norm_author(x["author"]))
                break
    angles = []

    def _pick_best(key_fn, filter_fn, angle_id: str, label: str, subtitle: str):
        cands = [x for x in scored_all if x["id"] not in used and filter_fn(x)]
        if not cands:
            return
        # Prefer authors not yet shown across hero + earlier angles
        fresh_author_cands = [x for x in cands if _norm_author(x["author"]) not in used_authors]
        pool = fresh_author_cands if fresh_author_cands else cands
        pool.sort(key=key_fn, reverse=True)
        win = pool[0]
        used.add(win["id"])
        used_authors.add(_norm_author(win["author"]))
        angles.append({
            "angle": angle_id,
            "label": label,
            "subtitle": subtitle,
            "item": _slim_rec(win),
        })

    _pick_best(
        key_fn=lambda x: (x["breakdown"]["recent_balance"] * 0.65 + x["score"] * 0.35),
        filter_fn=lambda x: x["breakdown"]["recent_balance"] >= 62 and x["score"] >= 50,
        angle_id="change_pace",
        label="Cambio de aires",
        subtitle="Rompe la inercia de tus últimas lecturas",
    )
    _pick_best(
        key_fn=lambda x: (x["breakdown"]["favorites_dna"] * 0.72 + x["score"] * 0.28),
        filter_fn=lambda x: x["breakdown"]["favorites_dna"] >= 58 and x["score"] >= 50,
        angle_id="favorites_dna",
        label="Cerca de tus favoritos",
        subtitle="Máxima sintonía con tu estantería de favoritos",
    )
    _pick_best(
        key_fn=lambda x: (x["breakdown"]["personal_taste"] * 0.65 + x["score"] * 0.35),
        filter_fn=lambda x: (
            (x["series_info"] is not None and (x["series_info"].get("avg_rating") or 4.0) >= 3.8)
            or any(r["kind"] in ("author", "favorite", "series") for r in x["reasons"])
        ) and x["score"] >= 52,
        angle_id="author_series",
        label="Autor o saga conocida",
        subtitle="Continuación o regreso a una voz que ya te gustó",
    )
    _pick_best(
        key_fn=lambda x: (x["breakdown"]["tbr_age"] * 0.55 + x["score"] * 0.45),
        filter_fn=lambda x: x["wait_months"] >= 6 and x["score"] >= 48,
        angle_id="tbr_rescue",
        label="Rescate del TBR",
        subtitle="Lleva tiempo esperando y encaja contigo",
    )
    return angles


def _slim_rec(item: Dict) -> Dict:
    out = dict(item)
    out.pop("book", None)
    return out


def compute_recommendations(
    books: List[Dict],
    *,
    mode: str = "balanced",
    max_pages: int = 0,
    genre: str = "",
    language: str = "",
    mood: str = "",
    min_rating: float = 0.0,
    min_months: int = 0,
    fiction: str = "",
    sort_by: str = "score",
    exclude_ids: Optional[Set[str]] = None,
    limit: int = 36,
    series_list: Optional[List[Dict]] = None,
    reference_date: Optional[date] = None,
    corpus: Optional[Dict] = None,
    query: str = "",
) -> Dict:
    """Compute genuine, context-aware TBR recommendations with full explainability."""
    if mode not in MODES:
        mode = "balanced"
    exclude_ids = set(exclude_ids or set())

    profile = build_reader_profile(books, series_list=series_list, reference_date=reference_date)
    read_books = [b for b in books if b.get("shelf") == "read"]
    tbr_books = [b for b in books if b.get("shelf") == "to-read"]

    dup_ids = _detect_already_read_tbr_ids(read_books, tbr_books)
    if corpus:
        lib_items = corpus.get("library_items") or corpus["items"]
        dup_ids.update(item["id"] for item in lib_items if item["is_read_duplicate_tbr"])
    tokens = _norm_text(query).split()[:12]

    # Filter TBR candidates
    filtered_tbr = []
    for b in tbr_books:
        if b["id"] in dup_ids or b["id"] in exclude_ids:
            continue
        if tokens:
            text = _norm_text(f'{b["title"]} {b["author"]} {b.get("original_title") or ""}')
            if not all(token in text for token in tokens):
                continue
        if max_pages and not 0 < (b.get("pages") or 0) <= max_pages:
            continue
        if genre and (b.get("primary_genre") or "") != genre:
            continue
        if language and (b.get("language") or "").lower() != language.lower():
            continue
        if mood and mood not in (b.get("hc_moods") or []):
            continue
        if fiction in ("0", "1") and str(b.get("is_fiction")) != fiction:
            continue
        ext_r, _ = _community_rating_and_votes(b)
        if min_rating and (ext_r or 0.0) < min_rating:
            continue
        if min_months:
            dt = _parse_iso_date(b.get("date_added"))
            if not dt or ((profile["today"] - dt).days / 30.4) < min_months:
                continue
        filtered_tbr.append(b)

    scored = [_score_candidate(b, profile, mode) for b in filtered_tbr]

    if corpus:
        tune_queue(scored, profile_for(corpus, include_queue=False), corpus["by_id"], mode)

    # Sort according to requested sort_by
    if sort_by == "favorites_dna":
        scored.sort(key=lambda x: (x["breakdown"]["favorites_dna"], x["score"]), reverse=True)
    elif sort_by == "recent_balance":
        scored.sort(key=lambda x: (x["breakdown"]["recent_balance"], x["score"]), reverse=True)
    elif sort_by == "ext_rating":
        scored.sort(key=lambda x: (x["ext_rating"] or 0.0, x["score"]), reverse=True)
    elif sort_by == "newest":
        scored.sort(key=lambda x: (x["original_pub_year"] or -9999, x["score"]), reverse=True)
    elif sort_by == "oldest":
        scored.sort(key=lambda x: (x["wait_months"], x["score"]), reverse=True)
    elif sort_by == "shortest":
        scored.sort(key=lambda x: (x["pages"] if x["pages"] else 99999, -x["score"]))
    else:
        scored.sort(key=lambda x: (x["score"], x["breakdown"]["favorites_dna"]), reverse=True)
        # Apply diversity re-ranking when browsing broadly (no single-genre filter)
        if not genre:
            scored = _diversity_rerank(scored, top_k=12)

    hero = _slim_rec(scored[0]) if scored else None
    curated_angles = _build_curated_angles(scored, hero["id"] if hero else None) if len(scored) >= 4 else []

    # Prepare clean profile summary for UI
    profile_summary = {
        "favorites_source": profile["fav_source"],
        "favorites_count": len(profile["favorites"]),
        "favorites_books": [
            {
                "id": b["id"],
                "title": b["title"],
                "author": b["author"],
                "primary_genre": b.get("primary_genre"),
                "cover_path": b.get("cover_path"),
                "hc_moods": (b.get("hc_moods") or [])[:3],
            }
            for b in profile["favorites"]
        ],
        "top_favorite_moods": [
            {"mood": m, "label": MOOD_LABELS_ES.get(m, m), "count": profile["fav_mood_counts"].get(m, 0)}
            for m in profile["top_fav_moods"]
        ],
        "top_favorite_genres": [
            {"genre": g, "weight": w}
            for g, w in sorted(profile["fav_genre_norm"].items(), key=lambda kv: -kv[1])[:5]
        ],
        "global_mean_rating": profile["global_mean_rating"],
        "recent_avg_rating": profile["recent_avg_rating"],
        "recent_avg_pages": profile["recent_avg_pages"],
        "avg_pph": profile["avg_pph"],
        "in_slump": profile["in_slump"],
        "currently_reading": profile["currently_reading"],
        "saturated_genres": profile["saturated_genres"],
        "drought_genres": profile["drought_genres"],
        "recent_reads": profile["recent_reads"],
        "insights": profile["insights"],
    }

    return {
        "mode": mode,
        "modes": MODES,
        "scope": "to-read",
        "catalog_total": corpus["stats"]["catalog_total"] if corpus else 0,
        "total_tbr": len(tbr_books),
        "excluded_duplicates": len(dup_ids),
        "total_candidates": len(scored),
        "hero": hero,
        "curated_angles": curated_angles,
        "items": [_slim_rec(x) for x in scored[:max(1, limit)]],
        "profile": profile_summary,
    }
