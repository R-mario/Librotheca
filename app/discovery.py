"""Personalise both the reader's queue and the external catalogue.

The index is public. Profiles are derived in memory from the active account and
never stored in a catalogue row. No review or highlight text is used.
"""
import heapq
import math
import re
from collections import Counter

from bookdive import _serialize_item
from catalog import plain

_COLLECTION = re.compile(r"(?:\btrilogy$|\bbox(?:ed)? ?set\b|\bcomplete (?:series|collection)\b|\bomnibus\b|#\d+\s*[-–]\s*\d+)", re.I)
_COMMON = {"fantasy", "science-fiction", "sci-fi", "sci-fi-fantasy", "fiction", "non-fiction",
           "nonfiction", "classics", "classic", "literature", "mystery", "contemporary", "thriller"}
_EQUIVALENTS = {"dystopian": "dystopia", "graphic-novels": "graphic-novel", "humour": "humor",
                "mysteries": "mystery", "thrillers": "thriller", "wwii": "world-war-ii"}
_TOPIC_LABELS = {
    "space-opera": "aventuras espaciales", "time-travel": "viajes en el tiempo", "dystopia": "distopías",
    "epic-fantasy": "fantasía épica", "urban-fantasy": "fantasía urbana", "dragons": "dragones",
    "gothic": "literatura gótica", "magical-realism": "realismo mágico", "historical-fiction": "novela histórica",
    "espionage": "espionaje", "detective": "detectives", "crime": "novela negra", "humor": "humor",
    "memoir": "memorias", "romance": "novela romántica", "graphic-novel": "novela gráfica",
    "feminism": "feminismo", "adventure": "aventuras", "mythology": "mitología", "poetry": "poesía",
    "manga": "manga", "philosophy": "filosofía", "vampires": "vampiros", "short-stories": "relatos",
    "biography": "biografías", "self-help": "desarrollo personal", "war": "conflictos bélicos",
}


# Hand-picked entry points across genres. Keys refer to the public Goodbooks
# works, never to an account. Their bonus fades as personal signals accumulate.
_STARTERS = (
    258, 119, 669, 472, 7, 10, 1574, 828, 2205, 424, 637, 94, 141, 268, 14, 618,
    178, 126, 6809, 124, 439, 653, 277, 47, 7913, 881, 200, 619, 213, 95, 162, 900,
    181, 4202, 635, 2676, 233, 72, 877, 71, 130, 104, 7756, 192, 1235,
)
_STARTER_WEIGHT = {key: 1 - n / (2 * len(_STARTERS)) for n, key in enumerate(_STARTERS)}


def _author(book):
    return book.get("search_author") or plain(book["author"])


def _topics(book):
    return {_EQUIVALENTS.get(t, t) for t in book.get("themes", ()) if t not in _COMMON}


def _signal(book, mean, queue_weight):
    """Taste and interest are different signals, especially for an unrated list."""
    if book["shelf"] == "forgotten":
        return -1.2
    if book["shelf"] == "to-read":
        return queue_weight
    if book["shelf"] == "currently-reading":
        return 0.32
    if book["shelf"] != "read":
        return 0
    if book["is_favorite"]:
        return 2.0
    rating = book["my_rating"]
    if not rating:
        return 0.15
    if rating <= 2.5:
        return -min(2, 3.45 - rating)
    # A consistently generous reader still has meaningful preferences.
    return max(-0.45, min(1.6, (rating - 3.25) * 0.7 + (rating - mean) * 0.45))


