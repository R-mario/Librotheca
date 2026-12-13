import html
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from utils import CACHE_DIR, load_json, save_json

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
}

API_HEADERS = {"User-Agent": "MiLibroteca/1.0 (personal-reading-analytics)"}

REVIEWS_CACHE_PATH = os.path.join(CACHE_DIR, "goodreads_reviews_cache.json")
REVIEWS_CACHE_TTL_SECONDS = 7 * 86400
_reviews_cache_lock = threading.Lock()


def clean_html_text(raw: str) -> str:
    """Convert light HTML (br, p, b, i, a) into readable plain text with paragraphs."""
    if not raw or not isinstance(raw, str):
        return ""
    text = raw
    # Normalize line breaks from block / br tags
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|blockquote|h[1-6])>", "\n\n", text)
    text = re.sub(r"(?i)<(p|div|li|blockquote|h[1-6])(?:\s[^>]*)?>", "", text)
    # Strip remaining HTML tags
    text = re.sub(r"<[^>]+>", "", text)
    # Unescape entities (twice in case of double-encoded entities)
    text = html.unescape(html.unescape(text))
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    # Clean trailing spaces on each line and collapse >2 consecutive newlines
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clean_book_title(title: str) -> str:
    return re.sub(r"\s*\([^)]*\)\s*", " ", str(title or "")).strip()


def goodreads_book_url(book: Dict) -> Optional[str]:
    gid = str(book.get("goodreads_id") or "").strip()
    if gid and gid.isdigit():
        return f"https://www.goodreads.com/book/show/{gid}"
    return None


def goodreads_reviews_url(book: Dict) -> str:
    gid = str(book.get("goodreads_id") or "").strip()
    if gid and gid.isdigit():
        return f"https://www.goodreads.com/book/show/{gid}#CommunityReviews"
    title = clean_book_title(book.get("title") or "")
    author = str(book.get("author") or "").strip()
    q = f"{title} {author}".strip() or title or author
    return "https://www.goodreads.com/search?q=" + urllib.parse.quote_plus(q)


def _format_epoch_ms(ms) -> str:
    try:
        val = float(ms)
        if val > 1e11:
            val /= 1000.0
        dt = datetime.fromtimestamp(val, tz=timezone.utc)
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return ""


