import concurrent.futures
import json
import os
import re
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

from utils import (
    ASSETS_COVERS_DIR,
    CACHE_DIR,
    CONFIG_DIR,
    author_last_name,
    clean_isbn,
    load_json,
    norm_text,
    norm_title_core,
    save_json,
    slugify_filename,
)

HARDCOVER_URL = "https://api.hardcover.app/v1/graphql"
HEADERS = {"User-Agent": "MiLibroteca/1.0 (personal-reading-analytics)"}

HC_STATUS_MAP = {
    1: "to-read",
    2: "currently-reading",
    3: "read",
    4: "paused",
    5: "forgotten",
}


def get_hardcover_token() -> Optional[str]:
    env_tok = os.environ.get("HARDCOVER_TOKEN", "").strip()
    if env_tok:
        return env_tok
    sec = load_json(os.path.join(CONFIG_DIR, "secrets.json"), {})
    tok = (sec.get("hardcover_token") or "").strip()
    return tok or None


def hc_graphql(query: str, variables: Optional[Dict] = None, token: Optional[str] = None, timeout: int = 20) -> Optional[Dict]:
    tok = token or get_hardcover_token()
    if not tok:
        return None
    body = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    req = urllib.request.Request(
        HARDCOVER_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {tok}",
            "User-Agent": "MiLibroteca/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    return None


def _extract_hc_moods(cached_tags) -> List[str]:
    if not isinstance(cached_tags, dict):
        return []
    moods = cached_tags.get("Mood") or []
    if not isinstance(moods, list):
        return []
    out = []
    for m in moods:
        if isinstance(m, dict) and m.get("tag"):
            tag = m["tag"].strip().lower()
            if tag and tag not in out:
                out.append(tag)
        if len(out) >= 6:
            break
    return out


def _extract_hc_genres(cached_tags) -> List[Tuple[str, int]]:
    if not isinstance(cached_tags, dict):
        return []
    genres = cached_tags.get("Genre") or []
    if not isinstance(genres, list):
        return []
    out = []
    for g in genres:
        if isinstance(g, dict) and g.get("tag"):
            tag = re.sub(r'[\[\]"]', "", str(g["tag"])).strip()
            cnt = int(g.get("count") or 1)
            if tag and len(tag) <= 45:
                out.append((tag, cnt))
    out.sort(key=lambda x: -x[1])
    return out[:8]


def _batch_fetch_hc_book_details(book_ids: List[int], token: str) -> Tuple[Dict[int, List[Tuple[str, int]]], Dict[int, Optional[int]]]:
    genres_out: Dict[int, List[Tuple[str, int]]] = {}
    pages_out: Dict[int, Optional[int]] = {}
    unique = sorted({int(x) for x in book_ids if x})
    query = """
    query($ids: [Int!]) {
      books(where: {id: {_in: $ids}}) {
        id
        pages
        cached_tags
        editions(where: {pages: {_gt: 0}}, limit: 15) {
          pages
          edition_format
        }
      }
    }
    """
    for i in range(0, len(unique), 45):
        chunk = unique[i:i + 45]
        res = hc_graphql(query, {"ids": chunk}, token=token, timeout=20)
        if not res or not res.get("data"):
            continue
        for bk in res["data"].get("books") or []:
            bid = int(bk["id"])
            genres_out[bid] = _extract_hc_genres(bk.get("cached_tags"))
            eds = bk.get("editions") or []
            print_pages = sorted(
                int(e["pages"]) for e in eds
                if e.get("pages") and any(
                    k in (e.get("edition_format") or "").lower()
                    for k in ("hardcover", "paperback", "hardback", "softcover", "mass market", "trade")
                )
            )
            if print_pages:
                pages_out[bid] = print_pages[len(print_pages) // 2]
            elif bk.get("pages") and int(bk["pages"]) > 0:
                pages_out[bid] = int(bk["pages"])
            else:
                pages_out[bid] = None
        time.sleep(0.12)
    return genres_out, pages_out


def fetch_hardcover_my_library(token: Optional[str] = None) -> Tuple[Optional[Dict], List[Dict]]:
    """Fetch @user's full Hardcover library in a single GraphQL request."""
    query = """
    {
      me {
        id
        username
        books_count
        user_books(limit: 1000) {
          id
          rating
          status_id
          review_raw
          updated_at
          book {
            id
            title
            slug
            rating
            ratings_count
            pages
            release_year
            cached_tags
            image { url }
            contributions(limit: 3) { author { name } }
            editions(limit: 10) { isbn_13 isbn_10 }
          }
        }
      }
    }
    """
    res = hc_graphql(query, token=token, timeout=30)
    if not res or not res.get("data") or not res["data"].get("me"):
        return None, []
    me = res["data"]["me"][0]
    profile = {"id": me["id"], "username": me.get("username"), "books_count": me.get("books_count", 0)}
    items = []
    for ub in me.get("user_books") or []:
        bk = ub.get("book") or {}
        if not bk.get("id"):
            continue
        authors = [c["author"]["name"] for c in (bk.get("contributions") or []) if c.get("author") and c["author"].get("name")]
        isbns = []
        for ed in bk.get("editions") or []:
            if ed.get("isbn_13"):
                isbns.append(clean_isbn(ed["isbn_13"]))
            if ed.get("isbn_10"):
                isbns.append(clean_isbn(ed["isbn_10"]))
        items.append({
            "user_book_id": ub["id"],
            "user_rating": ub.get("rating"),
            "user_status": HC_STATUS_MAP.get(ub.get("status_id")),
            "user_status_id": ub.get("status_id"),
            "book_id": bk["id"],
            "title": bk.get("title") or "",
            "slug": bk.get("slug") or "",
            "author": authors[0] if authors else "",
            "rating": round(float(bk["rating"]), 2) if bk.get("rating") else None,
            "ratings_count": int(bk.get("ratings_count") or 0),
            "moods": _extract_hc_moods(bk.get("cached_tags")),
            "cover_url": (bk.get("image") or {}).get("url") or "",
            "isbns": list(set(x for x in isbns if x)),
        })
    return profile, items


def _batch_hc_by_isbns(isbns: List[str], token: str) -> Dict[str, Dict]:
    out: Dict[str, Dict] = {}
    unique = sorted({clean_isbn(x) for x in isbns if len(clean_isbn(x)) == 13})
    query = """
    query($isbns: [String!]) {
      editions(where: {isbn_13: {_in: $isbns}}) {
        isbn_13
        book {
          id
          title
          slug
          rating
          ratings_count
          cached_tags
          image { url }
        }
      }
    }
    """
    for i in range(0, len(unique), 40):
        chunk = unique[i:i + 40]
        res = hc_graphql(query, {"isbns": chunk}, token=token, timeout=20)
        if not res or not res.get("data"):
            continue
        for ed in res["data"].get("editions") or []:
            isbn = clean_isbn(ed.get("isbn_13") or "")
            bk = ed.get("book") or {}
            if not isbn or not bk.get("id"):
                continue
            out[isbn] = {
                "book_id": bk["id"],
                "title": bk.get("title") or "",
                "slug": bk.get("slug") or "",
                "rating": round(float(bk["rating"]), 2) if bk.get("rating") else None,
                "ratings_count": int(bk.get("ratings_count") or 0),
                "moods": _extract_hc_moods(bk.get("cached_tags")),
                "cover_url": (bk.get("image") or {}).get("url") or "",
            }
        time.sleep(0.15)
    return out


def _search_hc_book(title: str, author: str, token: str) -> Optional[Dict]:
    clean_t = re.sub(r"\([^)]*\)", "", title).strip()
    q = f"{clean_t} {author}".strip()
    query = """
    query($q: String!) {
      search(query: $q, query_type: "Book", per_page: 5, page: 1) {
        results
      }
    }
    """
    res = hc_graphql(query, {"q": q}, token=token, timeout=12)
    if not res or not res.get("data"):
        return None
    hits = ((res["data"].get("search") or {}).get("results") or {}).get("hits") or []
    a_last = author_last_name(author)
    best = None
    best_votes = -1
    for h in hits:
        doc = h.get("document") or {}
        if not doc.get("id"):
            continue
        doc_authors = " ".join(doc.get("author_names") or []).lower()
        # Reject study guides/summaries
        if "summary" in (doc.get("title") or "").lower() or "summaries" in doc_authors:
            continue
        if a_last and a_last not in norm_text(doc_authors):
            continue
        votes = int(doc.get("ratings_count") or 0)
        if votes > best_votes:
            best_votes = votes
            best = doc
    if not best:
        return None
    moods = [m.lower() for m in (best.get("moods") or []) if isinstance(m, str)][:6]
    return {
        "book_id": int(best["id"]),
        "title": best.get("title") or "",
        "slug": best.get("slug") or "",
        "rating": round(float(best["rating"]), 2) if best.get("rating") else None,
        "ratings_count": int(best.get("ratings_count") or 0),
        "moods": moods,
        "cover_url": (best.get("image") or {}).get("url") or "",
    }


def _http_get_json(url: str, timeout: int = 10) -> Optional[Dict]:
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status == 200:
                return json.loads(r.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    return None


def _fetch_ol_rating(book: Dict) -> Dict:
    params = {"limit": "2", "fields": "key,title,ratings_average,ratings_count"}
    if book.get("isbn13"):
        params["isbn"] = book["isbn13"]
    else:
        params["title"] = re.sub(r"\([^)]*\)", "", book["title"]).strip()
        params["author"] = book["author"]
    url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(params)
    data = _http_get_json(url, timeout=10)
    if (not data or not data.get("docs")) and "isbn" in params:
        url2 = "https://openlibrary.org/search.json?" + urllib.parse.urlencode({
            "title": re.sub(r"\([^)]*\)", "", book["title"]).strip(),
            "author": book["author"],
            "limit": "2",
            "fields": "key,title,ratings_average,ratings_count",
        })
        data = _http_get_json(url2, timeout=10)
    if not data or not data.get("docs"):
        return {}
    doc = data["docs"][0]
    work_key = doc.get("key") or ""
    avg = doc.get("ratings_average")
    cnt = doc.get("ratings_count") or 0
    if not avg and work_key.startswith("/works/"):
        rdata = _http_get_json(f"https://openlibrary.org{work_key}/ratings.json", timeout=8)
        if rdata and isinstance(rdata.get("summary"), dict):
            avg = rdata["summary"].get("average")
            cnt = rdata["summary"].get("count") or 0
    return {
        "work_key": work_key,
        "rating": round(float(avg), 2) if avg else None,
        "count": int(cnt or 0),
    }


def _fetch_gb_rating(book: Dict) -> Dict:
    queries = []
    if book.get("isbn13"):
        queries.append(f"isbn:{book['isbn13']}")
    clean_t = re.sub(r"\([^)]*\)", "", book["title"]).strip()
    queries.append(f"intitle:{clean_t} inauthor:{book['author']}")
    for q in queries:
        url = "https://www.googleapis.com/books/v1/volumes?maxResults=3&q=" + urllib.parse.quote(q)
        data = _http_get_json(url, timeout=8)
        if not data or not data.get("items"):
            continue
        for item in data["items"]:
            info = item.get("volumeInfo") or {}
            if info.get("averageRating"):
                return {
                    "rating": round(float(info["averageRating"]), 2),
                    "count": int(info.get("ratingsCount") or 0),
                }
    return {}


def enrich_multi_ratings(books: List[Dict], aliases: Dict[str, str], skip_network: bool = False) -> Dict:
    """
    Enrich books with:
      1. Hardcover (@mari0 personal library + community rating, votes, moods, slug)
      2. Open Library community ratings
      3. Google Books community ratings
    All results cached in cache/ratings_cache.json for instant re-runs.
    """
    cache_path = os.path.join(CACHE_DIR, "ratings_cache.json")
    cache = load_json(cache_path, {"hc_profile": None, "hc_my_books": [], "hc_by_key": {}, "ol_by_key": {}, "gb_by_key": {}})
    cache.setdefault("hc_by_key", {})
    cache.setdefault("ol_by_key", {})
    cache.setdefault("gb_by_key", {})

    token = get_hardcover_token()
    stats = {
        "hc_username": None,
        "hc_my_books_count": 0,
        "hc_matched": 0,
        "ol_rated": 0,
        "gb_rated": 0,
    }

    if not skip_network and token:
        print("  [Ratings] Sincronizando tu biblioteca de Hardcover (@mari0)...")
        prof, my_hc = fetch_hardcover_my_library(token)
        if prof:
            cache["hc_profile"] = prof
            cache["hc_my_books"] = my_hc
            save_json(cache_path, cache)

    # Index @mari0's Hardcover user_books for fast matching
    my_hc_list = cache.get("hc_my_books") or []
    hc_profile = cache.get("hc_profile")
    if hc_profile:
        stats["hc_username"] = hc_profile.get("username")
        stats["hc_my_books_count"] = len(my_hc_list)

    hc_by_isbn = {}
    hc_by_title = {}
    for item in my_hc_list:
        for isbn in item.get("isbns") or []:
            hc_by_isbn[isbn] = item
        nt = norm_text(item["title"])
        nc = norm_title_core(item["title"])
        if nt:
            hc_by_title[nt] = item
        if nc and nc not in hc_by_title:
            hc_by_title[nc] = item

    # Match each book to @mari0's Hardcover first
    need_hc_lookup = []
    for b in books:
        hit = None
        if b.get("isbn13") and b["isbn13"] in hc_by_isbn:
            hit = hc_by_isbn[b["isbn13"]]
        elif b.get("isbn") and b["isbn"] in hc_by_isbn:
            hit = hc_by_isbn[b["isbn"]]
        else:
            nt = norm_text(b["title"])
            nc = norm_title_core(b["title"])
            for cand in (nt, nc, aliases.get(nt, ""), aliases.get(nc, "")):
                if cand and cand in hc_by_title:
                    # Verify author match if available
                    cand_item = hc_by_title[cand]
                    if not cand_item.get("author") or author_last_name(cand_item["author"]) == author_last_name(b["author"]):
                        hit = cand_item
                        break
        if hit:
            b["_hc_hit"] = hit
        else:
            ckey = b.get("isbn13") or b["id"]
            if ckey in cache["hc_by_key"]:
                if cache["hc_by_key"][ckey]:
                    b["_hc_hit"] = cache["hc_by_key"][ckey]
            else:
                need_hc_lookup.append((ckey, b))

    # Batch Hardcover ISBN lookup for remaining books
    if not skip_network and token and need_hc_lookup:
        isbn_candidates = [b["isbn13"] for _, b in need_hc_lookup if b.get("isbn13")]
        print(f"  [Ratings] Consultando Hardcover en lote para {len(isbn_candidates)} ISBNs...")
        isbn_hits = _batch_hc_by_isbns(isbn_candidates, token)
        still_need_search = []
        for ckey, b in need_hc_lookup:
            if b.get("isbn13") and b["isbn13"] in isbn_hits:
                cache["hc_by_key"][ckey] = isbn_hits[b["isbn13"]]
                b["_hc_hit"] = isbn_hits[b["isbn13"]]
            else:
                still_need_search.append((ckey, b))

        # Title+author search on Hardcover for read/currently-reading books not matched by ISBN
        search_targets = [(ck, b) for ck, b in still_need_search if b["shelf"] in ("read", "currently-reading")]
        if search_targets:
            print(f"  [Ratings] Buscando {len(search_targets)} libros leídos por título/autor en Hardcover...")

            def _hc_w(pair):
                ck, b = pair
                # Try English alias if available, then original title
                nc = norm_title_core(b["title"])
                alt = aliases.get(nc)
                hit = _search_hc_book(b["title"], b["author"], token)
                if not hit and alt:
                    hit = _search_hc_book(alt, b["author"], token)
                return ck, b, hit

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                for ck, b, hit in ex.map(_hc_w, search_targets):
                    cache["hc_by_key"][ck] = hit or {}
                    if hit:
                        b["_hc_hit"] = hit
        save_json(cache_path, cache)

    # Open Library & Google Books ratings (cached, prioritize read books first)
    if not skip_network:
        need_ol = [(b.get("isbn13") or b["id"], b) for b in books if (b.get("isbn13") or b["id"]) not in cache["ol_by_key"]]
        if need_ol:
            print(f"  [Ratings] Consultando Open Library Ratings para {len(need_ol)} libros...")
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                for ck, res in ex.map(lambda p: (p[0], _fetch_ol_rating(p[1])), need_ol):
                    cache["ol_by_key"][ck] = res
            save_json(cache_path, cache)

        need_gb = [(b.get("isbn13") or b["id"], b) for b in books if (b.get("isbn13") or b["id"]) not in cache["gb_by_key"]]
        if need_gb:
            print(f"  [Ratings] Consultando Google Books Ratings para {len(need_gb)} libros...")
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                for ck, res in ex.map(lambda p: (p[0], _fetch_gb_rating(p[1])), need_gb):
                    cache["gb_by_key"][ck] = res
            save_json(cache_path, cache)

    # Ensure hc_genres & hc_print_pages cached for all matched Hardcover book_ids
    cache.setdefault("hc_genres_by_id", {})
    cache.setdefault("hc_print_pages_by_id", {})
    if not skip_network and token:
        need_ids = []
        for b in books:
            hc = b.get("_hc_hit") or {}
            hcid = hc.get("book_id")
            if hcid and (str(hcid) not in cache["hc_genres_by_id"] or str(hcid) not in cache["hc_print_pages_by_id"]):
                need_ids.append(int(hcid))
        if need_ids:
            print(f"  [Ratings] Obteniendo géneros y páginas impresas de Hardcover en lote para {len(set(need_ids))} libros...")
            fetched_g, fetched_p = _batch_fetch_hc_book_details(need_ids, token)
            for bid_int, glist in fetched_g.items():
                cache["hc_genres_by_id"][str(bid_int)] = glist
            for bid_int, pval in fetched_p.items():
                cache["hc_print_pages_by_id"][str(bid_int)] = pval
            save_json(cache_path, cache)

    # Apply all ratings + moods + hc_genres + canonical print pages for Kindle/eBook editions
    digital_binding_markers = ("kindle", "ebook", "kobo", "play books", "unknown")
    pages_normalized = 0
    for b in books:
        ckey = b.get("isbn13") or b["id"]
        hc = b.pop("_hc_hit", None) or {}
        ol = cache["ol_by_key"].get(ckey) or {}
        gb = cache["gb_by_key"].get(ckey) or {}

        b["hc_book_id"] = hc.get("book_id")
        b["hc_slug"] = hc.get("slug") or None
        b["hc_rating"] = hc.get("rating")
        b["hc_ratings_count"] = hc.get("ratings_count") or 0
        b["hc_user_book_id"] = hc.get("user_book_id")
        b["hc_user_rating"] = hc.get("user_rating")
        b["hc_user_status"] = hc.get("user_status")
        b["hc_moods"] = hc.get("moods") or []
        b["hc_genres"] = cache["hc_genres_by_id"].get(str(b["hc_book_id"]), []) if b["hc_book_id"] else []

        # Replace Kindle/eBook/missing page counts with Hardcover canonical print edition (Hardcover/Paperback)
        bind_low = (b.get("binding") or "").lower().strip()
        is_digital_edition = (not bind_low) or any(m in bind_low for m in digital_binding_markers)
        hc_print_p = cache["hc_print_pages_by_id"].get(str(b["hc_book_id"])) if b["hc_book_id"] else None
        if (is_digital_edition or not b.get("pages")) and hc_print_p and hc_print_p > 0:
            if b.get("pages") != hc_print_p:
                b["pages"] = int(hc_print_p)
                pages_normalized += 1
        elif not b.get("pages") and b.get("highlights"):
            # Last-resort fallback only if neither Goodreads, Hardcover, nor Google Books had pages
            max_pg = max((h["page_number"] for h in b["highlights"] if h.get("page_number")), default=None)
            if max_pg:
                b["pages"] = max_pg

        b["ol_rating"] = ol.get("rating")
        b["ol_ratings_count"] = ol.get("count") or 0

        b["gb_rating"] = gb.get("rating")
        b["gb_ratings_count"] = gb.get("count") or 0

        if b["hc_book_id"]:
            stats["hc_matched"] += 1
        if b["ol_rating"]:
            stats["ol_rated"] += 1
        if b["gb_rating"]:
            stats["gb_rated"] += 1

        # Consensus across external communities (Goodreads, Hardcover, Open Library, Google Books)
        ext = [x for x in (b.get("average_rating"), b["hc_rating"], b["ol_rating"], b["gb_rating"]) if x and x > 0]
        b["consensus_rating"] = round(sum(ext) / len(ext), 2) if ext else None

        # Cover fallback from Hardcover high-res CDN (always reuse local file if already downloaded!)
        if not b.get("cover_path") and hc.get("cover_url"):
            slug = slugify_filename(b["title"], 45)
            bid_clean = re.sub(r"[^a-zA-Z0-9]", "_", b["id"])
            fname = f"hc_{bid_clean}_{slug}.jpg"
            abs_out = os.path.join(ASSETS_COVERS_DIR, fname)
            rel_out = f"assets/covers/{fname}"
            if os.path.exists(abs_out):
                b["cover_path"] = rel_out
            elif not skip_network:
                try:
                    req = urllib.request.Request(hc["cover_url"], headers=HEADERS)
                    with urllib.request.urlopen(req, timeout=10) as r:
                        raw = r.read()
                        if len(raw) > 1500:
                            os.makedirs(ASSETS_COVERS_DIR, exist_ok=True)
                            with open(abs_out, "wb") as f:
                                f.write(raw)
                            b["cover_path"] = rel_out
                except Exception:
                    pass

    stats["pages_normalized_from_digital"] = pages_normalized
    return stats