def profile_for(corpus, *, include_queue=True):
    owned = corpus.get("library_items")
    if owned is None:
        owned = [b for b in corpus["items"] if b["in_library"]]
    ratings = [b["my_rating"] for b in owned if b["shelf"] == "read" and b["my_rating"]]
    mean = sum(ratings) / len(ratings) if ratings else 3.5
    queue_size = sum(b["shelf"] == "to-read" for b in owned)
    queue_weight = min(0.28 if len(ratings) < 3 else 0.08, 8 / max(1, queue_size)) if include_queue else 0
    signals = {
        "genre": Counter(), "topics": Counter(), "authors": Counter(), "relations": Counter(),
        "examples": {}, "series": {}, "series_positions": {}, "liked": [], "owned": owned, "ratings": len(ratings),
        "titles": {plain(b.get(field)) for b in owned for field in ("title", "original_title") if b.get(field)},
    }
    for book in owned:
        weight = _signal(book, mean, queue_weight)
        author, genre, series = _author(book), book["primary_genre"], book.get("series_name")
        if series and book.get("series_position") and book["shelf"] == "read":
            key = book.get("_plain_series") or plain(series)
            pos = float(book["series_position"])
            signals["series_positions"].setdefault(key, set()).add(pos)
            previous = signals["series"].get(key)
            # Prefer highest main installment (or highest overall if only novellas)
            if not previous or previous["series_position"] < pos:
                signals["series"][key] = book
        if not weight:
            continue
        if weight > 0.4:
            signals["liked"].append(book)
        signals["authors"][author] += weight
        if genre:
            signals["genre"][genre] += weight
        clues = [(("author", author), weight), (("genre", genre), weight)]
        for tag in _topics(book):
            signals["topics"][tag] += weight
            clues.append((("topic", tag), weight))
        for position, key in enumerate(book.get("neighbors", ())):
            strength = weight / (1 + 0.069 * position)
            signals["relations"][key] += strength
            clues.append((("related", key), strength))
        for key, strength in clues:
            if strength > signals["examples"].get(key, (0,))[0]:
                signals["examples"][key] = (strength, book)

    recent = sorted((b for b in owned if b.get("date_read") and b["shelf"] == "read"),
                    key=lambda b: b["date_read"], reverse=True)[:5]
    signals["recent"] = Counter(b["primary_genre"] for b in recent)
    signals["starter_weight"] = 1 / (1 + len(signals["liked"]) * 5 + len(owned))
    return signals


def _continuation(book, signals):
    position = book.get("series_position")
    if not position or position <= 1:
        return None, False
    key = book.get("_plain_series") or plain(book.get("series_name"))
    prev = signals["series"].get(key)
    if not prev:
        return None, True
    prev_pos = float(prev["series_position"])
    pos = float(position)
    # Match exact next installment, or next main installment after a novella (e.g. #1.5 -> #2)
    is_next = (pos - prev_pos == 1) or (
        pos.is_integer() and not prev_pos.is_integer() and int(pos) == math.floor(prev_pos) + 1
    )
    if is_next and (prev.get("my_rating") or 4) >= 3:
        return prev, False
    # If the reader already read past this position (e.g. read #1 and #3, considering #2), not a forward gap
    if pos < prev_pos:
        return None, False
    return None, True


def _explain(book, signals):
    def evidence(kind, key):
        return signals["examples"].get((kind, key), (0, None))[1]

    prev, _ = _continuation(book, signals)
    if prev:
        return "series", f'Continúa la serie después de «{prev["title"]}».'
    author = _author(book)
    known = evidence("author", author)
    if known and known["shelf"] == "read" and (known["is_favorite"] or (known["my_rating"] or 0) >= 4):
        return "author", f'También escribió «{known["title"]}», uno de tus favoritos.' if known["is_favorite"] else (
            f'Le diste {known["my_rating"]:g} de 5 a «{known["title"]}», de {known["author"]}.'
        )
    neighbor = evidence("related", book.get("key"))
    if neighbor and signals["relations"][book["key"]] > 0:
        if neighbor["shelf"] == "to-read":
            return "related", f'Comparte lectores con «{neighbor["title"]}», que tienes pendiente.'
        return "related", f'También gustó a quienes valoraron bien «{neighbor["title"]}».'
    for tag in sorted(_topics(book) & _TOPIC_LABELS.keys(), key=lambda t: (-signals["topics"][t], t)):
        example = evidence("topic", tag)
        if example and signals["topics"][tag] > 0 and example["shelf"] == "read" and (
                example["is_favorite"] or (example["my_rating"] or 0) >= 4):
            return "topic", f'Si te gustó «{example["title"]}», aquí encontrarás más {_TOPIC_LABELS[tag]}.'
    genre = book.get("primary_genre")
    example = evidence("genre", genre) if genre else None
    if example and signals["genre"][genre] > 0:
        if example["shelf"] == "to-read":
            return "genre", f'En tu lista de {genre.lower()} está «{example["title"]}».'
        return "genre", f'Otra lectura de {genre.lower()}, como «{example["title"]}».'
    if book.get("ext_votes") and book.get("ext_rating"):
        votes = f'{book["ext_votes"]:,}'.replace(",", ".")
        return "community", f'{votes} valoraciones de la comunidad.'
    if book.get("loans"):
        loans = f'{book["loans"]:,}'.replace(",", ".")
        return "library", f'{loans} préstamos en las bibliotecas de Madrid.'
    if book.get("pages") and book["pages"] < 230:
        return "brief", f'Una lectura breve de {book["pages"]} páginas.'
    return None, ""


