import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Set, Tuple

from enrich_ratings import get_hardcover_token, hc_graphql
from utils import (
    APP_ROOT,
    author_last_name,
    clean_isbn,
    norm_text,
    slugify_filename,
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; MiLibroteca/1.0; personal-reading-app)",
    "Accept": "application/json, image/*;q=0.9, */*;q=0.8",
}

# Known generic/placeholder cover hashes (e.g. Google Play Books default gray book icon: 1880 bytes)
KNOWN_PLACEHOLDER_MD5S: Set[str] = {
    "f94dd3c226faecf2cb18602cbf1ba415",
}

MIN_VALID_COVER_BYTES = 2200


def detect_image_ext(data: bytes) -> Optional[str]:
    if not data or len(data) < 12:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    return None


def file_md5(path: str) -> Optional[str]:
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as f:
            return hashlib.md5(f.read()).hexdigest()
    except Exception:
        return None


def is_cover_missing_or_placeholder(cover_path: Optional[str], app_root: str = APP_ROOT) -> bool:
    if not cover_path:
        return True
    full = os.path.join(app_root, cover_path.replace("\\", "/"))
    if not os.path.isfile(full):
        return True
    try:
        size = os.path.getsize(full)
        if size < MIN_VALID_COVER_BYTES:
            return True
        with open(full, "rb") as f:
            data = f.read()
        if not detect_image_ext(data):
            return True
        if hashlib.md5(data).hexdigest() in KNOWN_PLACEHOLDER_MD5S:
            return True
    except Exception:
        return True
    return False


def _http_get_json(url: str, timeout: int = 9) -> Optional[Dict]:
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    return None


def _clean_title_variants(title: str, author: str = "") -> Tuple[str, str]:
    """Return (cleaned_full_title, short_core_title) stripped of series/edition clutter."""
    t = (title or "").strip()
    # Strip leading "By Author Name - "
    t = re.sub(r"^\s*by\s+[^-–—:]{2,50}\s*[-–—]\s*", "", t, flags=re.IGNORECASE)
    # Strip parenthetical edition/series markers like "(Spanish Edition)", "(Saga ..., #1)"
    t = re.sub(r"\([^)]*\)", " ", t)
    t = re.sub(r"\[[^\]]*\]", " ", t)
    t = " ".join(t.split()).strip(" -–—:;,.")
    # Short core title before subtitle separator
    short = re.split(r"\s*[:;|—–]\s*|\s+-\s+|\.\s+", t, maxsplit=1)[0].strip()
    if len(short) < 3:
        short = t
    return t or (title or ""), short or t or (title or "")


def _author_matches(candidate_authors: str, target_author: str) -> bool:
    a_last = author_last_name(target_author)
    if not a_last or len(a_last) < 2:
        return True
    cand_norm = norm_text(candidate_authors)
    if not cand_norm:
        return False
    if a_last in cand_norm:
        return True
    # Also check any significant token of target author (handles Spanish double surnames e.g. Posada Jaramillo)
    tokens = [tok for tok in norm_text(target_author).split() if len(tok) >= 4]
    return any(tok in cand_norm for tok in tokens)


