"""Select Spanish editions by joining two public library datasets on ISBN.

The MARC catalogue is processed as a stream. The derived file contains only
bibliographic facts and aggregated lending counts. See catalog/README.md.
"""
import csv
import gzip
import io
import re
import zipfile
from collections import Counter, defaultdict

from catalog import plain, title_forms


def isbn13(value):
    """Normalise valid ISBN-10 and ISBN-13 identifiers to the same edition."""
    code = re.sub(r"[-\s]", "", value).upper()
    if re.fullmatch(r"\d{9}[\dX]", code):
        if sum((10 - i) * (10 if ch == "X" else int(ch)) for i, ch in enumerate(code)) % 11:
            return ""
        prefix = "978" + code[:9]
    elif re.fullmatch(r"97[89]\d{10}", code):
        prefix = code[:-1]
    else:
        return ""
    check = -sum(int(ch) * (1 if i % 2 == 0 else 3) for i, ch in enumerate(prefix)) % 10
    result = prefix + str(check)
    return result if len(code) == 10 or code == result else ""


def loan_counts(path):
    counts = Counter()
    with zipfile.ZipFile(path) as archive:
        with archive.open("titulos_prestados_servicios_lectura_publica.csv") as f:
            for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"), delimiter=";"):
                if (row.get("soporte") or "").strip() != "LIB":
                    continue
                count = (row.get("numero_prestamos") or "").strip()
                isbn = isbn13(row.get("isbn") or "")
                if isbn and count.isnumeric():
                    counts[isbn] += int(count)
    return {isbn: count for isbn, count in counts.items() if count >= 10}


def marc_records(stream):
    remaining = b""
    while chunk := stream.read(1024 * 1024):
        *records, remaining = (remaining + chunk).split(b"\x1d")
        for record in records:
            # Printed monographs only. Read the directory to avoid decoding
            # holdings, unrelated fields and records without an eligible ISBN.
            if record[6:8] != b"am" or not record[12:17].isdigit():
                continue
            start = int(record[12:17])
            directory = record[24:start - 1]
            if b"020" not in directory or b"100" not in directory:
                continue
            yield directory, record[start:]


def fields_for(directory, data, loans):
    fields = defaultdict(list)
    candidates = []
    keep = {b"008", b"020", b"080", b"100", b"240", b"245", b"300", b"490", b"500",
            b"650", b"655", b"800"}
    for i in range(0, len(directory) - 11, 12):
        tag = directory[i:i + 3]
        if tag not in keep:
            continue
        if tag > b"020" and not candidates:
            return None
        length = int(directory[i + 3:i + 7])
        offset = int(directory[i + 7:i + 12])
        block = data[offset:offset + length - 1].decode("cp1252", errors="replace")
        if tag == b"008" and (block[35:38] != "spa" or block[22:23].lower() in {"a", "b", "c", "j"}):
            return None
        if tag == b"020":
            isbn = isbn13(subfield(block, "a").split(" ", 1)[0])
            if isbn in loans:
                candidates.append(isbn)
        fields[tag.decode()].append(block)
    if candidates and fields["008"] and fields["100"] and fields["245"]:
        isbn = max(candidates, key=loans.get)
        return isbn, fields
    return None


def subfield(block, code):
    return " ".join(block.partition("\x1f" + code)[2].partition("\x1f")[0].split()).strip(" /:;=")