def tune_queue(scored, signals, by_id, mode):
    """Use neighbourhood support in addition to the queue's existing taste model."""
    for row in scored:
        book = by_id.get(row["id"])
        if not book:
            continue
        strength = signals["relations"][book.get("key")]
        shift = 17 * math.tanh(strength) * (1 if mode in ("balanced", "favorites") else .5)
        previous, gap = _continuation(book, signals)
        if previous:
            shift += 6
        if gap:
            shift -= 12
            row["cautions"].insert(0, "Es una entrega posterior de una serie.")
            row["cautions"] = row["cautions"][:2]
        if signals["authors"][_author(book)] < 0:
            shift = min(0, shift)
        row["score"] = round(max(1, min(99, row["score"] + shift)), 1)
        row["breakdown"]["reader_affinity"] = round(shift, 1)
        kind, reason = _explain(book, signals)
        if kind in ("author", "series", "related", "topic"):
            row["reasons"].insert(0, {"kind": kind, "tag": "Afinidad", "text": reason, "weight": 9})
            row["reasons"] = row["reasons"][:4]
            row["primary_badge"] = row["reasons"][0]["tag"]
        row["primary_genre"] = book.get("primary_genre")
        row["cover_url"] = book.get("cover_url")
        row["goodreads_id"] = book.get("goodreads_id")
        row["in_library"] = True
        row["is_external"] = False
        row["library_book_id"] = book["id"]


def _score(book, signals, mode, prev_cont=None):
    # Bayesian community score. Unrated works are neutral, not zero-star books.
    votes = book.get("ext_votes") or 0
    stars = book.get("ext_rating") or 3.9
    quality = (stars - 3.9) * (votes + 10) / (votes + 650)
    popularity = min(math.log1p(votes) / 13, 1)
    # Aggregated public loans are evidence of interest, never a rating. They
    # let recent Spanish books compete with the older collaborative corpus.
    lending = min(math.log1p(book.get("loans") or 0) / 7.3, 1)
    g = book.get("primary_genre")
    genre = math.tanh(signals["genre"][g] / 3)
    tags = _topics(book)
    themes = sum(math.tanh(signals["topics"][t] / 2.5) for t in tags) / max(1, len(tags) ** .68)
    shared = math.tanh(signals["relations"][book.get("key")] * .91)
    familiar = math.tanh(signals["authors"][_author(book)])
    prev = prev_cont if prev_cont is not None else _continuation(book, signals)[0]
    community = 16 * quality + 7 * popularity
    score = max(community, 12 * lending) + 11 * genre + 10 * themes + 27 * shared
    score += 14 * familiar + (10 if prev else 0)
    score += 40 * signals["starter_weight"] * _STARTER_WEIGHT.get(book.get("key"), 0)
    if mode == "change_pace":
        score -= 11 * min(2, signals["recent"][g]) + 13 * max(0, familiar)
    elif mode == "favorites":
        score += 15 * shared + 6 * themes
    elif mode == "safe_bet":
        score += 10 * familiar + 9 * quality
    elif mode == "quick_read":
        score += 20 * (1 - min(1, (book.get("pages") or 500) / 500))
    return score


def _diverse(ranked, limit, filter_genre):
    """Rerank only a small shortlist. Keep the first page varied and deterministic."""
    pool = ranked[:max(180, limit * 3)]
    result, authors, genres = [], Counter(), Counter()
    while pool and len(result) < limit:
        def adjusted(i):
            score, book = pool[i]
            return score - authors[_author(book)] * 23 - (
                0 if filter_genre else max(0, genres[book["primary_genre"]] - 1) * 6
            )
        idx = max(range(min(85, len(pool))), key=adjusted)
        _, chosen = pool.pop(idx)
        result.append(chosen)
        authors[_author(chosen)] += 1
        genres[chosen["primary_genre"]] += 1
    return result


