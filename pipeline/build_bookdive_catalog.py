"""Ingesta incremental del Catálogo General para BookDive (`data/bookdive_index.db`).

Combina dos fuentes públicas/configurables sin añadir dependencias externas:
  1. Hardcover GraphQL API (si existe `hardcover_token` en `config/secrets.json`
     o `HARDCOVER_TOKEN`): libros populares y bien valorados + otros libros de
     autores presentes en tu biblioteca.
  2. Open Library Subjects API (sin clave): obras destacadas repartidas por los
     12 macro-géneros de `config/taxonomy.json`.

Además precalcula la Capa 1 (vectores heurísticos) para los libros del catálogo
y de tu biblioteca sin sobrescribir nunca perfiles `source='llm'` o `'manual'`.
"""

import argparse
import json
import math
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

PIPELINE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(PIPELINE_DIR)
APP_DIR = os.path.join(PROJECT_ROOT, "app")
sys.path.insert(0, PIPELINE_DIR)
sys.path.insert(0, APP_DIR)

from bookdive import (  # noqa: E402
    DEFAULT_INDEX_DB_PATH,
    HEURISTIC_VERSION,
    compute_heuristic_vector,
    compute_input_hash,
    init_index_db,
    norm_text,
    primary_entity_key,
    upsert_book_dimension,
    upsert_catalog_book,
)
from enrich_metadata import classify_book_taxonomy  # noqa: E402
from enrich_ratings import _extract_hc_genres, _extract_hc_moods, get_hardcover_token, hc_graphql  # noqa: E402
from utils import CONFIG_DIR, DATA_DIR, load_json  # noqa: E402

HEADERS = {"User-Agent": "LibrothecaBookDive/1.0 (personal-reading-explorer)"}

# Curated Open Library subjects balanced across config/taxonomy.json's 12 macro-genres
OL_SUBJECT_BUCKETS: List[Tuple[str, str, int]] = [
    ("science_fiction", "Ciencia Ficción", 1),
    ("dystopias", "Ciencia Ficción", 1),
    ("cyberpunk", "Ciencia Ficción", 1),
    ("horror", "Terror y Horror Cósmico", 1),
    ("gothic_fiction", "Terror y Horror Cósmico", 1),
    ("fantasy", "Fantasía", 1),
    ("magical_realism", "Fantasía", 1),
    ("thrillers", "Thriller, Misterio y Policiaca", 1),
    ("mystery_and_detective_stories", "Thriller, Misterio y Policiaca", 1),
    ("crime", "Thriller, Misterio y Policiaca", 1),
    ("literary_fiction", "Ficción Literaria y Contemporánea", 1),
    ("historical_fiction", "Ficción Literaria y Contemporánea", 1),
    ("humor", "Ficción Literaria y Contemporánea", 1),
    ("satire", "Ficción Literaria y Contemporánea", 1),
    ("classics", "Clásicos y Literatura Universal", 1),
    ("spanish_literature", "Clásicos y Literatura Universal", 1),
    ("short_stories", "Relatos y Cuentos", 1),
    ("philosophy", "Filosofía", 0),
    ("ethics", "Filosofía", 0),
    ("psychology", "Psicología y Ciencia Cognitiva", 0),
    ("cognitive_science", "Psicología y Ciencia Cognitiva", 0),
    ("popular_science", "Ciencia y Divulgación", 0),
    ("evolution", "Ciencia y Divulgación", 0),
    ("politics", "Política, Economía y Sociedad", 0),
    ("economics", "Política, Economía y Sociedad", 0),
    ("sociology", "Política, Economía y Sociedad", 0),
    ("history", "Historia y Memorias", 0),
    ("biography", "Historia y Memorias", 0),
]


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    s = re.sub(r"<[^>]+>", " ", str(raw))
    return " ".join(s.split()).strip()


def _http_get_json(url: str, timeout: int = 15) -> Optional[Dict]:
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    return None


