"""Rebuild the redistributable BookDive catalogue. No personal data is read.

See catalog/README.md for source files, licences and the optional build dependencies.
Only aggregate neighbours are retained from the public ratings matrix.
"""
import argparse
import csv
import gzip
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from bookdive import compute_heuristic_vector, norm_text  # noqa: E402
from catalog import plain  # noqa: E402
from spanish_catalog import merge_editions, spanish_editions  # noqa: E402


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def linked_books(folder, authors):
    """Cosine similarity of positive ratings with support shrinkage, in blocks."""
    import numpy as np
    from scipy.sparse import csr_matrix

    records = np.loadtxt(folder / "ratings.csv", delimiter=",", skiprows=1, dtype=np.int32)
    user, book, rating = records[records[:, 2] >= 4].T
    # Discount prolific readers and give 5-star ratings a little more weight.
    weights = (1 + 0.35 * (rating - 4)) / (np.bincount(user)[user] / 65 + 1) ** 0.25
    mat = csr_matrix((weights.astype(np.float32), (book, user)), shape=(len(authors) + 1, max(user) + 1))
    norm = np.sqrt(np.asarray(mat.multiply(mat).sum(1)).ravel() + 16)
    transposed = mat.T.tocsr()
    links = {}
    for start in range(1, mat.shape[0], 300):
        scores = (mat[start:start + 300] @ transposed).toarray()
        scores /= norm
        scores /= norm[start:start + len(scores), None]
        for bid, row in enumerate(scores, start):
            row[bid] = 0
            counts = Counter()
            links[bid] = []
            for other in np.argsort(-row, kind="stable")[:160]:
                if row[other] < 0.035:
                    break
                author = authors[other]
                if counts[author] >= (2 if author == authors[bid] else 3):
                    continue
                counts[author] += 1
                links[bid].append(int(other))
                if len(links[bid]) == 28:
                    break
    return links


def book_tags(folder):
    tags = {t["tag_id"]: t["tag_name"] for t in csv_rows(folder / "tags.csv")}
    grouped = defaultdict(Counter)
    for row in csv_rows(folder / "book_tags.csv"):
        tag = tags[row["tag_id"]]
        grouped[row["goodreads_book_id"]][tag] += int(row["count"])
    return grouped


TAXONOMY = json.loads((ROOT / "config/taxonomy.json").read_text(encoding="utf-8"))
GENRES = {norm_text(tag): genre for genre, names in TAXONOMY["macro_genres"].items() for tag in [genre, *names]}
GENRES.update({k: GENRES[v] for k, v in {
    "sci fi fantasy": "science fiction", "novela de ciencia ficcion": "science fiction",
    "novela fantastica": "fantasy", "novela de terror": "horror", "fantasia epica": "fantasy",
    "fantasia urbana": "fantasy", "novela negra": "mystery", "novela policiaca": "mystery",
    "novela de misterio": "mystery", "novela historica": "fiction", "novela romantica": "romance",
    "historical romance": "romance", "paranormal romance": "fantasy", "epic": "fantasy",
    "crime fiction": "mystery", "mystery thriller": "mystery", "classic": "classics",
    "business": "economics", "finance": "economics", "management": "economics",
    "self help": "psychology", "personal development": "psychology", "spirituality": "philosophy",
    "biographies": "history", "memoirs": "history", "essays": "essay",
    "divulgacion cientifica": "science", "memoria": "history", "autobiografia": "history",
    "short story": "short stories", "cuento": "short stories", "novela corta": "fiction",
}.items()})

# Only thematic tags. Discard shelving, format, user names and free text.
THEMES = set("""
dystopian dystopia cyberpunk post-apocalyptic apocalyptic time-travel space-opera
hard-science-fiction sci-fi science-fiction aliens robots steampunk science-fantasy sci-fi-fantasy
fantasy epic-fantasy high-fantasy historical-fantasy urban-fantasy magical-realism dark-fantasy
mythology dragons paranormal magic adventure supernatural vampires witches werewolves fairy-tales
classics classic historical-fiction contemporary contemporary-fiction romance chick-lit young-adult
literary-fiction literature 19th-century 20th-century coming-of-age drama family realistic-fiction
mystery mysteries crime detective thriller thrillers horror gothic suspense psychological-thriller
psychology philosophy religion science science-history history travel biography autobiography memoir
politics feminism short-stories poetry essays humor humour comedy satire plays mythology
economics business self-help personal-development philosophy philosophy-of-science sociology
mathematics biology physics non-fiction nonfiction historical-romance romantic-suspense paranormal-romance
graphic-novels graphic-novel manga comics childrens middle-grade children childrens-books
war world-war-ii wwii espionage true-crime historical-mystery mysteries crime-fiction
nature environment animals art music sports health food spirituality poetry romance-contemporary
contemporary-romance classics-fiction short-story-collections survival zombies lgbt lgbtq
""".split())


