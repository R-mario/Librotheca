"""Public BookDive metadata. Nothing from a reader is written to the shared index."""
import gzip
import json
import re
import threading
import unicodedata
from collections import defaultdict
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[1] / "catalog" / "books.json.gz"
_index = None
_lock = threading.Lock()


def plain(value):
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join(re.sub(r"[^\w]+", " ", "".join(c for c in text if not unicodedata.combining(c))).split())


def title_forms(title):
    title = re.sub(r"\s*\([^()]*\)\s*$", "", title or "")
    full = plain(title)
    if full:
        yield full
        without_article = re.sub(r"^(?:el|la|los|las|un|una|the|an?|les?) ", "", full)
        if without_article != full and len(without_article) >= 8:
            yield without_article
        # Goodreads often adds the series or a long subtitle to the title.
        short = plain(re.split(r"[:;|—–]", title, maxsplit=1)[0])
        if short != full and len(short) >= 5:
            yield short


def _author_matches(author, candidate):
    # Keep initials when matching. A shared surname alone would confuse e.g.
    # Frank Herbert's original novel with Brian Herbert's graphic adaptation.
    parts = plain(author).replace("y", "i").split()
    names = plain(candidate).replace("y", "i").split()
    if not names or not parts:
        return False
    if sorted(parts) == sorted(names):
        return True
    if len(parts) == 1 or len(names) == 1:
        return parts[-1] == names[-1]
    return (parts[-1] == names[-1] and parts[0][0] == names[0][0]) or (
        parts[0] == names[-1] and parts[-1][0] == names[0][0])


class Index:
    def __init__(self, path):
        self.items = {}
        self.isbn = {}
        self.goodreads = {}
        self.titles = defaultdict(list)
        if not path.is_file():
            return
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            for book in json.load(stream):
                key = book["key"]
                cid = f"cat:seed:{key}"
                if book.get("isbn13"):
                    self.isbn[str(book["isbn13"])] = cid
                for isbn in book.get("other_isbns", ()):
                    self.isbn[str(isbn)] = cid
                if book.get("goodreads_id"):
                    self.goodreads[str(book["goodreads_id"])] = cid
                for gr_id in book.get("other_gr_ids", ()):
                    self.goodreads[str(gr_id)] = cid
                names = (book["title"], book.get("edition"), book.get("original_title"), *book.get("other_titles", ()))
                aliases = tuple(dict.fromkeys(t for name in names for t in title_forms(name)))
                for alias in aliases:
                    self.titles[alias].append(cid)
                book["aliases"] = aliases
                book["search_title"] = aliases[0] if aliases else plain(book["title"])
                book["search_author"] = plain(book["author"])
                book["search_text"] = " ".join(aliases + (
                    book["search_author"], str(book.get("original_pub_year") or book.get("year_published") or ""),
                    str(book.get("isbn13") or ""), *book.get("other_isbns", ()),
                ))
                book["catalog_id"] = cid
                self.items[cid] = book

    def match(self, book):
        author = book.get("author")
        forms = tuple(dict.fromkeys(t for key in ("title", "original_title") for t in title_forms(book.get(key))))
        for form in forms:
            hits = [cid for cid in self.titles.get(form, ()) if _author_matches(author, self.items[cid]["author"])]
            if len(hits) > 1:
                # Try exact attribution before declaring the title ambiguous.
                hits = [cid for cid in hits if plain(author) == self.items[cid]["search_author"]]
            if len(hits) == 1:
                return self.items[hits[0]]
        for index, key in ((self.isbn, "isbn13"), (self.goodreads, "goodreads_id")):
            candidate = self.items.get(index.get(str(book.get(key) or "")))
            if candidate and (not author or _author_matches(author, candidate["author"]) or
                              any(f in candidate["aliases"] for f in forms)):
                return candidate
        return None


def catalog():
    global _index
    if _index is None:
        with _lock:
            if _index is None:
                _index = Index(CATALOG)
    return _index


def enrich(book):
    """Fill absent work-level fields for display, never change the imported edition."""
    entry = catalog().match(book)
    if not entry:
        return book
    if entry.get("cover_url"):
        book["cover_url"] = entry["cover_url"]
    if not book.get("primary_genre") and entry.get("genres"):
        book["primary_genre"] = entry["genres"][0]
        book["genres"] = list(entry["genres"])
        book["is_fiction"] = entry.get("is_fiction")
        book["genre_source"] = "catalog"
    for field in ("original_title", "original_pub_year"):
        if not book.get(field) and entry.get(field):
            book[field] = entry[field]
    return book