def _normalize_hc_book(bk: Dict, taxonomy: Dict) -> Optional[Dict]:
    title = (bk.get("title") or "").strip()
    if not title or len(title) < 2:
        return None
    contribs = bk.get("contributions") or []
    author = ""
    for c in contribs:
        name = ((c or {}).get("author") or {}).get("name")
        if name:
            author = str(name).strip()
            break
    if not author:
        return None

    hc_id = int(bk["id"])
    raw_genres = [g for g, _ in _extract_hc_genres(bk.get("cached_tags"))]
    moods = _extract_hc_moods(bk.get("cached_tags"))
    isbn13 = ""
    for ed in (bk.get("editions") or []):
        if ed and ed.get("isbn_13"):
            isbn13 = str(ed["isbn_13"]).strip()
            break

    users_cnt = int(bk.get("users_count") or 0)
    ratings_cnt = int(bk.get("ratings_count") or 0)
    rating = round(float(bk["rating"]), 2) if bk.get("rating") else None
    pop_score = round(math.log1p(max(users_cnt, ratings_cnt)) * (rating or 3.5), 3)

    item = {
        "catalog_id": f"cat:hc:{hc_id}",
        "entity_key": f"hc:{hc_id}",
        "title": title,
        "original_title": title,
        "author": author,
        "isbn13": isbn13 or None,
        "goodreads_id": None,
        "hc_book_id": hc_id,
        "hc_slug": bk.get("slug") or None,
        "ol_work_key": None,
        "raw_tags": raw_genres,
        "genres": raw_genres,
        "hc_moods": moods,
        "synopsis": _strip_html(bk.get("description") or "")[:1600],
        "pages": int(bk["pages"]) if bk.get("pages") and int(bk["pages"]) > 0 else None,
        "original_pub_year": int(bk["release_year"]) if bk.get("release_year") else None,
        "language": "en",
        "cover_url": ((bk.get("image") or {}).get("url") or "").strip(),
        "hc_rating": rating,
        "hc_ratings_count": ratings_cnt,
        "consensus_rating": rating,
        "popularity_score": pop_score,
        "source": "hardcover",
    }
    classify_book_taxonomy(item, taxonomy)
    # Keep raw tags appended after macro-genres for richer heuristic cues
    merged_genres = list(item.get("genres") or [])
    for rg in raw_genres:
        if rg not in merged_genres:
            merged_genres.append(rg)
    item["genres"] = merged_genres[:8]
    return item


def fetch_hardcover_popular(token: str, taxonomy: Dict, *, limit: int = 1200, page_size: int = 100) -> List[Dict]:
    """Fetch top popular & well-rated books from Hardcover GraphQL."""
    query = """
    query($limit: Int!, $offset: Int!) {
      books(
        where: {ratings_count: {_gte: 30}, rating: {_gte: 3.3}}
        order_by: {users_count: desc}
        limit: $limit
        offset: $offset
      ) {
        id
        title
        slug
        description
        pages
        release_year
        rating
        ratings_count
        users_count
        cached_tags
        image { url }
        contributions(limit: 2) { author { name } }
        editions(where: {isbn_13: {_is_null: false}}, limit: 3) { isbn_13 }
      }
    }
    """
    out: List[Dict] = []
    offset = 0
    while len(out) < limit:
        batch_lim = min(page_size, limit - len(out))
        res = hc_graphql(query, {"limit": batch_lim, "offset": offset}, token=token, timeout=25)
        books = ((res or {}).get("data") or {}).get("books") or []
        if not books:
            break
        for bk in books:
            normed = _normalize_hc_book(bk, taxonomy)
            if normed:
                out.append(normed)
        offset += len(books)
        if len(books) < batch_lim:
            break
        time.sleep(0.25)
    return out


def fetch_hardcover_library_authors(token: str, library_db_path: str, taxonomy: Dict, *, max_authors: int = 80) -> List[Dict]:
    """Fetch additional popular works by authors the user already reads/likes."""
    if not os.path.isfile(library_db_path):
        return []
    conn = sqlite3.connect(f"file:{library_db_path}?mode=ro", uri=True, timeout=10.0)
    try:
        rows = conn.execute("""
            SELECT author, COUNT(*) AS cnt, MAX(COALESCE(decimal_rating, my_rating, 0)) AS best_r
            FROM books
            WHERE author IS NOT NULL AND author != ''
            GROUP BY author
            ORDER BY best_r DESC, cnt DESC
            LIMIT ?
        """, (max_authors,)).fetchall()
        authors = [r[0] for r in rows if r[0]]
    finally:
        conn.close()

    if not authors:
        return []

    query = """
    query($names: [String!]) {
      authors(where: {name: {_in: $names}}) {
        name
        contributions(limit: 12) {
          book {
            id
            title
            slug
            description
            pages
            release_year
            rating
            ratings_count
            users_count
            cached_tags
            image { url }
            contributions(limit: 1) { author { name } }
            editions(where: {isbn_13: {_is_null: false}}, limit: 2) { isbn_13 }
          }
        }
      }
    }
    """
    out: List[Dict] = []
    seen_ids = set()
    for i in range(0, len(authors), 20):
        chunk = authors[i:i + 20]
        res = hc_graphql(query, {"names": chunk}, token=token, timeout=25)
        for arow in (((res or {}).get("data") or {}).get("authors") or []):
            for c in (arow.get("contributions") or []):
                bk = (c or {}).get("book")
                if not bk or not bk.get("id") or bk["id"] in seen_ids:
                    continue
                if int(bk.get("ratings_count") or 0) < 10:
                    continue
                seen_ids.add(bk["id"])
                normed = _normalize_hc_book(bk, taxonomy)
                if normed:
                    out.append(normed)
        time.sleep(0.25)
    return out