def classify(tags):
    fiction, nonfiction = tags["fiction"], tags["non-fiction"] + tags["nonfiction"]
    is_nonfiction = nonfiction > max(10, fiction * 2)
    scores = Counter()
    themes = []
    for tag, count in tags.most_common():
        if tag in THEMES and len(themes) < 9 and count > 1:
            themes.append(tag)
        genre = GENRES.get(norm_text(tag))
        if not genre or count < 2:
            continue
        if tag == "sci-fi-fantasy":
            count *= 0.1
        if tag in {"fiction", "novel", "novels", "literature", "contemporary", "historical"}:
            count *= 0.07 if tag == "fiction" else 0.22
        if is_nonfiction != (genre in TAXONOMY["non_fiction_genres"]):
            count *= 0.12
        scores[genre] += count
    genres = []
    for genre, score in scores.most_common(3):
        if score < max(scores.values()) * 0.15:
            break
        if score >= 1:
            genres.append(genre)
    if is_nonfiction and (not genres or genres[0] not in TAXONOMY["non_fiction_genres"]):
        genres = [g for g in genres if g in TAXONOMY["non_fiction_genres"]]
    elif not genres and fiction > 0:
        genres = [GENRES["fiction"]]
    return genres, int(not is_nonfiction), themes


def read_sparql(path):
    for row in json.loads(path.read_text(encoding="utf-8"))["results"]["bindings"]:
        yield {key: val["value"].strip() for key, val in row.items()}


def cover_url(url):
    m = re.search(r"/books/(\d+)[msl]/(\d+)\.jpg", url)
    if not m:
        return None
    return f"https://i.gr-assets.com/images/S/compressed.photo.goodreads.com/books/{m[1]}l/{m[2]}.jpg"


def with_profile(item):
    vec, confidence = compute_heuristic_vector({
        **item, "primary_genre": next(iter(item["genres"]), None),
        "custom_shelves": item["themes"],
    })
    item["vector"] = vec
    item["confidence"] = confidence
    return {k: v for k, v in item.items() if v not in (None, "", [])}


def recent_books(folder, existing):
    """Add later titles with facts only. Never invent ratings or collaborations."""
    grouped = defaultdict(list)
    for filename in ("recent.json", "works.json"):
        if not (folder / filename).exists():
            continue
        for row in read_sparql(folder / filename):
            key = row.get("work") or row["book"].rsplit("/", 1)[-1]
            if key not in existing and row.get("author") and row.get("title") and int(row["date"][:4]) <= 2026:
                grouped[key].append(row)

    genres_es = {
        "suspenso": "thriller", "genero policiaco": "crime", "ficcion noir": "noir",
        "ficcion de detectives": "mystery", "ficcion distopica": "dystopia",
        "ficcion posapocaliptica": "post apocalyptic", "ficcion de espionaje": "espionage",
        "ficcion para jovenes adultos": "fiction", "alta fantasia": "high fantasy",
        "thriller psicologico": "thriller", "ficcion romantica": "romance",
        "obra de historia": "history", "ficcion historica": "historical fiction",
        "ciencia ficcion fantastica": "science fiction", "novela de aprendizaje": "coming of age",
        "ficcion psicologica": "fiction", "relato corto": "short stories",
    }
    for key, rows in sorted(grouped.items()):
        r = rows[0]
        if len(r["title"]) > 180 or len(r["author"]) > 90:
            continue
        # A work with dozens of contributors is poorly represented by a single-author record.
        if len({v["author"] for v in rows}) > 3:
            continue
        topics = {norm_text(v["genre"]) for v in rows if v.get("genre")}
        topics = sorted({genres_es.get(t, t) for t in topics})
        genres = list(dict.fromkeys(GENRES[t] for t in topics if t in GENRES))
        if "no ficcion" in topics or "literatura de no ficcion" in topics:
            fiction = 0
        else:
            fiction = int(genres[0] not in TAXONOMY["non_fiction_genres"]) if genres else None
        isbn = re.sub(r"\D", "", r.get("isbn", ""))
        yield with_profile({
            "key": "w" + key, "work": key, "title": r["title"], "author": r["author"], "localized": True,
            "original_title": r.get("orig") if r.get("orig") != r["title"] else None,
            "original_pub_year": min(int(v["date"][:4]) for v in rows),
            "genres": genres, "is_fiction": fiction, "themes": topics,
            "isbn13": isbn if len(isbn) == 13 else None, "goodreads_id": r.get("gr"),
        })