def subject(fields):
    """Map subject headings and Universal Decimal Classification to the site's taxonomy."""
    topics = [plain(subfield(text, "a")) for tag in ("655", "650")
              for text in fields.get(tag, ()) if text[:2] != " 4"]
    heading = " ".join(topics)
    udc = subfield(next(iter(fields.get("080", ())), ""), "a")
    tags = []
    fiction = None
    genre = ""
    if "comic" in heading or "manga" in heading or udc.startswith("741"):
        tags.append("graphic-novel")
        if "manga" in heading:
            tags.append("manga")
    if "infantiles" in heading or "juveniles" in heading or fields["008"][0][22:23] == "d":
        tags.append("young-adult")
    for hint, theme in (("espionaje", "espionage"), ("feminismo", "feminism"),
                        ("guerra mundial 1939", "world-war-ii"), ("guerra civil", "war"),
                        ("detectives", "detective"), ("vampiros", "vampires"),
                        ("costumbristas", "realistic-fiction"), ("deport", "sports"),
                        ("thriller psicologico", "psychological-thriller"), ("filosof", "philosophy")):
        if hint in heading:
            tags.append(theme)
    # Prefer the form of the work over its subject (a historical novel is fiction).
    for pattern, category, topic in (
        (r"ciencia ficcion|distopi", "science fiction", "dystopia" if "distopi" in heading else "sci-fi"),
        (r"novelas? (?:de terror|de miedo|goticas?)", "horror", "horror"),
        (r"suspense|novelas? (?:negras?|policiacas?|de intriga|de misterio|de detectives|de espionaje)",
         "thriller", "crime" if "negras" in heading else "thriller"),
        (r"fantastic|fantasia|realismo magico", "fantasy", "magical-realism" if "magico" in heading else "fantasy"),
        (r"cuentos|relatos cortos", "short stories", "short-stories"),
        (r"novelas? historicas?", "fiction", "historical-fiction"),
        (r"romanticas?|novelas? de amor", "fiction", "romance"),
        (r"novelas? de humor|comics? de humor", "fiction", "humor"),
        (r"aventuras", "fiction", "adventure"),
        (r"novelas?|narrativa", "fiction", "literary-fiction"),
    ):
        if re.search(pattern, heading):
            genre = category
            fiction = 1
            tags.append(topic)
            break
    if not genre:
        for pattern, category, topic in (
            (r"autobiograf|memorias", "history", "memoir"),
            (r"^libros\b|\bbibliotecas\b", "history", "history"),
            (r"biograf", "history", "biography"),
            (r"psicologia|salud mental|emociones|relaciones personales", "psychology", "psychology"),
            (r"feminismo|mujeres situacion", "politics", "feminism"),
        ):
            if re.search(pattern, heading):
                genre = category
                fiction = 0
                tags.append(topic)
                break
    if not genre:
        code = fields["008"][0][33:34]
        if code in {"f", "1", "j"} or (udc.startswith("82") and "-3" in udc):
            genre, fiction = "fiction", 1
        elif code == "p" or (udc.startswith("82") and "-1" in udc):
            genre, fiction = "fiction", 1
            tags.append("poetry")
        elif udc.startswith("82") and "-4" in udc:
            genre, fiction = "essay", 0
            tags.append("essays")
        else:
            for prefix, category in ((("159",), "psychology"), (("1", "2"), "philosophy"),
                                     (("3",), "politics"), (("004", "5", "61", "62"), "science"),
                                     (("9", "02", "09"), "history")):
                if udc.startswith(prefix):
                    genre, fiction = category, 0
                    tags.append(category)
                    break
    return genre, fiction, list(dict.fromkeys(tags))


def edition_info(isbn, fields, count, genres):
    def first(k):
        return next(iter(fields.get(k, ())), "")

    title = re.split(r"\s*/\s+", subfield(first("245"), "a"), maxsplit=1)[0].strip(" /:;=.")
    # Avoid merging different volumes of a multipart work under a common title.
    part = subfield(first("245"), "p").strip(". ")
    if part and plain(part) != plain(title):
        title += " · " + part
    elif subfield(first("245"), "n"):
        return None
    author = re.sub(r"\s*\(\d{4}[-\d]*\)", "", subfield(first("100"), "a")).strip(" ,(")
    surname, comma, names = author.partition(",")
    if comma:
        author = (names.strip() + " " + surname).strip()
    if not (2 <= len(title) <= 144 and 2 <= len(author) <= 80) or any(c in title + author for c in "[]�"):
        return None
    if len(plain(title)) < 2:
        return None
    genre, fiction, tags = subject(fields)
    if not genre:
        return None
    # Only use a numbered series associated with the author. A publisher's
    # numbered collection (e.g. a line of classics) is not a reading order.
    name, position = None, None
    if first("800"):
        raw = subfield(first("490"), "v")
        if re.fullmatch(r"[1-9]\d?", raw):
            name = subfield(first("490"), "a")
            position = int(raw) if name else None
    original = subfield(first("240"), "a").strip(". ")
    if not original:
        for text in fields.get("500", ()):
            match = re.match(r"(?:Tít(?:ulo|\.)? (?:orig(?:inal|\.)?|en inglés))\s*:\s*(.+)", subfield(text, "a"), re.I)
            if match:
                original = match[1].strip(". ")
                break
    if len(original) > 152 or plain(original) == plain(title):
        original = ""
    pages = re.search(r"\b(\d{1,4})\s*(?:p\.|pág)", subfield(first("300"), "a"), re.I)
    year = first("008")[7:11]
    return {
        "key": "es" + isbn, "isbn13": isbn, "language": "es", "loans": count,
        "title": title, "original_title": original, "author": author,
        "pages": int(pages[1]) if pages else None,
        "year_published": int(year) if year.isdigit() and 1450 <= int(year) <= 2100 else None,
        "genres": [genres[genre]], "is_fiction": fiction, "themes": tags,
        "series_name": name, "series_position": position,
    }