def fetch_openlibrary_subjects(taxonomy: Dict, *, per_subject: int = 80, offset: int = 0) -> List[Dict]:
    """Fetch balanced works across Open Library subjects (no API key required)."""
    out: List[Dict] = []
    seen_keys = set()
    for subj, fallback_genre, fallback_fic in OL_SUBJECT_BUCKETS:
        url = f"https://openlibrary.org/subjects/{urllib.parse.quote(subj)}.json?limit={per_subject}&offset={offset}"
        data = _http_get_json(url, timeout=18)
        works = (data or {}).get("works") or []
        for w in works:
            wkey = (w.get("key") or "").strip()
            title = (w.get("title") or "").strip()
            authors = w.get("authors") or []
            author = (authors[0].get("name") or "").strip() if authors and isinstance(authors[0], dict) else ""
            if not wkey or not title or not author or wkey in seen_keys:
                continue
            seen_keys.add(wkey)
            ol_id = wkey.rsplit("/", 1)[-1]
            cover_id = w.get("cover_id")
            cover_url = f"https://covers.openlibrary.org/b/id/{cover_id}-M.jpg" if cover_id else ""
            subjects = [str(s).strip() for s in (w.get("subject") or [])[:12] if str(s).strip()]
            ed_cnt = int(w.get("edition_count") or 1)
            item = {
                "catalog_id": f"cat:ol:{ol_id}",
                "title": title,
                "original_title": title,
                "author": author,
                "ol_work_key": wkey,
                "raw_tags": subjects + [subj.replace("_", " ")],
                "genres": subjects[:6],
                "hc_moods": [],
                "synopsis": "",
                "pages": None,
                "original_pub_year": int(w["first_publish_year"]) if w.get("first_publish_year") else None,
                "language": "en",
                "cover_url": cover_url,
                "ol_rating": None,
                "ol_ratings_count": ed_cnt,
                "popularity_score": round(math.log1p(ed_cnt) * 3.2, 3),
                "source": "openlibrary",
            }
            classify_book_taxonomy(item, taxonomy)
            if not item.get("primary_genre"):
                item["primary_genre"] = fallback_genre
            if item.get("is_fiction") is None:
                item["is_fiction"] = fallback_fic
            item["entity_key"] = primary_entity_key(item)
            out.append(item)
        time.sleep(0.15)
    return out


def persist_catalog_and_heuristics(
    index_db_path: str,
    catalog_items: List[Dict],
    *,
    library_db_path: Optional[str] = None,
    recompute_heuristics: bool = False,
) -> Dict:
    """Upsert catalog books and Layer 1 heuristic vectors (never overwriting llm/manual rows)."""
    init_index_db(index_db_path)
    conn = sqlite3.connect(index_db_path, timeout=20.0)
    conn.row_factory = sqlite3.Row
    inserted_cat = 0
    scored_heur = 0
    preserved_llm = 0
    try:
        existing_dims = {
            r["entity_key"]: (r["source"], r["version"], r["input_hash"])
            for r in conn.execute("SELECT entity_key, source, version, input_hash FROM book_dimensions").fetchall()
        }

        def _maybe_upsert_heuristic(book: Dict):
            nonlocal scored_heur, preserved_llm
            ekey = book.get("entity_key") or primary_entity_key(book)
            ihash = compute_input_hash(book)
            prev = existing_dims.get(ekey)
            if prev is not None:
                prev_src, prev_ver, prev_hash = prev
                if prev_src in ("llm", "manual"):
                    preserved_llm += 1
                    return
                if not recompute_heuristics and prev_ver == HEURISTIC_VERSION and prev_hash == ihash:
                    return
            vec, conf = compute_heuristic_vector(book)
            upsert_book_dimension(
                conn,
                ekey,
                vec,
                source="heuristic",
                model=HEURISTIC_VERSION,
                version=HEURISTIC_VERSION,
                confidence=conf,
                input_hash=ihash,
            )
            existing_dims[ekey] = ("heuristic", HEURISTIC_VERSION, ihash)
            scored_heur += 1

        for item in catalog_items:
            upsert_catalog_book(conn, item)
            inserted_cat += 1
            _maybe_upsert_heuristic(item)

        # Also pre-populate Layer 1 vectors for user's library books when library_db_path exists
        lib_scored = 0
        if library_db_path and os.path.isfile(library_db_path):
            lconn = sqlite3.connect(f"file:{library_db_path}?mode=ro", uri=True, timeout=10.0)
            lconn.row_factory = sqlite3.Row
            try:
                for row in lconn.execute("SELECT * FROM books").fetchall():
                    b = dict(row)
                    before = scored_heur
                    _maybe_upsert_heuristic(b)
                    if scored_heur > before:
                        lib_scored += 1
            finally:
                lconn.close()

        total_cat = conn.execute("SELECT COUNT(*) FROM catalog_books").fetchone()[0]
        total_dims = conn.execute("SELECT COUNT(*) FROM book_dimensions").fetchone()[0]
        llm_dims = conn.execute("SELECT COUNT(*) FROM book_dimensions WHERE source = 'llm'").fetchone()[0]
        meta_payload = {
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "catalog_books": int(total_cat),
            "book_dimensions": int(total_dims),
            "llm_dimensions": int(llm_dims),
            "heuristic_version": HEURISTIC_VERSION,
        }
        conn.execute(
            "INSERT OR REPLACE INTO index_meta (key, value) VALUES ('catalog_stats', ?)",
            (json.dumps(meta_payload, ensure_ascii=False),),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "catalog_processed": inserted_cat,
        "heuristics_written": scored_heur,
        "preserved_llm": preserved_llm,
        "total_catalog_books": int(total_cat),
        "total_dimensions": int(total_dims),
        "llm_dimensions": int(llm_dims),
    }