def parse_goodreads_next_data(html_text: str, goodreads_id: str = "", max_reviews: int = 12) -> Dict:
    """Parse synopsis, community rating, canonical URL and top community reviews from Goodreads HTML."""
    result = {
        "synopsis": "",
        "web_url": f"https://www.goodreads.com/book/show/{goodreads_id}" if goodreads_id else "",
        "reviews": [],
        "average_rating": None,
        "ratings_count": 0,
    }
    if not html_text:
        return result

    m = re.search(
        r'<script\s+id="__NEXT_DATA__"\s+type="application/json">(.*?)</script>',
        html_text,
        re.S,
    )
    if m:
        try:
            nd = json.loads(m.group(1))
            apollo = nd.get("props", {}).get("pageProps", {}).get("apolloState", {}) or {}
        except Exception:
            apollo = {}

        if isinstance(apollo, dict) and apollo:
            # 1. Pick the exact Book object (matching goodreads_id if possible)
            gid_str = str(goodreads_id or "").strip()
            book_candidates = [v for k, v in apollo.items() if k.startswith("Book:") and isinstance(v, dict)]
            best_book = None
            matched_book = None
            for bk in book_candidates:
                web_url = str(bk.get("webUrl") or "")
                legacy_id = str(bk.get("legacyId") or "")
                is_exact = bool(gid_str and (legacy_id == gid_str or f"/show/{gid_str}" in web_url))
                if is_exact and matched_book is None:
                    matched_book = bk
                desc = bk.get("description") or bk.get('description({"stripped":true})') or ""
                if not desc:
                    continue
                if is_exact:
                    best_book = bk
                    break
                if best_book is None:
                    best_book = bk

            if matched_book is None:
                matched_book = best_book or (book_candidates[0] if book_candidates else None)

            if best_book:
                raw_desc = (
                    best_book.get("description")
                    or best_book.get('description({"stripped":true})')
                    or ""
                )
                result["synopsis"] = clean_html_text(str(raw_desc))
                if best_book.get("webUrl"):
                    result["web_url"] = str(best_book["webUrl"])
            elif matched_book and matched_book.get("webUrl"):
                result["web_url"] = str(matched_book["webUrl"])

            # 1b. Extract work-level community rating & ratingsCount for the matched book
            if matched_book:
                work_ref = (matched_book.get("work") or {}).get("__ref") if isinstance(matched_book.get("work"), dict) else None
                work_obj = apollo.get(work_ref, {}) if work_ref else {}
                stats = work_obj.get("stats") if isinstance(work_obj, dict) else None
                if isinstance(stats, dict):
                    try:
                        avg_val = float(stats.get("averageRating") or 0)
                        if 0.0 < avg_val <= 5.0:
                            result["average_rating"] = round(avg_val, 2)
                            result["ratings_count"] = int(stats.get("ratingsCount") or 0)
                    except (TypeError, ValueError):
                        pass

            # 2. Extract community reviews
            parsed_reviews = []
            seen_ids = set()
            for k, v in apollo.items():
                if not k.startswith("Review:") or not isinstance(v, dict):
                    continue
                raw_text = v.get("text") or ""
                clean_txt = clean_html_text(str(raw_text))
                if len(clean_txt) < 12:
                    continue
                rid = str(v.get("id") or k)
                if rid in seen_ids:
                    continue
                seen_ids.add(rid)

                creator_ref = (v.get("creator") or {}).get("__ref") if isinstance(v.get("creator"), dict) else None
                creator = apollo.get(creator_ref, {}) if creator_ref else {}
                author_name = str(creator.get("name") or "Lector de Goodreads").strip()
                rating_raw = v.get("rating")
                try:
                    rating = int(rating_raw) if rating_raw is not None and int(rating_raw) > 0 else None
                except (TypeError, ValueError):
                    rating = None
                try:
                    likes = int(v.get("likeCount") or 0)
                except (TypeError, ValueError):
                    likes = 0

                parsed_reviews.append({
                    "id": rid,
                    "author": author_name,
                    "rating": rating,
                    "date": _format_epoch_ms(v.get("createdAt")),
                    "likes": likes,
                    "spoiler": bool(v.get("spoilerStatus")),
                    "text": clean_txt,
                })

            parsed_reviews.sort(key=lambda r: (-r["likes"], -(r["rating"] or 0), -len(r["text"])))
            result["reviews"] = parsed_reviews[:max_reviews]

    # Fallback rating extraction from JSON-LD aggregateRating
    if result["average_rating"] is None:
        for m_ld in re.finditer(
            r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
            html_text,
            re.S | re.I,
        ):
            try:
                ld_obj = json.loads(m_ld.group(1))
            except Exception:
                continue
            if not isinstance(ld_obj, dict):
                continue
            agg = ld_obj.get("aggregateRating")
            if isinstance(agg, dict):
                try:
                    rval = float(agg.get("ratingValue") or 0)
                    if 0.0 < rval <= 5.0:
                        result["average_rating"] = round(rval, 2)
                        result["ratings_count"] = int(agg.get("ratingCount") or 0)
                        break
                except (TypeError, ValueError):
                    pass

    # Fallback synopsis extraction from JSON-LD or meta tags if __NEXT_DATA__ didn't yield one
    if not result["synopsis"]:
        m_meta = re.search(
            r'<meta\s+(?:name|property)="(?:og:description|description)"\s+content="([^"]+)"',
            html_text,
            re.I,
        )
        if m_meta:
            cand = clean_html_text(m_meta.group(1))
            # Avoid boilerplate "Read X reviews from the world's largest community..."
            if cand and not cand.lower().startswith("read ") and "largest community for readers" not in cand.lower():
                result["synopsis"] = cand

    return result