def recommend_external(corpus, *, mode="balanced", max_pages=0, genre="", fiction="", language="",
                       min_rating=0.0, sort_by="score", query="", exclude_ids=(), limit=36):
    """Only works outside all shelves, with a useful default even for empty accounts."""
    signals = profile_for(corpus)
    ranked, seen = [], set()
    tokens = plain(query).split()[:12]
    lang_low = language.lower() if language else ""
    fiction_int = int(fiction) if fiction in ("0", "1") else None
    exclude_set = set(exclude_ids) if exclude_ids else ()
    ext_items = corpus.get("external_items")
    if ext_items is None:
        ext_items = [b for b in corpus["items"] if b["is_external"]]

    meta_choices = corpus.get("_ext_genres")
    meta_langs = corpus.get("_ext_languages")
    if meta_choices is None or meta_langs is None:
        ch_set = set()
        lg_cnt = Counter()
        for b in ext_items:
            if b["primary_genre"]:
                ch_set.add(b["primary_genre"])
            if b.get("language"):
                lg_cnt[b["language"]] += 1
        meta_choices = sorted(ch_set)
        meta_langs = [code for code, _ in lg_cnt.most_common()]
        corpus["_ext_genres"] = meta_choices
        corpus["_ext_languages"] = meta_langs

    for b in ext_items:
        if exclude_set and b["id"] in exclude_set:
            continue
        if genre and genre != b["primary_genre"]:
            continue
        if fiction_int is not None and b["is_fiction"] != fiction_int:
            continue
        if min_rating and (b.get("ext_rating") or 0) < min_rating:
            continue
        if max_pages and not 0 < (b.get("pages") or 0) <= max_pages:
            continue
        if lang_low and not (b.get("language") or "").lower().startswith(lang_low):
            continue
        prev_cont = None
        if tokens:
            text = b.get("search_text") or plain(f'{b["title"]} {b["author"]} {b.get("original_title") or ""}')
            if not all(token in text for token in tokens):
                continue
        else:
            prev_cont, gap = _continuation(b, signals)
            if gap or _COLLECTION.search(b["title"]) or signals["authors"][_author(b)] <= -1:
                continue
            if (b.get("search_title") or plain(b["title"])) in signals["titles"]:
                # An adaptation with the same title is searchable, but should
                # not be presented as a new discovery unprompted.
                continue
        fp = (b.get("search_title") or plain(b["title"]), _author(b))
        if fp in seen:
            continue
        seen.add(fp)
        score = _score(b, signals, mode, prev_cont=prev_cont)
        if tokens and " ".join(tokens) in b.get("aliases", ()):
            score += 100
        ranked.append((score, b))

    if sort_by == "ext_rating":
        top_ranked = heapq.nlargest(limit, ranked, key=lambda pair: (pair[1]["ext_rating"] or 0, pair[0]))
        selected = [book for _, book in top_ranked]
    elif sort_by == "shortest":
        top_ranked = heapq.nsmallest(limit, ranked, key=lambda pair: (pair[1]["pages"] or 1e9, -pair[0]))
        selected = [book for _, book in top_ranked]
    elif sort_by == "newest":
        top_ranked = heapq.nlargest(
            limit,
            ranked,
            key=lambda pair: (pair[1]["original_pub_year"] or pair[1].get("year_published") or -9999, pair[0]),
        )
        selected = [book for _, book in top_ranked]
    else:
        shortlist_n = max(180, limit * 3) if not tokens else limit
        top_ranked = heapq.nlargest(shortlist_n, ranked, key=lambda pair: pair[0])
        selected = _diverse(top_ranked, limit, genre) if not tokens else [book for _, book in top_ranked[:limit]]
    items = []
    for book in selected:
        row = _serialize_item(book, include_synopsis=True)
        kind, reason = _explain(book, signals)
        row["reasons"] = [{"text": reason, "kind": kind}] if reason else []
        items.append(row)
    return {
        "scope": "general", "total_candidates": len(ranked), "catalog_total": corpus["stats"]["catalog_total"],
        "languages": meta_langs,
        "genres": meta_choices, "items": items, "personalized": bool(signals["owned"]),
    }