def _title_matches(cand_title: str, target_short: str) -> bool:
    c = norm_text(cand_title)
    t = norm_text(target_short)
    if not c or not t:
        return False
    if t in c or c in t:
        return True
    t_words = [w for w in t.split() if len(w) >= 3]
    if not t_words:
        return True
    hits = sum(1 for w in t_words if w in c)
    return hits >= max(1, (len(t_words) + 1) // 2)


def _candidates_from_hardcover(book: Dict, token: Optional[str]) -> List[Tuple[str, str]]:
    if not token:
        return []
    out: List[Tuple[str, str]] = []
    lang = (book.get("language") or "").lower()
    hc_id = book.get("hc_book_id")

    if hc_id:
        q = """
        query($id: Int!) {
          books_by_pk(id: $id) {
            image { url }
            editions(limit: 12) {
              language { code2 }
              image { url }
            }
          }
        }
        """
        res = hc_graphql(q, {"id": int(hc_id)}, token=token, timeout=10)
        bk = (res or {}).get("data", {}).get("books_by_pk") or {}
        main_url = (bk.get("image") or {}).get("url") or ""
        lang_urls = []
        other_urls = []
        for ed in bk.get("editions") or []:
            u = (ed.get("image") or {}).get("url") or ""
            if not u:
                continue
            code = ((ed.get("language") or {}).get("code2") or "").lower()
            if lang and code == lang:
                lang_urls.append(u)
            else:
                other_urls.append(u)
        if main_url:
            out.append(("Hardcover", main_url))
        for u in lang_urls[:3]:
            out.append(("Hardcover", u))
        for u in other_urls[:2]:
            out.append(("Hardcover", u))
        if out:
            return out

    # Fallback: Hardcover search by clean title + author
    full_t, short_t = _clean_title_variants(book.get("title", ""), book.get("author", ""))
    author = book.get("author") or ""
    q_str = f"{short_t} {author}".strip()
    sq = """
    query($q: String!) {
      search(query: $q, query_type: "Book", per_page: 5, page: 1) {
        results
      }
    }
    """
    res = hc_graphql(sq, {"q": q_str}, token=token, timeout=10)
    hits = (((res or {}).get("data") or {}).get("search") or {}).get("results") or {}
    for h in (hits.get("hits") or []):
        doc = h.get("document") or {}
        doc_title = doc.get("title") or ""
        doc_authors = " ".join(doc.get("author_names") or [])
        if "summary" in doc_title.lower() or "summaries" in doc_authors.lower():
            continue
        if not _author_matches(doc_authors, author):
            continue
        if not _title_matches(doc_title, short_t):
            continue
        u = (doc.get("image") or {}).get("url") or ""
        if u:
            out.append(("Hardcover", u))
    return out


def _candidates_from_itunes(book: Dict) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    full_t, short_t = _clean_title_variants(book.get("title", ""), book.get("author", ""))
    author = book.get("author") or ""
    lang = (book.get("language") or "es").lower()
    countries = ["es", "us"] if lang in ("es", "ca") else ["us", "es"]

    isbn13 = clean_isbn(book.get("isbn13") or "")
    terms = []
    if isbn13:
        terms.append((countries[0], isbn13, True))
    terms.append((countries[0], f"{short_t} {author}".strip(), False))
    if short_t != full_t:
        terms.append((countries[0], f"{full_t} {author}".strip(), False))
    if len(countries) > 1:
        terms.append((countries[1], f"{short_t} {author}".strip(), False))

    seen_q = set()
    for country, term, is_isbn in terms:
        if not term or (country, term) in seen_q:
            continue
        seen_q.add((country, term))
        url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
            "term": term,
            "media": "ebook",
            "country": country,
            "limit": "6",
        })
        data = _http_get_json(url, timeout=8)
        if not data or not data.get("results"):
            continue
        for item in data["results"]:
            art = item.get("artworkUrl100") or item.get("artworkUrl60") or ""
            if not art:
                continue
            cand_title = item.get("trackName") or ""
            cand_author = item.get("artistName") or ""
            if not is_isbn:
                if not _author_matches(cand_author, author):
                    continue
                if not _title_matches(cand_title, short_t):
                    continue
            hi_res = re.sub(r"\d+x\d+bb", "600x600bb", art)
            out.append(("Apple Books", hi_res))
            if len(out) >= 4:
                return out
        if out:
            return out
    return out


def _candidates_from_google_books(book: Dict) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    full_t, short_t = _clean_title_variants(book.get("title", ""), book.get("author", ""))
    author = book.get("author") or ""
    isbn13 = clean_isbn(book.get("isbn13") or "")
    isbn10 = clean_isbn(book.get("isbn") or "")

    queries: List[Tuple[str, bool]] = []
    if isbn13:
        queries.append((f"isbn:{isbn13}", True))
    if isbn10:
        queries.append((f"isbn:{isbn10}", True))
    if short_t and author:
        queries.append((f'intitle:"{short_t}" inauthor:"{author_last_name(author) or author}"', False))
        queries.append((f"{short_t} {author}", False))
    elif short_t:
        queries.append((short_t, False))

    for q, is_isbn in queries:
        url = "https://www.googleapis.com/books/v1/volumes?maxResults=6&q=" + urllib.parse.quote(q)
        data = _http_get_json(url, timeout=8)
        if not data or not data.get("items"):
            continue
        for item in data["items"]:
            info = item.get("volumeInfo") or {}
            img = info.get("imageLinks") or {}
            if not img:
                continue
            cand_title = info.get("title") or ""
            cand_authors = " ".join(info.get("authors") or [])
            if not is_isbn:
                if not _author_matches(cand_authors, author):
                    continue
                if not _title_matches(cand_title, short_t):
                    continue
            for key in ("extraLarge", "large", "medium", "thumbnail", "smallThumbnail"):
                raw_u = img.get(key)
                if not raw_u:
                    continue
                u = raw_u.replace("http://", "https://").replace("&edge=curl", "")
                if key == "thumbnail" and "zoom=1" in u:
                    out.append(("Google Books", u.replace("zoom=1", "zoom=2")))
                out.append(("Google Books", u))
                break
        if len(out) >= 4:
            break
    return out


def _candidates_from_open_library(book: Dict) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    isbn13 = clean_isbn(book.get("isbn13") or "")
    isbn10 = clean_isbn(book.get("isbn") or "")
    if isbn13:
        out.append(("Open Library", f"https://covers.openlibrary.org/b/isbn/{isbn13}-L.jpg?default=false"))
    if isbn10:
        out.append(("Open Library", f"https://covers.openlibrary.org/b/isbn/{isbn10}-L.jpg?default=false"))

    _, short_t = _clean_title_variants(book.get("title", ""), book.get("author", ""))
    author = book.get("author") or ""
    if short_t:
        params = {"title": short_t, "limit": "5", "fields": "title,author_name,cover_i"}
        if author:
            params["author"] = author
        url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(params)
        data = _http_get_json(url, timeout=9)
        for doc in (data or {}).get("docs") or []:
            cid = doc.get("cover_i")
            if not cid:
                continue
            cand_authors = " ".join(doc.get("author_name") or [])
            if author and not _author_matches(cand_authors, author):
                continue
            out.append(("Open Library", f"https://covers.openlibrary.org/b/id/{cid}-L.jpg?default=false"))
            out.append(("Open Library", f"https://covers.openlibrary.org/b/id/{cid}-M.jpg?default=false"))
    return out


