import csv
import glob
import html
import os
import re
from typing import Dict, List, Optional, Tuple

from utils import LECTURAS_DIR, clean_isbn, parse_human_date


def _parse_export_mmyy(filename: str) -> Tuple[int, int]:
    """Parse MMYY suffix in goodreads_library_export_0126.csv -> (2026, 1)."""
    m = re.search(r"(\d{2})(\d{2})\.csv$", os.path.basename(filename))
    if not m:
        return (0, 0)
    mm, yy = int(m.group(1)), int(m.group(2))
    return (2000 + yy, mm)


def find_latest_goodreads_csv(base_dir: str = LECTURAS_DIR) -> Optional[str]:
    files = glob.glob(os.path.join(base_dir, "goodreads_library_export_*.csv"))
    if not files:
        return None
    files.sort(key=lambda p: (_parse_export_mmyy(p), os.path.getmtime(p)))
    return files[-1]


def _load_fallback_average_ratings(base_dir: str, exclude_path: Optional[str] = None) -> Dict[str, float]:
    """Load Average Rating by Goodreads Book Id from older CSV exports (newest wins)."""
    files = glob.glob(os.path.join(base_dir, "goodreads_library_export_*.csv"))
    files.sort(key=lambda p: (_parse_export_mmyy(p), os.path.getmtime(p)))
    exclude_abs = os.path.abspath(exclude_path) if exclude_path else None
    fallback: Dict[str, float] = {}
    for fp in files:
        if exclude_abs and os.path.abspath(fp) == exclude_abs:
            continue
        try:
            with open(fp, "r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                if not reader.fieldnames or "Average Rating" not in reader.fieldnames:
                    continue
                for row in reader:
                    gid = (row.get("Book Id") or "").strip()
                    raw_avg = (row.get("Average Rating") or "").strip().replace(",", ".")
                    if not gid or not raw_avg:
                        continue
                    try:
                        val = float(raw_avg)
                    except ValueError:
                        continue
                    if 0.0 < val <= 5.0:
                        fallback[gid] = round(val, 2)
        except Exception:
            continue
    return fallback


def clean_review_html(raw: str) -> str:
    if not raw:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", raw, flags=re.IGNORECASE)
    text = re.sub(r"</p>\s*<p[^>]*>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    # Remove zero-width spaces and normalize line breaks
    text = text.replace("\u200b", "").replace("\r\n", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_decimal_rating(review: str, official_rating: int) -> Optional[float]:
    """
    Extract user's nuanced decimal rating from review text, e.g. '(3.5/5)', '(~4.5/5)',
    while respecting later revision notes (e.g. 'Revisión de final de año 2025: lo bajo a 4').
    """
    if not review:
        return float(official_rating) if official_rating > 0 else None

    # Check if there is a later revision block ("---" or "Revisión" / "Actualización")
    parts = re.split(r"\n\s*---+\s*\n", review)
    if len(parts) > 1:
        tail = parts[-1]
        # If the revision explicitly mentions changing/lowering/raising rating, prefer official_rating unless explicit X/5 in tail
        m_tail = re.search(r"(?:lo\s+(?:bajo|subo|dejo)\s+a|se\s+queda\s+(?:en|como))\s+(?:un\s+)?(\d+(?:[.,]\d+)?)", tail, re.IGNORECASE)
        if m_tail:
            val = float(m_tail.group(1).replace(",", "."))
            if 0.5 <= val <= 5.0:
                return val
        # If the revision says "no se puede quedar como un 3/5", official_rating reflects the updated rating
        if re.search(r"revisi[oó]n|actualizaci[oó]n", tail, re.IGNORECASE):
            return float(official_rating) if official_rating > 0 else None

    # Look at the start of the review first: "(3.5/5)", "(~4.5/5)", "4.5/5"
    head = review[:120]
    m = re.search(r"\(?\s*~?\s*(\d+(?:[.,]\d+)?)\s*/\s*5\s*\)?", head)
    if m:
        val = float(m.group(1).replace(",", "."))
        if 0.5 <= val <= 5.0:
            # Sanity check: decimal rating should be within ~1.0 of official rating (if rated)
            if official_rating == 0 or abs(val - official_rating) <= 1.0:
                return val

    return float(official_rating) if official_rating > 0 else None


def normalize_shelf_name(s: str) -> str:
    s = s.strip()
    if s == "nerd-x1f913":
        return "nerd"
    return s


def infer_initial_language(title: str, publisher: str, *, fallback="es") -> Optional[str]:
    t = (title or "").lower()
    p = (publisher or "").lower()
    # Catalan cues
    if re.search(r"\b(canto jo|muntanya|conegut|els homes|amb|perquè|d'un)\b", t):
        return "ca"
    # Spanish cues (accents, ñ, Spanish articles/prepositions, Spanish publishers)
    if re.search(r"[áéíóúñ¿¡]", t):
        return "es"
    if re.search(r"\b(el|la|los|las|un|una|del|sobre|entre|hacia|desde|para|contra|mi|mis)\b", t):
        return "es"
    es_pubs = [
        "anagrama", "impedimenta", "blackie", "alamut", "nova", "destino", "austral",
        "tusquets", "siruela", "planeta", "alianza", "catedra", "herder", "ariel",
        "debates", "seix barral", "reservoir", "pluton", "eneida", "emecé", "emece",
        "punto de lectura", "alfaguara", "minotauro", "valdemar", "akal", "trotta",
        "paidós", "paidos", "critica", "crítica", "salamandra", "debolsillo", "b de bolsillo",
        "penguin", "lumen", "acantilado", "editorial", "ediciones", "epublibre"
    ]
    if any(ep in p for ep in es_pubs):
        return "es"
    # English cues
    if re.search(r"\b(the|of|and|in|to|for|with|from|that|this|there|is|no|boys|world|death|dark|house)\b", t):
        return "en"
    return fallback


def bounded_number(raw, *, minimum=0, maximum=5):
    try:
        value = float(str(raw).strip().replace(",", "."))
    except (TypeError, ValueError, OverflowError):
        return None
    return value if minimum <= value <= maximum else None


def parse_goodreads_row(row: Dict, fallback_avg=None, *, assume_defaults=True) -> Dict:
    """Parse a single export row. No filesystem access, shared by web and pipeline."""
    gr_id = (row.get("Book Id") or "").strip()
    title = (row.get("Title") or "").strip()
    author = re.sub(r"\s+", " ", (row.get("Author") or "").strip())
    stars = bounded_number(row.get("My Rating")) or 0
    my_rating = int(round(stars))
    avg = bounded_number(row.get("Average Rating")) or fallback_avg
    avg_rating = round(avg, 2) if avg else None
    pages = int(bounded_number(row.get("Number of Pages"), maximum=1000000) or 0) or None
    year_pub = int(bounded_number(row.get("Year Published"), minimum=-9999, maximum=9999) or 0) or None
    orig_pub = int(bounded_number(row.get("Original Publication Year"), minimum=-9999, maximum=9999) or 0) or None
    shelf = (row.get("Exclusive Shelf") or "read").strip() or "read"
    raw_shelves = [normalize_shelf_name(s) for s in (row.get("Bookshelves") or "").split(",") if s.strip()]
    custom_shelves = [s for s in raw_shelves if s not in ("read", "to-read", "currently-reading", "forgotten")]
    review = clean_review_html(row.get("My Review") or "")
    private_notes = clean_review_html(row.get("Private Notes") or "")
    dec_rating = stars if stars % 1 else extract_decimal_rating(review, my_rating)
    rating_delta = round(dec_rating - avg_rating, 2) if dec_rating and avg_rating else None
    binding = (row.get("Binding") or "").strip()
    publisher = (row.get("Publisher") or "").strip()
    platform = "Digital" if any(k in binding.lower() for k in ("kindle", "ebook", "e-book")) else "Físico"

    if not assume_defaults:
        if not binding:
            platform = None
        elif "audio" in binding.lower():
            platform = "Audiolibro"

    return {
        "id": f"goodreads:{gr_id}",
        "goodreads_id": gr_id,
        "title": title,
        "original_title": None,
        "author": author,
        "additional_authors": (row.get("Additional Authors") or "").strip(),
        "author_country": None,
        "author_country_code": None,
        "author_gender": None,
        "language": infer_initial_language(title, publisher, fallback="es" if assume_defaults else None),
        "isbn": clean_isbn(row.get("ISBN") or ""),
        "isbn13": clean_isbn(row.get("ISBN13") or ""),
        "publisher": publisher,
        "binding": binding,
        "platform": platform,
        "shelf": shelf,
        "custom_shelves": sorted(set(custom_shelves)),
        "my_rating": my_rating,
        "decimal_rating": dec_rating,
        "average_rating": avg_rating,
        "rating_delta": rating_delta,
        "pages": pages,
        "year_published": year_pub,
        "original_pub_year": orig_pub or year_pub,
        "date_read": parse_human_date(row.get("Date Read") or ""),
        "date_added": parse_human_date(row.get("Date Added") or ""),
        "date_started": "",
        "read_count": int(bounded_number(row.get("Read Count"), maximum=1000000) or 0),
        "my_review": review,
        "private_notes": private_notes,
        "synopsis": "",
        "primary_genre": None,
        "genres": [],
        "is_fiction": None,
        "cover_path": None,
        "kobo_percent_read": None,
        "reading_seconds": 0,
        "pages_per_hour": None,
        "sources": ["goodreads"],
        "raw_tags": list(custom_shelves),
        "highlights": [],
    }


def ingest_goodreads(base_dir: str = LECTURAS_DIR) -> Tuple[List[Dict], str]:
    latest_csv = find_latest_goodreads_csv(base_dir)
    if not latest_csv:
        raise FileNotFoundError(f"No se encontró goodreads_library_export_*.csv en {base_dir}")

    fallback = _load_fallback_average_ratings(base_dir, exclude_path=latest_csv)
    books: List[Dict] = []
    with open(latest_csv, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            gr_id = (row.get("Book Id") or "").strip()
            if gr_id and (row.get("Title") or "").strip():
                books.append(parse_goodreads_row(row, fallback.get(gr_id)))
    return books, latest_csv