def main():
    parser = argparse.ArgumentParser(description="Construir o ampliar el catálogo general de BookDive (data/bookdive_index.db)")
    parser.add_argument("--db", default=DEFAULT_INDEX_DB_PATH, help="Ruta a bookdive_index.db")
    parser.add_argument("--library-db", default=os.path.join(DATA_DIR, "library.db"), help="Ruta a library.db del usuario")
    parser.add_argument("--source", choices=("hardcover", "openlibrary", "both"), default="both")
    parser.add_argument("--hc-limit", type=int, default=1200, help="Libros populares a importar de Hardcover")
    parser.add_argument("--ol-per-subject", type=int, default=75, help="Obras por tema en Open Library (28 temas)")
    parser.add_argument("--ol-offset", type=int, default=0, help="Desplazamiento para ampliar catálogo en pasadas sucesivas")
    parser.add_argument("--seed-from-library", action="store_true", help="Importar obras adicionales de autores ya presentes en tu biblioteca")
    parser.add_argument("--recompute-heuristics", action="store_true", help="Recalcular vectores Capa 1 (sin sobrescribir perfiles LLM)")
    args = parser.parse_args()

    taxonomy = load_json(os.path.join(CONFIG_DIR, "taxonomy.json"), {})
    collected: List[Dict] = []

    if args.source in ("hardcover", "both"):
        token = get_hardcover_token()
        if token:
            print(f"[BookDive Catalog] Consultando Hardcover GraphQL (objetivo: {args.hc_limit} libros populares)...")
            hc_items = fetch_hardcover_popular(token, taxonomy, limit=args.hc_limit)
            print(f"  -> {len(hc_items)} libros obtenidos desde Hardcover populares")
            collected.extend(hc_items)
            if args.seed_from_library:
                print("[BookDive Catalog] Ampliando con obras de autores de tu biblioteca en Hardcover...")
                auth_items = fetch_hardcover_library_authors(token, args.library_db, taxonomy)
                print(f"  -> {len(auth_items)} libros adicionales por autores de tu biblioteca")
                collected.extend(auth_items)
        else:
            print("[BookDive Catalog] Aviso: sin hardcover_token configurado; omitiendo Hardcover.")

    if args.source in ("openlibrary", "both"):
        print(f"[BookDive Catalog] Consultando Open Library ({len(OL_SUBJECT_BUCKETS)} temas × {args.ol_per_subject}, offset={args.ol_offset})...")
        ol_items = fetch_openlibrary_subjects(taxonomy, per_subject=args.ol_per_subject, offset=args.ol_offset)
        print(f"  -> {len(ol_items)} libros obtenidos desde Open Library")
        collected.extend(ol_items)

    stats = persist_catalog_and_heuristics(
        args.db,
        collected,
        library_db_path=args.library_db,
        recompute_heuristics=args.recompute_heuristics,
    )
    print(
        f"[BookDive Catalog] Listo -> {stats['total_catalog_books']} libros en catálogo · "
        f"{stats['total_dimensions']} perfiles dimensionales ({stats['llm_dimensions']} LLM, "
        f"{stats['heuristics_written']} heurísticos actualizados)."
    )


if __name__ == "__main__":
    main()