def _candidates_from_goodreads(book: Dict) -> List[Tuple[str, str]]:
    gid = (book.get("goodreads_id") or "").strip()
    if not gid or not gid.isdigit():
        return []
    url = f"https://www.goodreads.com/book/show/{gid}"
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
    })
    try:
        with urllib.request.urlopen(req, timeout=9) as resp:
            if resp.status != 200:
                return []
            html = resp.read(120000).decode("utf-8", errors="ignore")
    except Exception:
        return []
    m = re.search(r'property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', html)
    if not m:
        m = re.search(r'content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', html)
    if not m:
        return []
    img_url = m.group(1).strip()
    low = img_url.lower()
    if not img_url.startswith("http") or "nophoto" in low or "gr-assets.com/assets/facebook" in low:
        return []
    return [("Goodreads", img_url)]


def find_cover_candidates(book: Dict, token: Optional[str] = None) -> List[Tuple[str, str]]:
    seen_urls: Set[str] = set()
    candidates: List[Tuple[str, str]] = []

    def add_all(items: List[Tuple[str, str]]):
        for src, u in items:
            u_clean = (u or "").strip()
            if not u_clean or u_clean in seen_urls:
                continue
            seen_urls.add(u_clean)
            candidates.append((src, u_clean))

    add_all(_candidates_from_goodreads(book))
    add_all(_candidates_from_hardcover(book, token))
    add_all(_candidates_from_itunes(book))
    add_all(_candidates_from_google_books(book))
    add_all(_candidates_from_open_library(book))
    return candidates


def download_valid_cover(
    url: str,
    dest_dir: str,
    base_name: str,
    exclude_hashes: Optional[Set[str]] = None,
    timeout: int = 12,
) -> Optional[Tuple[str, str, int]]:
    """
    Download and validate a cover image.
    Returns (abs_path, md5_hex, size_bytes) or None if invalid/placeholder/excluded.
    """
    if not url:
        return None
    url = url.replace("http://", "https://")
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = resp.read()
    except Exception:
        return None

    if not data or len(data) < MIN_VALID_COVER_BYTES:
        return None

    ext = detect_image_ext(data)
    if not ext:
        return None

    digest = hashlib.md5(data).hexdigest()
    if digest in KNOWN_PLACEHOLDER_MD5S:
        return None
    if exclude_hashes and digest in exclude_hashes:
        return None

    os.makedirs(dest_dir, exist_ok=True)
    fname = f"{base_name}.{ext}"
    out_path = os.path.join(dest_dir, fname)
    tmp_path = out_path + ".tmp"
    with open(tmp_path, "wb") as f:
        f.write(data)
    os.replace(tmp_path, out_path)
    return out_path, digest, len(data)


def fetch_cover_for_book(
    book: Dict,
    app_root: str = APP_ROOT,
    token: Optional[str] = None,
    exclude_hashes: Optional[Set[str]] = None,
    skip_urls: Optional[Set[str]] = None,
) -> Dict:
    """
    Automatically find and download a valid cover for a single book.
    Returns dict with ok, cover_path, source, url, md5, size (or error).
    """
    if token is None:
        token = get_hardcover_token()

    dest_dir = os.path.join(app_root, "assets", "covers")
    bid_clean = re.sub(r"[^a-zA-Z0-9]", "_", book.get("id") or "book")
    slug = slugify_filename(book.get("title") or "libro", 45)
    base_name = f"auto_{bid_clean}_{slug}"

    source_fns = [
        lambda: _candidates_from_goodreads(book),
        lambda: _candidates_from_hardcover(book, token),
        lambda: _candidates_from_itunes(book),
        lambda: _candidates_from_google_books(book),
        lambda: _candidates_from_open_library(book),
    ]

    seen_urls: Set[str] = set()
    tried_any = False
    for fn in source_fns:
        try:
            cands = fn()
        except Exception:
            cands = []
        for src, url in cands:
            u_clean = (url or "").strip()
            if not u_clean or u_clean in seen_urls:
                continue
            seen_urls.add(u_clean)
            if skip_urls and u_clean in skip_urls:
                continue
            tried_any = True
            res = download_valid_cover(u_clean, dest_dir, base_name, exclude_hashes=exclude_hashes)
            if res:
                abs_path, digest, size = res
                rel_path = f"assets/covers/{os.path.basename(abs_path)}"
                return {
                    "ok": True,
                    "cover_path": rel_path,
                    "source": src,
                    "url": u_clean,
                    "md5": digest,
                    "size": size,
                }

    if not tried_any:
        return {"ok": False, "error": "No se encontraron portadas candidatas en las fuentes consultadas."}
    return {"ok": False, "error": "No se encontró ninguna portada nueva válida en las fuentes consultadas."}