def distinct_works(books):
    """Collapse reissues with identical titles and authors, redirect co-rating links."""
    seen, remap = {}, {}
    for book in books:
        book.pop("localized", None)
        fp = plain(book["title"]), plain(book["author"])
        if fp not in seen:
            seen[fp] = book
            continue
        preferred = seen[fp]
        remap[book["key"]] = preferred["key"]
        for field, collection in (("isbn13", "other_isbns"), ("goodreads_id", "other_gr_ids"),
                                  ("original_title", "other_titles")):
            values = [*preferred.get(collection, ()), *book.get(collection, ()), book.get(field)]
            extra = sorted({v for v in values if v and v != preferred.get(field)})
            if extra:
                preferred[collection] = extra
        for field in ("genres", "is_fiction", "themes", "original_pub_year", "cover_url", "loans"):
            if field not in preferred and field in book:
                preferred[field] = book[field]
    for book in seen.values():
        if "neighbors" in book:
            links = dict.fromkeys(remap.get(key, key) for key in book["neighbors"])
            links.pop(book["key"], None)
            book["neighbors"] = list(links)
    return list(seen.values())


def build(folder, output):
    rows = list(csv_rows(folder / "books.csv"))
    authors = {int(row["book_id"]): row["authors"].split(",")[0] for row in rows}
    links = linked_books(folder, authors)
    tags = book_tags(folder)
    translated = {r["work"]: r["title"] for r in read_sparql(folder / "translation.json")}
    books = []
    with zipfile.ZipFile(folder / "books_xml.zip") as archive:
        for row in rows:
            bid = int(row["book_id"])
            gr = row["goodreads_book_id"]
            work = row["work_id"]
            try:
                xml = ElementTree.fromstring(archive.read(f"books_xml/{gr}.xml")).find("book")
            except (KeyError, ElementTree.ParseError):
                xml = ElementTree.Element("book")

            def field(key):
                return (xml.findtext(key) or "").strip()

            genres, is_fiction, themes = classify(tags[gr])
            original = row["original_title"].strip()
            edition = re.sub(r"\s*\([^()]*#[^()]*\)$", "", row["title"]).strip()
            title = translated.get(work) or edition or original
            position = field("series_works/series_work/user_position")
            lang = row["language_code"].lower()
            books.append(with_profile({
                "key": bid, "work": work, "goodreads_id": gr, "isbn13": field("isbn13"),
                "title": title, "original_title": original if original != title else None, "localized": work in translated,
                "edition": edition if edition not in {title, original} else None,
                "author": field("authors/author/name") or authors[bid],
                "original_pub_year": int(float(row["original_publication_year"] or 0)) or None,
                "genres": genres, "is_fiction": is_fiction, "themes": themes,
                "series_name": field("series_works/series_work/series/title"),
                "series_position": float(position) if re.fullmatch(r"\d+(?:\.\d+)?", position) else None,
                "language": {"eng": "en", "en-us": "en", "en-gb": "en", "en-ca": "en", "spa": "es",
                             "fre": "fr", "ger": "de", "ita": "it", "por": "pt", "jpn": "ja", "ind": "id",
                             "ara": "ar", "per": "fa", "pol": "pl", "nor": "no", "dan": "da", "fil": "fil",
                             "vie": "vi", "tur": "tr", "swe": "sv", "rum": "ro", "rus": "ru", "mul": "mul"
                             }.get(lang, lang if len(lang) == 2 else None),
                "pages": int(field("num_pages")) if field("num_pages").isdigit() and int(field("num_pages")) else None,
                "ext_rating": float(row["average_rating"]), "ext_votes": int(row["ratings_count"]),
                "cover_url": cover_url(row["image_url"]) or cover_url(field("image_url")), "neighbors": links[bid],
            }))
    if (folder / "recent.json").exists():
        books.extend(recent_books(folder, {b["work"] for b in books}))
    if (folder / "madrid.zip").exists() and (folder / "absysnet_Aq.gz").exists():
        merge_editions(books, spanish_editions(folder, GENRES), with_profile)
    books = distinct_works(books)
    payload = json.dumps(books, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_bytes(gzip.compress(payload, compresslevel=9, mtime=0))
    print(f"{len(books)} obras · {output.stat().st_size:,} bytes")
    print(Counter(next(iter(b.get("genres", [])), None) for b in books))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Local directory with raw public data")
    parser.add_argument("--out", type=Path, default=ROOT / "catalog/books.json.gz")
    args = parser.parse_args()
    build(args.source, args.out)