def spanish_editions(folder, genres):
    loans = loan_counts(folder / "madrid.zip")
    editions = {}

    def score(b):
        return bool(b.get("pages")), bool(b.get("themes")), bool(b.get("series_position"))

    with gzip.open(folder / "absysnet_Aq.gz") as stream:
        for directory, data in marc_records(stream):
            hit = fields_for(directory, data, loans)
            if not hit:
                continue
            isbn, fields = hit
            edition = edition_info(isbn, fields, loans[isbn], genres)
            if not edition:
                continue
            # Prefer the more complete MARC record if several holdings share an ISBN.
            if isbn not in editions or score(edition) > score(editions[isbn]):
                editions[isbn] = edition
    return sorted(editions.values(), key=lambda b: (-b["loans"], b["isbn13"]))


def _names(book):
    names = (book.get("title"), book.get("original_title"), book.get("edition"), *book.get("other_titles", ()))
    return {f for name in names for f in title_forms(name)}


def _author_key(book):
    parts = plain(book["author"]).split()
    if not parts:
        return ""
    return (parts[0][:1], parts[-1])


def merge_editions(books, editions, with_profile):
    """Use one representative edition per work and keep alternative lookup IDs."""
    by_isbn = {}
    aliases = defaultdict(set)

    def index(idx, book):
        if book.get("isbn13"):
            by_isbn[book["isbn13"]] = idx
        for form in _names(book):
            aliases[(_author_key(book), form)].add(idx)

    for idx, book in enumerate(books):
        index(idx, book)
    for book in editions:
        idx = by_isbn.get(book["isbn13"])
        if idx is None:
            matches = set()
            for form in _names(book):
                matches.update(aliases[(_author_key(book), form)])
            if len(matches) == 1:
                idx = matches.pop()
        if idx is None:
            index(len(books), book)
            books.append(with_profile(book))
            continue
        target = books[idx]
        if target.get("loans"):
            # A different edition. Its loans describe that ISBN, not the whole work.
            if book["isbn13"] != target["isbn13"]:
                target.setdefault("other_isbns", []).append(book["isbn13"])
            continue
        prev_isbn = target.get("isbn13")
        if prev_isbn and prev_isbn != book["isbn13"]:
            target.setdefault("other_isbns", []).append(prev_isbn)
        # Keep the original edition as an alias. Page counts and ISBN have
        # to describe the same edition. Publication year is kept separate.
        if plain(target["title"]) != plain(book["title"]):
            if target.get("localized") or plain(book["title"]).startswith(plain(target["title"]) + " "):
                target.setdefault("other_titles", []).append(book["title"])
            else:
                target.setdefault("other_titles", []).append(target["title"])
                target["title"] = book["title"]
        target.update(language="es", loans=book["loans"], pages=book["pages"], isbn13=book["isbn13"],
                      year_published=book["year_published"])
        if not target.get("genres"):
            target.update(genres=book["genres"], is_fiction=book["is_fiction"])
        if not target.get("series_name") and book["series_position"]:
            target.update(series_name=book["series_name"], series_position=book["series_position"])
        target["themes"] = list(dict.fromkeys(target.get("themes", []) + book["themes"]))
        books[idx] = with_profile(target)
        index(idx, books[idx])