def fetch_goodreads_page_data(goodreads_id: str, timeout: int = 12, max_reviews: int = 12) -> Optional[Dict]:
    gid = str(goodreads_id or "").strip()
    if not gid or not gid.isdigit():
        return None
    url = f"https://www.goodreads.com/book/show/{gid}"
    req = urllib.request.Request(url, headers=BROWSER_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            raw = resp.read().decode("utf-8", errors="replace")
    except Exception:
        return None
    return parse_goodreads_next_data(raw, goodreads_id=gid, max_reviews=max_reviews)


def get_goodreads_reviews_cached(book: Dict, force_refresh: bool = False) -> Dict:
    """Return cached or freshly fetched Goodreads community reviews + links for a book."""
    gid = str(book.get("goodreads_id") or "").strip()
    has_gid = bool(gid and gid.isdigit())
    reviews_url = goodreads_reviews_url(book)
    book_url = goodreads_book_url(book)

    base = {
        "book_id": book.get("id"),
        "goodreads_id": gid if has_gid else None,
        "has_goodreads_id": has_gid,
        "book_url": book_url,
        "reviews_url": reviews_url,
        "reviews": [],
        "synopsis": "",
        "average_rating": None,
        "ratings_count": 0,
        "cached": False,
        "fetched_at": None,
        "error": None,
    }
    if not has_gid:
        return base

    now = time.time()
    with _reviews_cache_lock:
        cache = load_json(REVIEWS_CACHE_PATH, {})
        if not isinstance(cache, dict):
            cache = {}
        entry = cache.get(gid)
        if (
            not force_refresh
            and isinstance(entry, dict)
            and (now - float(entry.get("ts") or 0)) < REVIEWS_CACHE_TTL_SECONDS
            and (entry.get("reviews") or entry.get("synopsis"))
        ):
            web_url = entry.get("web_url") or book_url
            return {
                **base,
                "book_url": web_url,
                "reviews_url": f"{web_url}#CommunityReviews" if web_url else reviews_url,
                "reviews": entry.get("reviews") or [],
                "synopsis": entry.get("synopsis") or "",
                "average_rating": entry.get("average_rating"),
                "ratings_count": int(entry.get("ratings_count") or 0),
                "cached": True,
                "fetched_at": entry.get("fetched_at"),
            }

    fetched = fetch_goodreads_page_data(gid, timeout=14, max_reviews=12)
    if not fetched:
        base["error"] = "No se pudieron cargar las reseñas desde Goodreads ahora mismo."
        return base

    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    web_url = fetched.get("web_url") or book_url
    reviews = fetched.get("reviews") or []
    synopsis = fetched.get("synopsis") or ""
    average_rating = fetched.get("average_rating")
    ratings_count = int(fetched.get("ratings_count") or 0)

    with _reviews_cache_lock:
        cache = load_json(REVIEWS_CACHE_PATH, {})
        if not isinstance(cache, dict):
            cache = {}
        cache[gid] = {
            "ts": now,
            "fetched_at": fetched_at,
            "web_url": web_url,
            "synopsis": synopsis,
            "average_rating": average_rating,
            "ratings_count": ratings_count,
            "reviews": reviews,
        }
        try:
            save_json(REVIEWS_CACHE_PATH, cache)
        except Exception:
            pass

    return {
        **base,
        "book_url": web_url,
        "reviews_url": f"{web_url}#CommunityReviews" if web_url else reviews_url,
        "reviews": reviews,
        "synopsis": synopsis,
        "average_rating": average_rating,
        "ratings_count": ratings_count,
        "cached": False,
        "fetched_at": fetched_at,
    }


def _http_get_json(url: str, timeout: int = 10) -> Optional[Dict]:
    req = urllib.request.Request(url, headers=API_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    return None


def fetch_hardcover_descriptions_batch(hc_book_ids: List[int], token: Optional[str] = None) -> Dict[int, str]:
    """Fetch book descriptions in batches of 45 from Hardcover GraphQL."""
    from enrich_ratings import get_hardcover_token, hc_graphql

    tok = get_hardcover_token() if token is None else token
    if not tok:
        return {}
    unique = sorted({int(x) for x in hc_book_ids if x})
    if not unique:
        return {}

    query = """
    query($ids: [Int!]) {
      books(where: {id: {_in: $ids}}) {
        id
        description
      }
    }
    """
    out: Dict[int, str] = {}
    for i in range(0, len(unique), 45):
        chunk = unique[i:i + 45]
        res = hc_graphql(query, {"ids": chunk}, token=tok, timeout=20)
        if not res or not res.get("data"):
            continue
        for bk in res["data"].get("books") or []:
            bid = bk.get("id")
            desc = clean_html_text(str(bk.get("description") or ""))
            if bid and desc:
                out[int(bid)] = desc
        if i + 45 < len(unique):
            time.sleep(0.12)
    return out


def fetch_open_library_synopsis(book: Dict, timeout: int = 10) -> str:
    """Fetch work description from Open Library via ISBN or title+author."""
    params = {}
    if book.get("isbn13"):
        params["isbn"] = str(book["isbn13"]).strip()
    elif book.get("isbn"):
        params["isbn"] = str(book["isbn"]).strip()
    else:
        params["title"] = clean_book_title(book.get("title") or "")
        params["author"] = str(book.get("author") or "").strip()
    params["limit"] = "2"
    params["fields"] = "key,title"

    url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(params)
    data = _http_get_json(url, timeout=timeout)
    if (not data or not data.get("docs")) and "isbn" in params:
        url2 = "https://openlibrary.org/search.json?" + urllib.parse.urlencode({
            "title": clean_book_title(book.get("title") or ""),
            "author": str(book.get("author") or "").strip(),
            "limit": "2",
            "fields": "key,title",
        })
        data = _http_get_json(url2, timeout=timeout)
    if not data or not data.get("docs"):
        return ""

    for doc in data["docs"][:2]:
        wkey = doc.get("key")
        if not wkey or not str(wkey).startswith("/works/"):
            continue
        wdata = _http_get_json(f"https://openlibrary.org{wkey}.json", timeout=timeout)
        if not isinstance(wdata, dict):
            continue
        desc = wdata.get("description")
        if isinstance(desc, dict):
            desc = desc.get("value") or ""
        if isinstance(desc, str) and desc.strip():
            # Strip trailing markdown link sections Open Library sometimes appends
            cleaned = re.split(r"\n\s*(?:\(\[source\]|----------)", desc.strip())[0]
            cleaned = clean_html_text(cleaned)
            if len(cleaned) >= 20:
                return cleaned
    return ""


def fetch_google_books_synopsis(book: Dict, timeout: int = 8) -> str:
    """Fetch description from Google Books API (ISBN first, then title+author)."""
    queries = []
    if book.get("isbn13"):
        queries.append(f"isbn:{book['isbn13']}")
    if book.get("isbn"):
        queries.append(f"isbn:{book['isbn']}")
    clean_t = clean_book_title(book.get("title") or "")
    author = str(book.get("author") or "").strip()
    if clean_t:
        queries.append(f"intitle:{clean_t} inauthor:{author}".strip())

    for q in queries:
        url = "https://www.googleapis.com/books/v1/volumes?maxResults=3&q=" + urllib.parse.quote(q)
        data = _http_get_json(url, timeout=timeout)
        if not data or not data.get("items"):
            continue
        for item in data["items"]:
            desc = (item.get("volumeInfo") or {}).get("description") or ""
            cleaned = clean_html_text(str(desc))
            if len(cleaned) >= 20:
                return cleaned
    return ""


def fetch_synopsis_for_book(book: Dict, hc_token: Optional[str] = None) -> Tuple[str, str]:
    """Fetch the best available synopsis for a single book across Goodreads, Hardcover, OL, GB."""
    # 1. Goodreads first (matches the user's exact edition & language!)
    gid = str(book.get("goodreads_id") or "").strip()
    if gid and gid.isdigit():
        gr = get_goodreads_reviews_cached(book)
        if gr.get("synopsis") and len(gr["synopsis"]) >= 20:
            return gr["synopsis"], "goodreads"

    # 2. Hardcover (structured API description)
    hc_id = book.get("hc_book_id")
    if hc_id:
        descs = fetch_hardcover_descriptions_batch([int(hc_id)], token=hc_token)
        if int(hc_id) in descs and len(descs[int(hc_id)]) >= 20:
            return descs[int(hc_id)], "hardcover"

    # 3. Open Library work description
    ol_desc = fetch_open_library_synopsis(book)
    if ol_desc:
        return ol_desc, "open_library"

    # 4. Google Books fallback
    gb_desc = fetch_google_books_synopsis(book)
    if gb_desc:
        return gb_desc, "google_books"

    return "", ""
