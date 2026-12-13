"""BookDive — Explorador dimensional y grafo de similitud para Librotheca.

Motor local-first (librería estándar de Python) con dos capas de perfilado:
  - Capa 1 (inmediata / determinista): proyección heurística a 12 dimensiones
    continuas [-4, +4] usando taxonomía, moods de Hardcover, sinopsis bilingüe,
    extensión, época y señales comunitarias.
  - Capa 2 (incremental / LLM): lecturas desde `data/bookdive_index.db`
    (`book_dimensions` con source='llm' o 'manual') que prevalecen sobre Capa 1.

También unifica sin duplicados los libros de la biblioteca del usuario con el
catálogo general externo (`catalog_books` en `data/bookdive_index.db`).
"""

import hashlib
import heapq
import operator
from functools import lru_cache

from catalog import catalog, plain
import json
import math
import os
import re
import sqlite3
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence, Set, Tuple

_SUMPROD = getattr(math, "sumprod", None)


def _dot(a, b) -> float:
    if _SUMPROD is not None:
        return _SUMPROD(a, b)
    return sum(map(operator.mul, a, b))

APP_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(APP_DIR)
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
CONFIG_DIR = os.path.join(PROJECT_ROOT, "config")
DEFAULT_INDEX_DB_PATH = os.path.join(DATA_DIR, "bookdive_index.db")

HEURISTIC_VERSION = "h1.0"

DIMENSIONS: List[Dict] = [
    {
        "id": "complexity",
        "col": "d_complexity",
        "name": "Exigencia intelectual",
        "low": "Lectura ágil",
        "high": "Densa / exigente",
        "description": "Esfuerzo cognitivo, profundidad conceptual o complejidad estructural.",
    },
    {
        "id": "pacing",
        "col": "d_pacing",
        "name": "Ritmo",
        "low": "Pausado / contemplativo",
        "high": "Vertiginoso / adictivo",
        "description": "Velocidad narrativa, cadencia de escenas y sensación de avance.",
    },
    {
        "id": "darkness",
        "col": "d_darkness",
        "name": "Oscuridad y terror",
        "low": "Luminoso / reconfortante",
        "high": "Oscuro / inquietante / terror",
        "description": "Atmósfera tonal: desde lo cálido y esperanzador hasta lo sombrío o terrorífico.",
    },
    {
        "id": "speculative",
        "col": "d_speculative",
        "name": "Especulativo",
        "low": "Realista / cotidiano",
        "high": "Ciencia ficción / fantasía",
        "description": "Grado de alejamiento de la realidad mediante ciencia ficción, fantasía o lo extraño.",
    },
    {
        "id": "ideas",
        "col": "d_ideas",
        "name": "Ficción vs. Ideas",
        "low": "Narrativa pura",
        "high": "Ensayo / filosofía / divulgación",
        "description": "Equilibrio entre trama y personajes frente a ensayo, pensamiento o divulgación.",
    },
    {
        "id": "suspense",
        "col": "d_suspense",
        "name": "Intriga y tensión",
        "low": "Sin suspense",
        "high": "Thriller / misterio / crimen",
        "description": "Presencia de enigmas, investigaciones, tensión sostenida y giros.",
    },
    {
        "id": "social",
        "col": "d_social",
        "name": "Alcance social y político",
        "low": "Íntimo / individual",
        "high": "Social / político / sistémico",
        "description": "Escala del conflicto: esfera privada frente a poder, sociedad, política o historia.",
    },
    {
        "id": "emotion",
        "col": "d_emotion",
        "name": "Carga emocional y vínculos",
        "low": "Cerebral / distante",
        "high": "Emotivo / relacional",
        "description": "Centralidad de afectos, relaciones humanas, duelo, romance o empatía.",
    },
    {
        "id": "prose",
        "col": "d_prose",
        "name": "Estilo de prosa",
        "low": "Directo / transparente",
        "high": "Lírico / literario / experimental",
        "description": "Elaboración formal del lenguaje, musicalidad, simbolismo o experimentación.",
    },
    {
        "id": "adventure",
        "col": "d_adventure",
        "name": "Acción y aventura",
        "low": "Intimista / estático",
        "high": "Épico / viaje / acción",
        "description": "Escala física del relato: viajes, acción o epopeya frente a espacios interiores.",
    },
    {
        "id": "humor",
        "col": "d_humor",
        "name": "Humor e ironía",
        "low": "Serio / solemne",
        "high": "Irónico / satírico / divertido",
        "description": "Presencia de comedia, sátira, ingenio mordaz o ironía distanciada.",
    },
    {
        "id": "cult",
        "col": "d_cult",
        "name": "Culto y singularidad",
        "low": "Mainstream / consenso",
        "high": "De culto / raro / transgresor",
        "description": "Grado de rareza, estética marginal o estatus de culto frente al consenso masivo.",
    },
]

DIM_IDS: List[str] = [d["id"] for d in DIMENSIONS]
DIM_COLS: List[str] = [d["col"] for d in DIMENSIONS]
DIM_INDEX: Dict[str, int] = {d["id"]: i for i, d in enumerate(DIMENSIONS)}
DIM_BY_ID: Dict[str, Dict] = {d["id"]: d for d in DIMENSIONS}

HISTOGRAM_BINS = 17  # centers at -4.0, -3.5, ..., +4.0

FAVORITE_SHELF_NAMES = {
    "favoritos", "favorito", "favorites", "favorite", "favourites",
    "favourite", "top", "top-favorites", "all-time-favorites", "mis-favoritos",
}

INDEX_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS book_dimensions (
    entity_key TEXT PRIMARY KEY,
    d_complexity REAL NOT NULL DEFAULT 0.0,
    d_pacing REAL NOT NULL DEFAULT 0.0,
    d_darkness REAL NOT NULL DEFAULT 0.0,
    d_speculative REAL NOT NULL DEFAULT 0.0,
    d_ideas REAL NOT NULL DEFAULT 0.0,
    d_suspense REAL NOT NULL DEFAULT 0.0,
    d_social REAL NOT NULL DEFAULT 0.0,
    d_emotion REAL NOT NULL DEFAULT 0.0,
    d_prose REAL NOT NULL DEFAULT 0.0,
    d_adventure REAL NOT NULL DEFAULT 0.0,
    d_humor REAL NOT NULL DEFAULT 0.0,
    d_cult REAL NOT NULL DEFAULT 0.0,
    source TEXT NOT NULL DEFAULT 'heuristic',
    model TEXT DEFAULT '',
    version TEXT DEFAULT '',
    confidence REAL DEFAULT 0.5,
    rationale TEXT DEFAULT '',
    input_hash TEXT DEFAULT '',
    updated_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS catalog_books (
    catalog_id TEXT PRIMARY KEY,
    entity_key TEXT NOT NULL,
    title TEXT NOT NULL,
    original_title TEXT,
    author TEXT NOT NULL,
    isbn13 TEXT,
    goodreads_id TEXT,
    hc_book_id INTEGER,
    hc_slug TEXT,
    ol_work_key TEXT,
    primary_genre TEXT,
    genres TEXT DEFAULT '[]',
    is_fiction INTEGER,
    hc_moods TEXT DEFAULT '[]',
    synopsis TEXT DEFAULT '',
    pages INTEGER,
    original_pub_year INTEGER,
    language TEXT DEFAULT 'en',
    cover_url TEXT DEFAULT '',
    hc_rating REAL,
    hc_ratings_count INTEGER DEFAULT 0,
    ol_rating REAL,
    ol_ratings_count INTEGER DEFAULT 0,
    consensus_rating REAL,
    popularity_score REAL DEFAULT 0.0,
    norm_title_author TEXT NOT NULL,
    source TEXT DEFAULT 'hardcover',
    updated_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS index_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_bdim_source ON book_dimensions(source);
CREATE INDEX IF NOT EXISTS idx_cat_entity ON catalog_books(entity_key);
CREATE INDEX IF NOT EXISTS idx_cat_hc ON catalog_books(hc_book_id);
CREATE INDEX IF NOT EXISTS idx_cat_isbn13 ON catalog_books(isbn13);
CREATE INDEX IF NOT EXISTS idx_cat_norm ON catalog_books(norm_title_author);
CREATE INDEX IF NOT EXISTS idx_cat_genre ON catalog_books(primary_genre);
"""


# ---------------------------------------------------------------------------
# Normalization & identity helpers
# ---------------------------------------------------------------------------

def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def norm_text(text: str) -> str:
    s = _strip_accents(text).lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return " ".join(s.split())


def norm_title_core(title: str) -> str:
    t = re.sub(r"\([^)]*\)", " ", title or "")
    t = t.split(":", 1)[0]
    return norm_text(t)


def clean_isbn13(raw: Optional[str]) -> str:
    if not raw:
        return ""
    digits = re.sub(r"[^0-9Xx]", "", str(raw)).upper()
    return digits if len(digits) == 13 else ""


def author_last_name(author: Optional[str]) -> str:
    raw = (author or "").strip()
    if not raw:
        return ""
    if "," in raw:
        parts = [p.strip() for p in raw.split(",", 1)]
        cand = parts[0] or parts[1]
    else:
        tokens = norm_text(raw).split()
        cand = tokens[-1] if tokens else ""
    return norm_text(cand)


def make_title_author_fp(title: Optional[str], author: Optional[str]) -> str:
    tc = norm_title_core(title or "")
    al = author_last_name(author or "")
    if not tc:
        return ""
    return f"{tc}|{al}"


def canonical_entity_keys(book: Dict) -> List[str]:
    """Return ordered canonical keys for cross-matching and dimension lookup."""
    keys: List[str] = []
    hc_id = book.get("hc_book_id")
    if hc_id not in (None, "", 0, "0"):
        try:
            keys.append(f"hc:{int(hc_id)}")
        except (TypeError, ValueError):
            pass
    isbn13 = clean_isbn13(book.get("isbn13"))
    if isbn13:
        keys.append(f"isbn13:{isbn13}")
    gr_id = str(book.get("goodreads_id") or "").strip()
    if gr_id:
        keys.append(f"gr:{gr_id}")
    for tf in ("original_title", "title"):
        fp = make_title_author_fp(book.get(tf), book.get("author"))
        if fp and f"fp:{fp}" not in keys:
            keys.append(f"fp:{fp}")
    bid = str(book.get("id") or book.get("catalog_id") or "").strip()
    if bid:
        keys.append(f"id:{bid}")
    return keys


def primary_entity_key(book: Dict) -> str:
    keys = canonical_entity_keys(book)
    return keys[0] if keys else f"id:{book.get('id') or 'unknown'}"


def compute_input_hash(book: Dict) -> str:
    payload = "|".join([
        norm_text(book.get("title") or ""),
        norm_text(book.get("author") or ""),
        str(book.get("primary_genre") or ""),
        ",".join(sorted(str(g) for g in (book.get("genres") or []))),
        str(book.get("is_fiction")),
        ",".join(sorted(str(m) for m in (book.get("hc_moods") or []))),
        str(book.get("pages") or ""),
        str(book.get("original_pub_year") or book.get("year_published") or ""),
        (book.get("synopsis") or "")[:600].strip(),
    ])
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()[:16]


def is_favorite_book(book: Dict) -> bool:
    for s in (book.get("custom_shelves") or []):
        ns = norm_text(str(s))
        if ns in FAVORITE_SHELF_NAMES or ns.replace(" ", "-") in FAVORITE_SHELF_NAMES:
            return True
    return False


def _effective_rating(book: Dict) -> Optional[float]:
    dr = book.get("decimal_rating")
    mr = book.get("my_rating")
    val = dr if (dr is not None and float(dr) > 0) else (mr if (mr is not None and float(mr) > 0) else None)
    return round(float(val), 2) if val else None


def _community_rating_and_votes(book: Dict) -> Tuple[Optional[float], int]:
    hc_v = int(book.get("hc_ratings_count") or 0)
    ol_v = int(book.get("ol_ratings_count") or 0)
    gb_v = int(book.get("gb_ratings_count") or 0)
    votes = max(hc_v, ol_v, gb_v)
    for key in ("consensus_rating", "hc_rating", "average_rating", "ol_rating", "gb_rating"):
        v = book.get(key)
        if v is not None:
            try:
                fv = float(v)
                if fv > 0:
                    return round(fv, 2), votes
            except (TypeError, ValueError):
                pass
    return None, votes


def _parse_json_list(val) -> List[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str) and val.strip():
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except Exception:
            pass
    return []


# ---------------------------------------------------------------------------
# Layer 1: Deterministic Heuristic Dimensional Vectorizer [-4, +4]
# ---------------------------------------------------------------------------

# Base priors by macro-genre (config/taxonomy.json) and common raw genres.
# Order of values corresponds to DIM_IDS:
# [complexity, pacing, darkness, speculative, ideas, suspense, social, emotion, prose, adventure, humor, cult]
GENRE_PRIORS: Dict[str, Dict[str, float]] = {
    "ciencia ficcion": {
        "complexity": 0.9, "pacing": 0.4, "darkness": 0.4, "speculative": 3.2,
        "ideas": 0.2, "suspense": 0.4, "social": 0.9, "emotion": -0.5,
        "prose": -0.2, "adventure": 0.8, "humor": -0.3, "cult": 0.4,
    },
    "terror y horror cosmico": {
        "complexity": 0.3, "pacing": 0.5, "darkness": 3.3, "speculative": 2.0,
        "ideas": -1.3, "suspense": 2.2, "social": -0.4, "emotion": -0.3,
        "prose": 0.5, "adventure": -0.2, "humor": -1.6, "cult": 1.4,
    },
    "fantasia": {
        "complexity": 0.2, "pacing": 0.6, "darkness": 0.2, "speculative": 3.3,
        "ideas": -1.6, "suspense": 0.5, "social": 0.2, "emotion": 0.3,
        "prose": 0.2, "adventure": 2.4, "humor": -0.1, "cult": -0.2,
    },
    "thriller misterio y policiaca": {
        "complexity": -0.3, "pacing": 2.3, "darkness": 1.3, "speculative": -1.8,
        "ideas": -1.7, "suspense": 3.2, "social": 0.3, "emotion": -0.2,
        "prose": -1.1, "adventure": 0.9, "humor": -0.7, "cult": -0.7,
    },
    "ficcion literaria y contemporanea": {
        "complexity": 0.7, "pacing": -0.8, "darkness": 0.1, "speculative": -1.7,
        "ideas": -0.6, "suspense": -0.8, "social": 0.5, "emotion": 1.4,
        "prose": 1.6, "adventure": -1.3, "humor": 0.1, "cult": 0.2,
    },
    "clasicos y literatura universal": {
        "complexity": 1.5, "pacing": -1.0, "darkness": 0.4, "speculative": -1.0,
        "ideas": 0.1, "suspense": -0.4, "social": 1.1, "emotion": 1.0,
        "prose": 2.2, "adventure": -0.3, "humor": -0.2, "cult": 0.3,
    },
    "relatos y cuentos": {
        "complexity": 0.5, "pacing": 0.3, "darkness": 0.3, "speculative": 0.6,
        "ideas": -0.5, "suspense": 0.2, "social": 0.0, "emotion": 0.4,
        "prose": 1.3, "adventure": -0.5, "humor": 0.3, "cult": 0.9,
    },
    "filosofia": {
        "complexity": 2.8, "pacing": -2.1, "darkness": 0.3, "speculative": -1.4,
        "ideas": 3.4, "suspense": -2.4, "social": 1.4, "emotion": -1.4,
        "prose": 1.1, "adventure": -2.4, "humor": -1.1, "cult": 1.0,
    },
    "psicologia y ciencia cognitiva": {
        "complexity": 1.7, "pacing": -1.1, "darkness": -0.1, "speculative": -2.2,
        "ideas": 3.0, "suspense": -2.0, "social": 0.6, "emotion": -0.4,
        "prose": -0.5, "adventure": -2.2, "humor": -0.8, "cult": -0.1,
    },
    "ciencia y divulgacion": {
        "complexity": 1.6, "pacing": -0.9, "darkness": -0.4, "speculative": -1.5,
        "ideas": 3.2, "suspense": -2.1, "social": 0.5, "emotion": -1.5,
        "prose": -0.6, "adventure": -1.7, "humor": -0.4, "cult": -0.2,
    },
    "politica economia y sociedad": {
        "complexity": 1.8, "pacing": -1.2, "darkness": 0.6, "speculative": -2.3,
        "ideas": 3.2, "suspense": -1.8, "social": 3.3, "emotion": -1.0,
        "prose": -0.3, "adventure": -2.2, "humor": -0.7, "cult": 0.4,
    },
    "historia y memorias": {
        "complexity": 1.0, "pacing": -0.7, "darkness": 0.5, "speculative": -2.5,
        "ideas": 2.4, "suspense": -1.1, "social": 2.3, "emotion": 0.4,
        "prose": 0.3, "adventure": -0.6, "humor": -0.8, "cult": -0.3,
    },
    # Secondary / English raw tags often present in catalog_books
    "science fiction": {"speculative": 3.1, "ideas": 0.2, "complexity": 0.8, "adventure": 0.7},
    "dystopian": {"speculative": 2.4, "darkness": 1.8, "social": 2.5, "suspense": 1.0},
    "cyberpunk": {"speculative": 2.8, "darkness": 1.6, "social": 1.8, "pacing": 1.2, "cult": 1.0},
    "space opera": {"speculative": 3.2, "adventure": 2.5, "pacing": 1.3, "social": 0.8},
    "horror": {"darkness": 3.2, "suspense": 2.0, "humor": -1.4},
    "cosmic horror": {"darkness": 3.5, "speculative": 2.5, "cult": 2.0, "prose": 1.1},
    "weird fiction": {"darkness": 2.0, "speculative": 2.4, "cult": 2.6, "prose": 1.5},
    "fantasy": {"speculative": 3.2, "adventure": 2.1, "ideas": -1.5},
    "dark fantasy": {"speculative": 3.0, "darkness": 2.2, "adventure": 1.8},
    "magical realism": {"speculative": 1.5, "prose": 2.2, "emotion": 1.0, "social": 0.8},
    "thriller": {"suspense": 3.2, "pacing": 2.4, "darkness": 1.3, "prose": -1.0},
    "mystery": {"suspense": 3.0, "pacing": 1.5, "ideas": -1.3},
    "crime": {"suspense": 2.6, "darkness": 1.6, "social": 0.8},
    "romance": {"emotion": 2.8, "darkness": -1.3, "pacing": 0.8, "ideas": -1.7, "cult": -1.3},
    "humor": {"humor": 3.0, "darkness": -1.2, "pacing": 0.8},
    "satire": {"humor": 2.6, "social": 2.1, "ideas": 0.8, "prose": 0.6},
    "historical fiction": {"social": 1.6, "speculative": -2.0, "adventure": 0.4, "prose": 0.6},
    "literary fiction": {"prose": 2.0, "complexity": 1.1, "pacing": -0.9, "emotion": 1.1},
    "classics": {"complexity": 1.5, "prose": 2.1, "social": 0.9},
    "philosophy": {"ideas": 3.3, "complexity": 2.7, "pacing": -2.0, "adventure": -2.2},
    "psychology": {"ideas": 2.8, "complexity": 1.5, "speculative": -2.1},
    "science": {"ideas": 3.1, "complexity": 1.6, "emotion": -1.4},
    "politics": {"social": 3.3, "ideas": 3.0, "complexity": 1.5},
    "economics": {"social": 2.8, "ideas": 3.0, "complexity": 1.8, "emotion": -1.5},
    "history": {"social": 2.4, "ideas": 2.5, "speculative": -2.4},
    "memoir": {"emotion": 1.8, "ideas": 1.4, "social": 0.5, "speculative": -2.5},
    "biography": {"ideas": 2.1, "social": 1.4, "speculative": -2.5},
    "poetry": {"prose": 3.2, "emotion": 1.8, "pacing": -1.8, "adventure": -2.2, "cult": 1.1},
    "adventure": {"adventure": 2.8, "pacing": 1.7, "ideas": -1.4},
    "young adult": {"complexity": -1.5, "pacing": 1.6, "emotion": 1.1, "cult": -1.4},
}

MOOD_WEIGHTS: Dict[str, Dict[str, float]] = {
    "challenging": {"complexity": 2.1, "pacing": -0.7, "prose": 0.6, "cult": 0.5},
    "reflective": {"complexity": 0.9, "pacing": -1.5, "ideas": 1.1, "prose": 0.8, "adventure": -0.9},
    "mysterious": {"suspense": 2.1, "darkness": 0.8, "speculative": 0.4, "pacing": 0.5},
    "dark": {"darkness": 2.4, "humor": -1.0, "suspense": 0.7, "cult": 0.4},
    "emotional": {"emotion": 2.3, "prose": 0.5, "ideas": -0.5},
    "tense": {"suspense": 2.2, "pacing": 1.7, "darkness": 1.1},
    "inspiring": {"darkness": -1.6, "emotion": 1.1, "ideas": 0.5, "social": 0.4},
    "adventurous": {"adventure": 2.4, "pacing": 1.5, "darkness": -0.4},
    "informative": {"ideas": 2.4, "complexity": 0.9, "suspense": -1.1, "adventure": -1.0},
    "sad": {"emotion": 1.9, "darkness": 1.2, "humor": -1.3, "pacing": -0.6},
    "hopeful": {"darkness": -1.9, "emotion": 1.0, "humor": 0.2},
    "funny": {"humor": 2.8, "darkness": -1.2, "pacing": 0.7},
    "lighthearted": {"darkness": -2.2, "complexity": -1.3, "humor": 1.5, "pacing": 0.8},
    "relaxing": {"pacing": -1.6, "darkness": -1.7, "suspense": -1.6, "complexity": -0.8},
    # Extra tags sometimes present in Hardcover / OpenLibrary
    "scary": {"darkness": 2.8, "suspense": 1.8, "humor": -1.4},
    "creepy": {"darkness": 2.5, "suspense": 1.5, "cult": 0.9},
    "bleak": {"darkness": 2.4, "social": 0.8, "humor": -1.2},
    "thought-provoking": {"complexity": 1.5, "ideas": 1.4, "social": 0.8},
    "fast-paced": {"pacing": 2.4, "suspense": 0.8, "adventure": 0.7},
    "slow-paced": {"pacing": -2.2, "prose": 0.7},
    "witty": {"humor": 2.0, "prose": 0.7},
    "romantic": {"emotion": 2.4, "darkness": -1.0},
    "epic": {"adventure": 2.5, "social": 0.7, "complexity": 0.5},
}

# Bilingual (ES + EN) lexical cues per dimension: list of (pattern, weight)
LEXICAL_CUES: Dict[str, List[Tuple[str, float]]] = {
    "complexity": [
        (r"\b(filosof|epistemolog|ontolog|metafisic|fenomenolog|dialectic|cuantic|quantum|neurocienc|cognitive|treatise|tratado|hermetic|laberint|labyrinth|nonlinear|polyphon|erudit|academic|rigor)\w*", 0.9),
        (r"\b(postmodern|metaficcion|metafiction|stream of consciousness|flujo de conciencia|denso|dense|complej|complex|intricate|theoretical|teoric)\w*", 0.7),
        (r"\b(liger|lighthearted|cozy|easy read|ameno|entretenid|juvenil|young adult|divertid|sencill)\w*", -0.8),
    ],
    "pacing": [
        (r"\b(trepidant|frenetic|vertiginos|page[- ]turner|relentless|fast[- ]paced|adictiv|contrarreloj|race against time|persecucion|chase|thrilling|explosive)\w*", 1.1),
        (r"\b(contemplativ|pausad|slow[- ]burn|meditativ|quiet|seren|slower|leisurely|introspectiv|melancolic|silencio|stillness)\w*", -1.0),
    ],
    "darkness": [
        (r"\b(horror|terror|lovecraft|cosmic horror|pesadilla|nightmare|macabr|siniestr|grotesc|abyss|abismo|monstru|demon|vampir|zombie|haunted|maldicion|curse|occult|ocultism|eldritch|uncanny|inquietant|escalofriant|brutal|bleak|grimdark|desesperacion|despair|apocalip|distopi|dystopi)\w*", 1.1),
        (r"\b(reconfortant|heartwarming|uplifting|cozy|esperanz|hopeful|luminos|tierno|warmth|joyful|alegria|optimis|comforting|charming|encantador)\w*", -1.1),
    ],
    "speculative": [
        (r"\b(nave espacial|spaceship|starship|galax|alien|extraterrestre|robot|android|cyborg|inteligencia artificial|cyberpunk|viaje en el tiempo|time travel|multivers|dimension|planeta|planet|coloniz|mars|marte|terraform|post[- ]apocalip|distopi|dystopi)\w*", 1.1),
        (r"\b(magia|magic|hechiz|sorcer|dragon|elfo|wizard|mago|reino|kingdom|profecia|prophecy|espada|sword|mitolog|mytholog|fantasm|ghost|vampir|supernatural|sobrenatural|realismo magico|magical realism)\w*", 1.0),
        (r"\b(cotidian|everyday life|autobiograf|biograf|biography|memoir|memorias|periodismo|journalism|reportaje|nonfiction|no ficcion|documentad)\w*", -0.9),
    ],
    "ideas": [
        (r"\b(ensayo|essay|filosof|philosoph|teoria|theory|ciencia|science|divulgacion|evolucion|evolution|biologia|biology|fisica|physics|neurociencia|neuroscience|psicologia|psychology|sociologia|sociology|economia|economics|capitalismo|capitalism|marxism|etica|ethics|conciencia|consciousness|manifiesto|manifesto|investigacion|research)\w*", 1.1),
        (r"\b(novela|novel|protagonista|heroe|heroine|trama|plot|aventura|romance|detective|asesino|murderer)\w*", -0.5),
    ],
    "suspense": [
        (r"\b(asesinato|murder|crimen|crime|detective|inspector|policia|police|misterio|mystery|thriller|suspense|conspiracion|conspiracy|espia|spy|espionage|secuestro|kidnap|desaparicion|disappearance|secreto|secret|enigma|investigacion|investigation|noir|sospechos|suspect|thrilling)\w*", 1.1),
    ],
    "social": [
        (r"\b(politic|sociedad|society|social|capitalism|neoliberal|marx|clase|class struggle|revolucion|revolution|guerra|war|imperio|empire|colonial|dictadura|dictatorship|totalitar|fascis|democracia|democracy|estado|state|poder|power|sistema|systemic|feminis|desigualdad|inequality|historia|history|economia|economy|distopia|dystopia|vigilancia|surveillance|ecolog|climatic)\w*", 1.0),
        (r"\b(intimo|intimate|familia|family|matrimonio|marriage|infancia|childhood|soledad|solitude|diario personal|domestic)\w*", -0.5),
    ],
    "emotion": [
        (r"\b(amor|love|romance|pasion|passion|corazon|heart|duelo|grief|perdida|loss|amistad|friendship|familia|family|madre|padre|hermano|ternura|tenderness|emocion|emotional|conmovedor|moving|lagrimas|tears|intimidad|intimacy|vinculo|bond|melancolia|nostalgia)\w*", 0.9),
        (r"\b(frio|cold|clinico|clinical|analitico|analytical|matematic|abstracto|abstract|impersonal|algoritm|tecnico|technical)\w*", -0.8),
    ],
    "prose": [
        (r"\b(liric|lyrical|poetic|poetica|poesia|poetry|evocador|evocative|hipnotic|hypnotic|barroc|baroque|experimental|vanguardia|avant[- ]garde|estilistic|luminous prose|prosa|metafor|simbolic|symbolic|elegiac|surreal|oniric|dreamlike|literario|literary)\w*", 1.1),
        (r"\b(directo|fast[- ]paced|pulp|bestseller|page[- ]turner|sencillo|plain|accessible|accesible|manual|guia practica|how[- ]to)\w*", -0.8),
    ],
    "adventure": [
        (r"\b(aventura|adventure|epico|epic|epopeya|quest|busqueda|expedicion|expedition|viaje|journey|odisea|odyssey|batalla|battle|guerra|war|espada|sword|explora|frontier|frontera|supervivencia|survival|pirata|pirate|mision|mission|escape|fuga|action|accion)\w*", 1.0),
        (r"\b(habitacion|room|salon|interior|introspectiv|ensayo|essay|tratado|monologo|meditacion|quiet|estatico)\w*", -0.7),
    ],
    "humor": [
        (r"\b(humor|comedia|comedy|comic|satir|ironic|ironia|parodia|parody|absurd|hilarant|hilarious|divertid|funny|witty|ingenios|sarcas|burla|grotescamente divertido|picaresc|farce|farsa)\w*", 1.2),
        (r"\b(solemne|solemn|tragico|tragic|desgarrador|harrowing|brutal|sombr|grim)\w*", -0.6),
    ],
    "cult": [
        (r"\b(de culto|cult classic|transgresor|transgressive|subversiv|weird|bizarre|surreal|experimental|avant[- ]garde|vanguardia|maldit|underground|marginal|extrano|strange|uncanny|peculiar|inclasificable|unclassifiable|delirant|hallucinatory|alucinatori|nihilis)\w*", 1.2),
        (r"\b(bestseller|fenomeno editorial|new york times|exito de ventas|millones de ejemplares|superventas|blockbuster|mainstream)\w*", -1.0),
    ],
}

# Distinctive author signature priors (additive, gentle)
AUTHOR_STYLE_PRIORS: Dict[str, Dict[str, float]] = {
    "h p lovecraft": {"darkness": 2.4, "speculative": 1.6, "prose": 1.4, "cult": 1.8, "humor": -1.2},
    "thomas ligotti": {"darkness": 2.8, "prose": 1.8, "cult": 2.8, "ideas": 1.2, "humor": -1.2},
    "jorge luis borges": {"complexity": 2.0, "ideas": 1.6, "prose": 2.4, "speculative": 1.5, "cult": 1.6, "pacing": -0.8},
    "franz kafka": {"darkness": 1.6, "social": 1.4, "prose": 1.8, "cult": 1.8, "humor": 0.6, "speculative": 1.0},
    "ursula k le guin": {"ideas": 1.2, "social": 1.8, "prose": 1.6, "speculative": 2.0, "complexity": 1.1},
    "peter watts": {"complexity": 2.4, "darkness": 2.0, "speculative": 2.4, "emotion": -1.6, "cult": 2.0},
    "greg egan": {"complexity": 2.6, "ideas": 1.8, "speculative": 2.5, "emotion": -1.5, "cult": 1.8},
    "ted chiang": {"complexity": 1.8, "ideas": 1.8, "speculative": 2.2, "prose": 1.2, "emotion": 0.6},
    "terry pratchett": {"humor": 2.8, "speculative": 2.0, "social": 1.4, "darkness": -1.2},
    "douglas adams": {"humor": 3.0, "speculative": 2.2, "darkness": -1.4, "pacing": 1.0},
    "brandon sanderson": {"speculative": 2.4, "adventure": 2.2, "pacing": 1.2, "prose": -0.8, "cult": -1.5},
    "cormac mccarthy": {"darkness": 2.4, "prose": 2.2, "social": 0.6, "humor": -1.6, "cult": 0.8},
    "thomas pynchon": {"complexity": 2.8, "prose": 2.4, "humor": 1.4, "social": 1.6, "cult": 2.4},
    "roberto bolano": {"prose": 2.0, "complexity": 1.4, "darkness": 1.0, "cult": 1.8, "social": 1.0},
    "mariana enriquez": {"darkness": 2.4, "social": 1.5, "prose": 1.2, "cult": 1.2},
    "samanta schweblin": {"darkness": 1.8, "suspense": 1.5, "prose": 1.4, "cult": 1.5},
    "fiodor dostoievski": {"complexity": 2.0, "darkness": 1.6, "emotion": 1.8, "ideas": 1.5, "social": 1.2},
    "fyodor dostoevsky": {"complexity": 2.0, "darkness": 1.6, "emotion": 1.8, "ideas": 1.5, "social": 1.2},
    "george orwell": {"social": 2.6, "darkness": 1.6, "ideas": 1.4, "prose": -0.4},
    "mark fisher": {"ideas": 2.4, "social": 2.4, "darkness": 1.4, "cult": 2.2, "complexity": 1.6},
    "byung chul han": {"ideas": 2.6, "social": 2.2, "complexity": 1.6, "pacing": -1.2},
    "stephen king": {"darkness": 2.0, "suspense": 1.8, "pacing": 1.3, "cult": -1.6},
    "agatha christie": {"suspense": 2.6, "pacing": 1.2, "complexity": -0.6, "darkness": 0.2, "cult": -1.5},
    "jeff vandermeer": {"speculative": 2.2, "darkness": 1.8, "prose": 1.6, "cult": 2.2},
    "china mieville": {"speculative": 2.4, "social": 1.8, "prose": 1.8, "cult": 2.2, "complexity": 1.6},
    "octavia e butler": {"speculative": 2.0, "social": 2.2, "darkness": 1.4, "emotion": 0.8},
    "liu cixin": {"speculative": 2.6, "complexity": 1.8, "ideas": 1.4, "emotion": -1.2, "adventure": 1.0},
    "cixin liu": {"speculative": 2.6, "complexity": 1.8, "ideas": 1.4, "emotion": -1.2, "adventure": 1.0},
}

_COMPILED_CUES: Dict[str, List[Tuple[re.Pattern, float]]] = {
    dim: [(re.compile(pat, re.IGNORECASE), w) for pat, w in pairs]
    for dim, pairs in LEXICAL_CUES.items()
}


def _soft_clamp_4(val: float) -> float:
    """Smoothly map raw scores to [-4.0, +4.0] without flat saturation."""
    return round(4.0 * math.tanh(val / 3.5), 2)


def compute_heuristic_vector(book: Dict) -> Tuple[List[float], float]:
    """Deterministically project a book into the 12 BookDive dimensions [-4, +4].

    Returns (vector_12, confidence_0_to_1).
    """
    acc = [0.0] * len(DIMENSIONS)
    signals = 0.0

    # 1. Macro-genre & secondary genres
    pg = norm_text(book.get("primary_genre") or "")
    genres_raw = _parse_json_list(book.get("genres"))
    applied_genre = False
    if pg and pg in GENRE_PRIORS:
        for dim_id, w in GENRE_PRIORS[pg].items():
            acc[DIM_INDEX[dim_id]] += w * 1.0
        applied_genre = True
        signals += 0.26

    sec_hits = 0
    for g in genres_raw:
        ng = norm_text(g)
        if not ng or ng == pg:
            continue
        if ng in GENRE_PRIORS:
            weight = 0.42 if applied_genre else 0.75
            for dim_id, w in GENRE_PRIORS[ng].items():
                acc[DIM_INDEX[dim_id]] += w * weight
            sec_hits += 1
            if sec_hits >= 3:
                break
    if sec_hits:
        signals += 0.10

    # 2. Fiction vs non-fiction anchor
    is_fic = book.get("is_fiction")
    if is_fic is not None:
        if int(is_fic) == 0:
            acc[DIM_INDEX["ideas"]] += 2.1
            acc[DIM_INDEX["speculative"]] -= 1.3
            acc[DIM_INDEX["suspense"]] -= 0.7
            acc[DIM_INDEX["adventure"]] -= 0.8
        else:
            acc[DIM_INDEX["ideas"]] -= 0.9
        signals += 0.08

    # 3. Hardcover moods (strong granular signal)
    moods = [norm_text(m).replace(" ", "-") for m in _parse_json_list(book.get("hc_moods"))]
    mood_hits = 0
    for idx, m in enumerate(moods[:6]):
        mw = MOOD_WEIGHTS.get(m) or MOOD_WEIGHTS.get(m.replace("-", " "))
        if mw:
            decay = max(0.55, 1.0 - idx * 0.1)
            for dim_id, w in mw.items():
                acc[DIM_INDEX[dim_id]] += w * 0.65 * decay
            mood_hits += 1
    if mood_hits:
        signals += min(0.24, 0.09 + mood_hits * 0.04)

    # 4. Bilingual lexical cues (synopsis + title + custom shelves)
    shelves_txt = " ".join(_parse_json_list(book.get("custom_shelves")))
    synopsis = (book.get("synopsis") or "").strip()
    corpus_txt = _strip_accents(f"{book.get('title') or ''} {book.get('original_title') or ''} {shelves_txt} {synopsis[:2200]}")
    lex_hits = 0
    if len(corpus_txt.strip()) >= 8:
        for dim_id, patterns in _COMPILED_CUES.items():
            dim_raw = 0.0
            for pat, w in patterns:
                matches = pat.findall(corpus_txt)
                if matches:
                    # Diminishing returns for repeated words in long synopses
                    dim_raw += w * min(2.2, 1.0 + 0.45 * math.log1p(len(matches) - 1))
                    lex_hits += 1
            if dim_raw != 0.0:
                acc[DIM_INDEX[dim_id]] += 1.65 * math.tanh(dim_raw / 1.8)
    if len(synopsis) >= 80:
        signals += 0.20 if lex_hits >= 2 else 0.12
    elif lex_hits:
        signals += 0.06

    # 5. Author style prior (gentle)
    auth_norm = norm_text(book.get("author") or "")
    if auth_norm in AUTHOR_STYLE_PRIORS:
        for dim_id, w in AUTHOR_STYLE_PRIORS[auth_norm].items():
            acc[DIM_INDEX[dim_id]] += w * 0.55
        signals += 0.08

    # 6. Quantitative signals (pages, era, popularity / cult)
    pages = book.get("pages")
    if pages:
        try:
            pg_i = int(pages)
            if pg_i > 0:
                signals += 0.05
                if pg_i >= 650:
                    acc[DIM_INDEX["complexity"]] += 0.75
                    acc[DIM_INDEX["pacing"]] -= 0.55
                    acc[DIM_INDEX["adventure"]] += 0.55
                elif pg_i >= 450:
                    acc[DIM_INDEX["complexity"]] += 0.35
                    acc[DIM_INDEX["pacing"]] -= 0.2
                    acc[DIM_INDEX["adventure"]] += 0.25
                elif pg_i <= 160:
                    acc[DIM_INDEX["complexity"]] -= 0.45
                    acc[DIM_INDEX["pacing"]] += 0.55
                    acc[DIM_INDEX["adventure"]] -= 0.35
                elif pg_i <= 240:
                    acc[DIM_INDEX["pacing"]] += 0.25
        except (TypeError, ValueError):
            pass

    pub_year = book.get("original_pub_year") or book.get("year_published")
    if pub_year:
        try:
            yr = int(pub_year)
            if 1000 <= yr <= 2100:
                signals += 0.04
                if yr < 1920:
                    acc[DIM_INDEX["prose"]] += 0.9
                    acc[DIM_INDEX["complexity"]] += 0.5
                    acc[DIM_INDEX["pacing"]] -= 0.45
                elif yr < 1965:
                    acc[DIM_INDEX["prose"]] += 0.4
                    acc[DIM_INDEX["complexity"]] += 0.2
                elif yr >= 2015:
                    acc[DIM_INDEX["pacing"]] += 0.2
        except (TypeError, ValueError):
            pass

    ext_rating, votes = _community_rating_and_votes(book)
    if votes > 0 or ext_rating is not None:
        signals += 0.05
        if votes >= 5000:
            acc[DIM_INDEX["cult"]] -= 1.8
        elif votes >= 1500:
            acc[DIM_INDEX["cult"]] -= 1.1
        elif votes >= 400:
            acc[DIM_INDEX["cult"]] -= 0.35
        elif 0 < votes <= 60:
            acc[DIM_INDEX["cult"]] += 0.85
            if ext_rating is not None and ext_rating >= 4.0:
                acc[DIM_INDEX["cult"]] += 0.55
        elif 60 < votes <= 180 and ext_rating is not None and ext_rating >= 4.15:
            acc[DIM_INDEX["cult"]] += 0.45

    vector = [_soft_clamp_4(v) for v in acc]
    confidence = round(min(0.92, max(0.28, 0.24 + signals)), 2)
    return vector, confidence


# ---------------------------------------------------------------------------
# Secondary SQLite index (`data/bookdive_index.db`)
# ---------------------------------------------------------------------------

def init_index_db(db_path: str = DEFAULT_INDEX_DB_PATH) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15.0)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.executescript(INDEX_SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


def upsert_book_dimension(
    conn: sqlite3.Connection,
    entity_key: str,
    vector: Sequence[float],
    *,
    source: str = "heuristic",
    model: str = "",
    version: str = HEURISTIC_VERSION,
    confidence: float = 0.6,
    rationale: str = "",
    input_hash: str = "",
) -> None:
    if len(vector) != len(DIMENSIONS):
        raise ValueError(f"Expected {len(DIMENSIONS)} dimension values, got {len(vector)}")
    clamped = [round(max(-4.0, min(4.0, float(v))), 2) for v in vector]
    cols = ", ".join(DIM_COLS)
    placeholders = ", ".join(["?"] * len(DIM_COLS))
    conn.execute(
        f"""
        INSERT INTO book_dimensions (
            entity_key, {cols}, source, model, version, confidence, rationale, input_hash, updated_at
        ) VALUES (?, {placeholders}, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(entity_key) DO UPDATE SET
            {", ".join(f"{c} = excluded.{c}" for c in DIM_COLS)},
            source = excluded.source,
            model = excluded.model,
            version = excluded.version,
            confidence = excluded.confidence,
            rationale = excluded.rationale,
            input_hash = excluded.input_hash,
            updated_at = excluded.updated_at
        """,
        (entity_key, *clamped, source, model, version, float(confidence), rationale or "", input_hash or "", _now_utc_iso()),
    )


def upsert_catalog_book(conn: sqlite3.Connection, book: Dict) -> None:
    title = (book.get("title") or "").strip()
    author = (book.get("author") or "").strip() or "Autor desconocido"
    if not title:
        return
    ekey = book.get("entity_key") or primary_entity_key(book)
    cid = book.get("catalog_id") or f"cat:{ekey}"
    norm_ta = make_title_author_fp(title, author) or norm_text(title)
    genres = _parse_json_list(book.get("genres"))
    moods = _parse_json_list(book.get("hc_moods"))
    conn.execute(
        """
        INSERT INTO catalog_books (
            catalog_id, entity_key, title, original_title, author, isbn13, goodreads_id,
            hc_book_id, hc_slug, ol_work_key, primary_genre, genres, is_fiction,
            hc_moods, synopsis, pages, original_pub_year, language, cover_url,
            hc_rating, hc_ratings_count, ol_rating, ol_ratings_count, consensus_rating,
            popularity_score, norm_title_author, source, updated_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(catalog_id) DO UPDATE SET
            entity_key = excluded.entity_key,
            title = excluded.title,
            original_title = COALESCE(excluded.original_title, catalog_books.original_title),
            author = excluded.author,
            isbn13 = COALESCE(NULLIF(excluded.isbn13, ''), catalog_books.isbn13),
            goodreads_id = COALESCE(NULLIF(excluded.goodreads_id, ''), catalog_books.goodreads_id),
            hc_book_id = COALESCE(excluded.hc_book_id, catalog_books.hc_book_id),
            hc_slug = COALESCE(NULLIF(excluded.hc_slug, ''), catalog_books.hc_slug),
            ol_work_key = COALESCE(NULLIF(excluded.ol_work_key, ''), catalog_books.ol_work_key),
            primary_genre = COALESCE(NULLIF(excluded.primary_genre, ''), catalog_books.primary_genre),
            genres = CASE WHEN excluded.genres != '[]' THEN excluded.genres ELSE catalog_books.genres END,
            is_fiction = COALESCE(excluded.is_fiction, catalog_books.is_fiction),
            hc_moods = CASE WHEN excluded.hc_moods != '[]' THEN excluded.hc_moods ELSE catalog_books.hc_moods END,
            synopsis = CASE WHEN length(excluded.synopsis) > length(COALESCE(catalog_books.synopsis, '')) THEN excluded.synopsis ELSE catalog_books.synopsis END,
            pages = COALESCE(excluded.pages, catalog_books.pages),
            original_pub_year = COALESCE(excluded.original_pub_year, catalog_books.original_pub_year),
            language = COALESCE(NULLIF(excluded.language, ''), catalog_books.language),
            cover_url = COALESCE(NULLIF(excluded.cover_url, ''), catalog_books.cover_url),
            hc_rating = COALESCE(excluded.hc_rating, catalog_books.hc_rating),
            hc_ratings_count = MAX(COALESCE(excluded.hc_ratings_count, 0), COALESCE(catalog_books.hc_ratings_count, 0)),
            ol_rating = COALESCE(excluded.ol_rating, catalog_books.ol_rating),
            ol_ratings_count = MAX(COALESCE(excluded.ol_ratings_count, 0), COALESCE(catalog_books.ol_ratings_count, 0)),
            consensus_rating = COALESCE(excluded.consensus_rating, catalog_books.consensus_rating),
            popularity_score = MAX(COALESCE(excluded.popularity_score, 0.0), COALESCE(catalog_books.popularity_score, 0.0)),
            norm_title_author = excluded.norm_title_author,
            source = excluded.source,
            updated_at = excluded.updated_at
        """,
        (
            cid,
            ekey,
            title,
            book.get("original_title"),
            author,
            clean_isbn13(book.get("isbn13")) or None,
            str(book.get("goodreads_id") or "").strip() or None,
            int(book["hc_book_id"]) if book.get("hc_book_id") not in (None, "", 0) else None,
            book.get("hc_slug") or None,
            book.get("ol_work_key") or None,
            book.get("primary_genre") or None,
            json.dumps(genres, ensure_ascii=False),
            int(book["is_fiction"]) if book.get("is_fiction") is not None else None,
            json.dumps(moods, ensure_ascii=False),
            (book.get("synopsis") or "").strip(),
            int(book["pages"]) if book.get("pages") not in (None, "", 0) else None,
            int(book["original_pub_year"]) if book.get("original_pub_year") not in (None, "", 0) else None,
            (book.get("language") or "en").strip().lower()[:5],
            (book.get("cover_url") or "").strip(),
            float(book["hc_rating"]) if book.get("hc_rating") else None,
            int(book.get("hc_ratings_count") or 0),
            float(book["ol_rating"]) if book.get("ol_rating") else None,
            int(book.get("ol_ratings_count") or 0),
            float(book["consensus_rating"]) if book.get("consensus_rating") else None,
            float(book.get("popularity_score") or 0.0),
            norm_ta,
            book.get("source") or "hardcover",
            _now_utc_iso(),
        ),
    )


def load_index_data(db_path: str = DEFAULT_INDEX_DB_PATH) -> Tuple[Dict[str, Dict], List[Dict], Dict]:
    """Read book_dimensions, catalog_books, and index_meta strictly read-only."""
    if not db_path or not os.path.isfile(db_path):
        return {}, [], {}
    dims_by_key: Dict[str, Dict] = {}
    catalog: List[Dict] = []
    meta: Dict = {}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "book_dimensions" in tables:
            cols_sql = ", ".join(DIM_COLS)
            for row in conn.execute(
                f"SELECT entity_key, {cols_sql}, source, model, version, confidence, rationale, input_hash, updated_at FROM book_dimensions"
            ).fetchall():
                vec = [round(max(-4.0, min(4.0, float(row[c] or 0.0))), 2) for c in DIM_COLS]
                dims_by_key[row["entity_key"]] = {
                    "vector": vec,
                    "source": row["source"] or "heuristic",
                    "model": row["model"] or "",
                    "version": row["version"] or "",
                    "confidence": float(row["confidence"] or 0.5),
                    "rationale": row["rationale"] or "",
                    "input_hash": row["input_hash"] or "",
                    "updated_at": row["updated_at"] or "",
                }
        if "catalog_books" in tables:
            for row in conn.execute("SELECT * FROM catalog_books ORDER BY popularity_score DESC, title ASC").fetchall():
                d = dict(row)
                d["genres"] = _parse_json_list(d.get("genres"))
                d["hc_moods"] = _parse_json_list(d.get("hc_moods"))
                catalog.append(d)
        if "index_meta" in tables:
            for row in conn.execute("SELECT key, value FROM index_meta").fetchall():
                try:
                    meta[row["key"]] = json.loads(row["value"])
                except Exception:
                    meta[row["key"]] = row["value"]
    except sqlite3.Error:
        return {}, [], {}
    finally:
        conn.close()
    return dims_by_key, catalog, meta


# ---------------------------------------------------------------------------
# Unified Corpus Construction & Library <-> Catalog Deduplication
# ---------------------------------------------------------------------------

def _load_title_aliases() -> Dict[str, str]:
    path = os.path.join(CONFIG_DIR, "manual_matches.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        out = {}
        for k, v in (data.get("title_aliases") or {}).items():
            nk = norm_title_core(k)
            nv = norm_title_core(v)
            if nk and nv:
                out[nk] = nv
                out[nv] = nk
        return out
    except Exception:
        return {}


_SOURCE_PRIORITY = {"manual": 3, "llm": 2, "heuristic": 1}


def _resolve_vector(book: Dict, dims_by_key: Dict[str, Dict]) -> Tuple[List[float], str, str, float, str]:
    """Find best stored vector (manual > llm > current heuristic), else compute Layer 1."""
    best = None
    best_prio = -1
    for k in canonical_entity_keys(book):
        ent = dims_by_key.get(k)
        if not ent:
            continue
        src = ent.get("source") or "heuristic"
        # Skip stale heuristic rows if heuristic version advanced
        if src == "heuristic" and ent.get("version") and ent["version"] != HEURISTIC_VERSION:
            continue
        prio = _SOURCE_PRIORITY.get(src, 0)
        if prio > best_prio:
            best = ent
            best_prio = prio
    if best is not None:
        return (
            best["vector"],
            best["source"],
            best.get("model") or "",
            float(best.get("confidence") or 0.6),
            best.get("rationale") or "",
        )
    vec, conf = compute_heuristic_vector(book)
    return vec, "heuristic", HEURISTIC_VERSION, conf, ""


def _detect_read_duplicate_tbr_ids(library_books: List[Dict], aliases: Dict[str, str]) -> Set[str]:
    read_fps: Set[str] = set()
    read_hc: Set[int] = set()
    read_isbn: Set[str] = set()
    for b in library_books:
        if b.get("shelf") != "read":
            continue
        if b.get("hc_book_id"):
            try:
                read_hc.add(int(b["hc_book_id"]))
            except (TypeError, ValueError):
                pass
        i13 = clean_isbn13(b.get("isbn13"))
        if i13:
            read_isbn.add(i13)
        al = author_last_name(b.get("author"))
        for tf in ("title", "original_title"):
            tc = norm_title_core(b.get(tf) or "")
            if len(tc) >= 4:
                read_fps.add(f"{tc}|{al}")
                if tc in aliases:
                    read_fps.add(f"{aliases[tc]}|{al}")
    dups: Set[str] = set()
    for b in library_books:
        if b.get("shelf") != "to-read":
            continue
        if b.get("hc_book_id"):
            try:
                if int(b["hc_book_id"]) in read_hc:
                    dups.add(b["id"])
                    continue
            except (TypeError, ValueError):
                pass
        i13 = clean_isbn13(b.get("isbn13"))
        if i13 and i13 in read_isbn:
            dups.add(b["id"])
            continue
        al = author_last_name(b.get("author"))
        for tf in ("title", "original_title"):
            tc = norm_title_core(b.get(tf) or "")
            if len(tc) >= 4 and (f"{tc}|{al}" in read_fps or (tc in aliases and f"{aliases[tc]}|{al}" in read_fps)):
                dups.add(b["id"])
                break
    return dups


def _prepare_item_fast(item: Dict) -> Dict:
    """Precompute read-only vector/set/fingerprint fields to accelerate hot loops."""
    vec = tuple(float(x) for x in item["vector"])
    k = len(vec)
    mean_v = sum(vec) / k if k else 0.0
    centered = tuple(x - mean_v for x in vec)
    item["_vec_t"] = vec
    item["_vec_c"] = centered
    item["_vec_cn"] = math.sqrt(_dot(centered, centered))
    item["_vec_rn"] = math.sqrt(_dot(vec, vec))
    item["_fp"] = make_title_author_fp(item.get("title") or "", item.get("author") or "")
    item["_genres_s"] = frozenset(item.get("genres") or ())
    item["_moods_s"] = frozenset(item.get("hc_moods") or ())
    item["_themes_s"] = frozenset(item.get("themes") or ())
    links = item.get("neighbors") or ()
    item["_nb_ranks"] = {k_nb: idx for idx, k_nb in enumerate(links)} if links else None
    item["_nb_len"] = len(links)
    item["_plain_series"] = plain(item.get("series_name")) if item.get("series_name") else ""
    return item


@lru_cache(maxsize=1)
def _seed_items():
    """Only public, read-only objects are shared by all readers."""
    items = {}
    for cid, source in catalog().items.items():
        genres = source.get("genres", [])
        item = {
            "id": cid, "entity_key": cid, "in_library": False, "is_external": True,
            "in_catalog": True, "library_book_id": None, "shelf": None,
            "my_rating": None, "is_favorite": False,
            "genres": genres, "primary_genre": genres[0] if genres else None,
            "is_fiction": None, "themes": [], "hc_moods": [], "synopsis": "",
            "pages": None, "original_pub_year": None, "language": None, "cover_path": None, "cover_url": "",
            "hc_book_id": None, "hc_slug": None, "isbn13": None, "goodreads_id": None,
            "ext_rating": None, "ext_votes": 0, "series_name": None, "is_read_duplicate_tbr": False,
            "vector_source": "heuristic", "vector_model": None, "rationale": "",
            "vector_map": dict(zip(DIM_IDS, source["vector"])), **source,
        }
        items[cid] = _prepare_item_fast(item)
    return items


def _merge_seed(items, by_id):
    # Derive matches on the much smaller personal set. Do not copy the full
    # catalogue or put a reader's state into the process-wide book objects.
    sources = _seed_items()
    represented = set()
    read = set()
    for item in items:
        source = catalog().match(item)
        if not source:
            continue
        cid = source["catalog_id"]
        represented.add(cid)
        if item["shelf"] in ("read", "currently-reading"):
            read.add(cid)
        item["in_catalog"] = True
        item["catalog_id"] = item.get("catalog_id") or cid
        by_id.setdefault(cid, item)
        for key in ("key", "neighbors", "themes", "search_text", "cover_url", "series_name", "loans",
                    "series_position", "original_title", "ext_rating", "ext_votes", "genres"):
            if not item.get(key) and source.get(key):
                item[key] = source[key]
        item["search_text"] = " ".join((plain(item["title"]), plain(item["author"]), source["search_text"]))
        if not item.get("primary_genre") and source.get("genres"):
            item["primary_genre"] = source["genres"][0]
            item["is_fiction"] = source.get("is_fiction")
        if item["vector_source"] == "heuristic":
            # Average both views of a work, preserving signals from the reader's edition.
            weight = 0.65 if not item["synopsis"] else 0.3
            item["vector"] = [round(a * (1 - weight) + b * weight, 2)
                              for a, b in zip(item["vector"], source["vector"])]
            item["vector_map"] = dict(zip(DIM_IDS, item["vector"]))
            item["confidence"] = max(source["confidence"], item["confidence"])
    for item in items:
        if item["shelf"] == "to-read" and item.get("key") and f'cat:seed:{item["key"]}' in read:
            item["is_read_duplicate_tbr"] = True
    for cid, source in sources.items():
        if cid not in represented:
            items.append(source)
            by_id[cid] = source


def build_bookdive_corpus(
    library_books: List[Dict],
    *,
    index_db_path: Optional[str] = DEFAULT_INDEX_DB_PATH,
    aliases: Optional[Dict[str, str]] = None,
    include_seed: bool = False,
) -> Dict:
    """Build the unified, deduplicated BookDive corpus from library + optional external catalog."""
    dims_by_key, catalog_rows, index_meta = load_index_data(index_db_path) if index_db_path else ({}, [], {})
    alias_map = aliases if aliases is not None else _load_title_aliases()
    tbr_read_dups = _detect_read_duplicate_tbr_ids(library_books, alias_map)

    items: List[Dict] = []
    by_id: Dict[str, Dict] = {}

    # Lookup indices for matching catalog books against library books
    lib_by_hc: Dict[int, Dict] = {}
    lib_by_isbn13: Dict[str, Dict] = {}
    lib_by_gr: Dict[str, Dict] = {}
    lib_by_fp: Dict[str, Dict] = {}

    def _register_lib_keys(item: Dict, raw_book: Dict):
        if item.get("hc_book_id"):
            lib_by_hc.setdefault(int(item["hc_book_id"]), item)
        if item.get("isbn13"):
            lib_by_isbn13.setdefault(item["isbn13"], item)
        if item.get("goodreads_id"):
            lib_by_gr.setdefault(item["goodreads_id"], item)
        al = author_last_name(item.get("author"))
        for tf in ("title", "original_title"):
            tc = norm_title_core(raw_book.get(tf) or "")
            if len(tc) >= 3:
                lib_by_fp.setdefault(f"{tc}|{al}", item)
                if tc in alias_map:
                    lib_by_fp.setdefault(f"{alias_map[tc]}|{al}", item)

    for b in library_books:
        ext_rating, ext_votes = _community_rating_and_votes(b)
        vec, v_src, v_model, conf, rationale = _resolve_vector(b, dims_by_key)
        hc_id = None
        if b.get("hc_book_id") not in (None, "", 0):
            try:
                hc_id = int(b["hc_book_id"])
            except (TypeError, ValueError):
                hc_id = None
        isbn13 = clean_isbn13(b.get("isbn13"))
        gr_id = str(b.get("goodreads_id") or "").strip() or None
        pub_year = b.get("original_pub_year") or b.get("year_published")
        try:
            pub_year = int(pub_year) if pub_year else None
        except (TypeError, ValueError):
            pub_year = None
        pages = None
        if b.get("pages"):
            try:
                pg = int(b["pages"])
                if pg > 0:
                    pages = pg
            except (TypeError, ValueError):
                pass

        item = {
            "id": str(b["id"]),
            "entity_key": primary_entity_key(b),
            "in_library": True,
            "is_external": False,
            "in_catalog": False,
            "library_book_id": str(b["id"]),
            "catalog_id": None,
            "shelf": b.get("shelf") or "to-read",
            "date_read": b.get("date_read"),
            "is_read_duplicate_tbr": str(b["id"]) in tbr_read_dups,
            "my_rating": _effective_rating(b),
            "is_favorite": is_favorite_book(b),
            "title": b.get("title") or "Sin título",
            "original_title": b.get("original_title") or None,
            "author": b.get("author") or "Autor desconocido",
            "primary_genre": b.get("primary_genre") or None,
            "genres": _parse_json_list(b.get("genres")),
            "is_fiction": int(b["is_fiction"]) if b.get("is_fiction") is not None else None,
            "hc_moods": _parse_json_list(b.get("hc_moods")),
            "synopsis": (b.get("synopsis") or "").strip(),
            "pages": pages,
            "original_pub_year": pub_year,
            "language": (b.get("language") or "").strip().lower(),
            "cover_path": b.get("cover_path") or None,
            "cover_url": "",
            "hc_book_id": hc_id,
            "hc_slug": b.get("hc_slug") or None,
            "isbn13": isbn13 or None,
            "goodreads_id": gr_id,
            "ext_rating": ext_rating,
            "ext_votes": ext_votes,
            "series_name": b.get("series_name") or None,
            "series_position": b.get("series_position"),
            "vector": vec,
            "vector_map": {DIM_IDS[i]: vec[i] for i in range(len(DIM_IDS))},
            "vector_source": v_src,
            "vector_model": v_model,
            "confidence": conf,
            "rationale": rationale,
        }
        items.append(item)
        by_id[item["id"]] = item
        _register_lib_keys(item, b)

    # Merge external catalog books without duplicating library books
    external_only_count = 0
    matched_catalog_count = 0
    seen_ext_fps: Set[str] = set()

    for cb in catalog_rows:
        matched: Optional[Dict] = None
        cb_hc = cb.get("hc_book_id")
        if cb_hc not in (None, "", 0):
            try:
                matched = lib_by_hc.get(int(cb_hc))
            except (TypeError, ValueError):
                pass
        cb_isbn13 = clean_isbn13(cb.get("isbn13"))
        if matched is None and cb_isbn13:
            matched = lib_by_isbn13.get(cb_isbn13)
        cb_gr = str(cb.get("goodreads_id") or "").strip()
        if matched is None and cb_gr:
            matched = lib_by_gr.get(cb_gr)
        if matched is None:
            al = author_last_name(cb.get("author"))
            for tf in ("title", "original_title"):
                tc = norm_title_core(cb.get(tf) or "")
                if len(tc) >= 3:
                    matched = lib_by_fp.get(f"{tc}|{al}") or (
                        lib_by_fp.get(f"{alias_map[tc]}|{al}") if tc in alias_map else None
                    )
                    if matched is not None:
                        break

        if matched is not None:
            matched["in_catalog"] = True
            matched["catalog_id"] = cb["catalog_id"]
            by_id[cb["catalog_id"]] = matched
            if not matched.get("cover_url") and cb.get("cover_url"):
                matched["cover_url"] = cb["cover_url"]
            if not matched.get("synopsis") and cb.get("synopsis"):
                matched["synopsis"] = cb["synopsis"]
            if not matched.get("hc_moods") and cb.get("hc_moods"):
                matched["hc_moods"] = list(cb["hc_moods"])
            if not matched.get("hc_slug") and cb.get("hc_slug"):
                matched["hc_slug"] = cb["hc_slug"]
            # If catalog entry has an LLM vector and library item was still heuristic, upgrade!
            if matched["vector_source"] == "heuristic":
                cvec, csrc, cmod, cconf, crat = _resolve_vector(cb, dims_by_key)
                if _SOURCE_PRIORITY.get(csrc, 0) > _SOURCE_PRIORITY.get(matched["vector_source"], 0):
                    matched["vector"] = cvec
                    matched["vector_map"] = {DIM_IDS[i]: cvec[i] for i in range(len(DIM_IDS))}
                    matched["vector_source"] = csrc
                    matched["vector_model"] = cmod
                    matched["confidence"] = cconf
                    matched["rationale"] = crat
            matched_catalog_count += 1
            continue

        fp = make_title_author_fp(cb.get("title"), cb.get("author"))
        if fp and fp in seen_ext_fps:
            continue
        if fp:
            seen_ext_fps.add(fp)

        ext_rating, ext_votes = _community_rating_and_votes(cb)
        vec, v_src, v_model, conf, rationale = _resolve_vector(cb, dims_by_key)
        cid = str(cb["catalog_id"])
        item = {
            "id": cid,
            "entity_key": cb.get("entity_key") or primary_entity_key(cb),
            "in_library": False,
            "is_external": True,
            "in_catalog": True,
            "library_book_id": None,
            "catalog_id": cid,
            "shelf": None,
            "is_read_duplicate_tbr": False,
            "my_rating": None,
            "is_favorite": False,
            "title": cb.get("title") or "Sin título",
            "original_title": cb.get("original_title") or None,
            "author": cb.get("author") or "Autor desconocido",
            "primary_genre": cb.get("primary_genre") or None,
            "genres": list(cb.get("genres") or []),
            "is_fiction": int(cb["is_fiction"]) if cb.get("is_fiction") is not None else 1,
            "hc_moods": list(cb.get("hc_moods") or []),
            "synopsis": (cb.get("synopsis") or "").strip(),
            "pages": int(cb["pages"]) if cb.get("pages") else None,
            "original_pub_year": int(cb["original_pub_year"]) if cb.get("original_pub_year") else None,
            "language": (cb.get("language") or "en").strip().lower(),
            "cover_path": None,
            "cover_url": cb.get("cover_url") or "",
            "hc_book_id": int(cb_hc) if cb_hc not in (None, "", 0) else None,
            "hc_slug": cb.get("hc_slug") or None,
            "isbn13": cb_isbn13 or None,
            "goodreads_id": cb_gr or None,
            "ext_rating": ext_rating,
            "ext_votes": ext_votes,
            "series_name": None,
            "vector": vec,
            "vector_map": {DIM_IDS[i]: vec[i] for i in range(len(DIM_IDS))},
            "vector_source": v_src,
            "vector_model": v_model,
            "confidence": conf,
            "rationale": rationale,
        }
        items.append(item)
        by_id[cid] = item
        external_only_count += 1

    if include_seed:
        _merge_seed(items, by_id)
        external_only_count = sum(it["is_external"] for it in items)
        matched_catalog_count = sum(it["in_library"] and it["in_catalog"] for it in items)

    library_items: List[Dict] = []
    external_items: List[Dict] = []
    for it in items:
        if "_vec_c" not in it:
            _prepare_item_fast(it)
        elif it["in_library"]:
            # Re-prepare library items in case _merge_seed updated vector/themes/neighbors
            _prepare_item_fast(it)
        if it["in_library"]:
            library_items.append(it)
        if it["is_external"]:
            external_items.append(it)

    llm_count = sum(1 for it in items if it["vector_source"] == "llm")
    manual_count = sum(1 for it in items if it["vector_source"] == "manual")
    heuristic_count = len(items) - llm_count - manual_count

    return {
        "items": items,
        "library_items": library_items,
        "external_items": external_items,
        "by_id": by_id,
        "_hist_cache": {},
        "_corr_cache": {},
        "stats": {
            "total_indexed": len(items),
            "library_total": len(library_items),
            "tbr_total": sum(1 for it in library_items if it["shelf"] == "to-read" and not it["is_read_duplicate_tbr"]),
            "read_total": sum(1 for it in library_items if it["shelf"] == "read"),
            "reading_total": sum(1 for it in library_items if it["shelf"] == "currently-reading"),
            "catalog_total": sum(1 for it in items if it["in_catalog"]),
            "external_only_total": external_only_count,
            "catalog_matched_library": matched_catalog_count,
            "llm_vectors": llm_count,
            "manual_vectors": manual_count,
            "heuristic_vectors": heuristic_count,
            "index_meta": index_meta,
        },
    }


# ---------------------------------------------------------------------------
# Filtering, Histograms, Correlations, Similarity & Search
# ---------------------------------------------------------------------------

def _matches_secondary_filters(
    item: Dict,
    *,
    fiction: str = "",
    length: str = "",
    era: str = "",
) -> bool:
    if fiction in ("0", "1"):
        if item.get("is_fiction") != int(fiction):
            return False
    if length:
        pg = item.get("pages")
        if not pg or pg <= 0:
            return False
        if length == "short" and pg >= 200:
            return False
        if length == "medium" and not (200 <= pg < 350):
            return False
        if length == "long" and not (350 <= pg < 550):
            return False
        if length == "epic" and pg < 550:
            return False
    if era:
        yr = item.get("original_pub_year")
        if not yr:
            return False
        if era == "classic" and yr >= 1950:
            return False
        if era == "mid_century" and not (1950 <= yr < 1990):
            return False
        if era == "modern" and not (1990 <= yr < 2015):
            return False
        if era == "contemporary" and yr < 2015:
            return False
    return True


def filter_corpus(
    corpus: Dict,
    *,
    scope: str = "to-read",
    shelf: str = "all",
    catalog_mode: str = "exclude_read",
    fiction: str = "",
    length: str = "",
    era: str = "",
    exclude_read: Optional[bool] = None,
) -> List[Dict]:
    """Filter corpus by scope ('to-read' | 'library' | 'catalog') and secondary filters."""
    out: List[Dict] = []
    has_external_catalog = corpus["stats"]["external_only_total"] > 0 or corpus["stats"]["catalog_total"] > 0

    if scope in ("to-read", "library") or scope not in ("catalog",):
        source_items = corpus.get("library_items") if corpus.get("library_items") is not None else corpus["items"]
    elif scope == "catalog" and catalog_mode == "only_external":
        source_items = corpus.get("external_items") if corpus.get("external_items") is not None else corpus["items"]
    else:
        source_items = corpus["items"]

    for it in source_items:
        if scope == "to-read":
            if not (it["in_library"] and it["shelf"] == "to-read" and not it["is_read_duplicate_tbr"]):
                continue
        elif scope == "library":
            if not it["in_library"]:
                continue
            if shelf and shelf != "all":
                if it["shelf"] != shelf:
                    continue
                if shelf == "to-read" and it["is_read_duplicate_tbr"]:
                    continue
            if exclude_read and it["shelf"] == "read":
                continue
        elif scope == "catalog":
            # Include external catalog books + library books (deduplicated) so user sees library badges too.
            # If catalog_mode == 'only_external', show strictly books not in user's library.
            if catalog_mode == "only_external":
                if it["in_library"]:
                    continue
            elif has_external_catalog:
                if not (it["in_catalog"] or it["in_library"]):
                    continue
            # Respect read exclusion
            eff_excl_read = exclude_read if exclude_read is not None else (catalog_mode == "exclude_read")
            if eff_excl_read and it["in_library"] and it["shelf"] == "read":
                continue
            if it["in_library"] and it["is_read_duplicate_tbr"]:
                continue
        else:
            # Unknown scope falls back safely to to-read
            if not (it["in_library"] and it["shelf"] == "to-read" and not it["is_read_duplicate_tbr"]):
                continue

        if not _matches_secondary_filters(it, fiction=fiction, length=length, era=era):
            continue
        out.append(it)
    return out


def compute_histograms(items: List[Dict], bins: int = HISTOGRAM_BINS) -> Dict[str, Dict]:
    """Compute per-dimension value distributions across [-4.0, +4.0]."""
    out: Dict[str, Dict] = {}
    n = len(items)
    for idx, dim in enumerate(DIMENSIONS):
        counts = [0] * bins
        vals: List[float] = []
        for it in items:
            v = float(it["vector"][idx])
            vals.append(v)
            # Map [-4, +4] cleanly to [0, bins-1]
            bi = int(round((v + 4.0) / 8.0 * (bins - 1)))
            bi = max(0, min(bins - 1, bi))
            counts[bi] += 1
        mean_v = round(sum(vals) / n, 2) if n else 0.0
        var_v = sum((x - mean_v) ** 2 for x in vals) / n if n else 0.0
        out[dim["id"]] = {
            "bins": counts,
            "max_count": max(counts) if counts else 0,
            "mean": mean_v,
            "std": round(math.sqrt(var_v), 2),
        }
    return out


def compute_correlation_matrix(items: List[Dict]) -> Dict:
    """Compute 12x12 Pearson correlation matrix across active items."""
    k = len(DIMENSIONS)
    n = len(items)
    if n < 3:
        ident = [[1.0 if i == j else 0.0 for j in range(k)] for i in range(k)]
        return {"dimensions": DIM_IDS, "matrix": ident, "top_positive": [], "top_negative": [], "sample_size": n}

    cols = [[float(it["vector"][i]) for it in items] for i in range(k)]
    means = [sum(c) / n for c in cols]
    centered = [[x - means[i] for x in cols[i]] for i in range(k)]
    norms = [math.sqrt(_dot(c, c)) for c in centered]

    matrix: List[List[float]] = [[0.0] * k for _ in range(k)]
    pairs: List[Tuple[float, int, int]] = []
    for i in range(k):
        matrix[i][i] = 1.0
        ci = centered[i]
        ni = norms[i]
        for j in range(i + 1, k):
            denom = ni * norms[j]
            r = (_dot(ci, centered[j]) / denom) if denom > 1e-9 else 0.0
            r = round(max(-1.0, min(1.0, r)), 2)
            matrix[i][j] = r
            matrix[j][i] = r
            pairs.append((r, i, j))

    pairs.sort(key=lambda x: x[0], reverse=True)
    top_pos = [
        {"a": DIMENSIONS[i]["name"], "b": DIMENSIONS[j]["name"], "r": r}
        for r, i, j in pairs[:4]
        if r >= 0.15
    ]
    top_neg = [
        {"a": DIMENSIONS[i]["name"], "b": DIMENSIONS[j]["name"], "r": r}
        for r, i, j in reversed(pairs[-4:])
        if r <= -0.15
    ]
    return {
        "dimensions": DIM_IDS,
        "matrix": matrix,
        "top_positive": top_pos,
        "top_negative": top_neg,
        "sample_size": n,
    }


def _pearson_or_cosine(va: Sequence[float], vb: Sequence[float]) -> float:
    """Centered cosine (Pearson correlation) over the 12D vector with safe cosine fallback."""
    k = len(va)
    ma = sum(va) / k
    mb = sum(vb) / k
    ca = [x - ma for x in va]
    cb = [x - mb for x in vb]
    na = math.sqrt(sum(x * x for x in ca))
    nb = math.sqrt(sum(x * x for x in cb))
    if na > 0.35 and nb > 0.35:
        dot = sum(ca[i] * cb[i] for i in range(k))
        return max(-1.0, min(1.0, dot / (na * nb)))
    # Fallback to raw cosine if either vector is nearly flat
    rna = math.sqrt(sum(x * x for x in va))
    rnb = math.sqrt(sum(x * x for x in vb))
    if rna < 1e-9 or rnb < 1e-9:
        return 0.0
    return max(-1.0, min(1.0, sum(va[i] * vb[i] for i in range(k)) / (rna * rnb)))


def _tag_similarity(item_a: Dict, item_b: Dict) -> float:
    """Auxiliary trait similarity in [0, 1] using moods, genre, and fiction flag."""
    score = 0.0
    if item_a.get("is_fiction") is not None and item_a.get("is_fiction") == item_b.get("is_fiction"):
        score += 0.25
    if item_a.get("primary_genre") and item_a.get("primary_genre") == item_b.get("primary_genre"):
        score += 0.35
    else:
        ga = item_a.get("_genres_s")
        gb = item_b.get("_genres_s")
        if ga is None:
            ga = frozenset(item_a.get("genres") or ())
        if gb is None:
            gb = frozenset(item_b.get("genres") or ())
        if ga and gb:
            inter = len(ga & gb)
            if inter:
                score += 0.25 * (inter / (len(ga) + len(gb) - inter))
    ma = item_a.get("_moods_s")
    mb = item_b.get("_moods_s")
    if ma is None:
        ma = frozenset(item_a.get("hc_moods") or ())
    if mb is None:
        mb = frozenset(item_b.get("hc_moods") or ())
    if ma and mb:
        inter = len(ma & mb)
        if inter:
            score += 0.40 * (inter / (len(ma) + len(mb) - inter))
    return min(1.0, score)


def pair_similarity(item_a: Dict, item_b: Dict) -> float:
    """Combined similarity in [-1.0, 1.0] blending 12D correlation + enriched metadata."""
    va = item_a.get("_vec_t")
    vb = item_b.get("_vec_t")
    if va is not None and vb is not None:
        na = item_a["_vec_cn"]
        nb = item_b["_vec_cn"]
        if na > 0.35 and nb > 0.35:
            vec_corr = max(-1.0, min(1.0, _dot(item_a["_vec_c"], item_b["_vec_c"]) / (na * nb)))
        else:
            rna = item_a["_vec_rn"]
            rnb = item_b["_vec_rn"]
            vec_corr = 0.0 if (rna < 1e-9 or rnb < 1e-9) else max(-1.0, min(1.0, _dot(va, vb) / (rna * rnb)))
        # ||a - b||^2 = ||a||^2 + ||b||^2 - 2 a.b (faster than 12 Python subtractions)
        sq = item_a["_vec_rn"] ** 2 + item_b["_vec_rn"] ** 2 - 2.0 * _dot(va, vb)
        rmsd = math.sqrt(max(0.0, sq) / len(DIM_IDS))
    else:
        vec_corr = _pearson_or_cosine(item_a["vector"], item_b["vector"])
        rmsd = math.sqrt(sum((item_a["vector"][i] - item_b["vector"][i]) ** 2 for i in range(len(DIM_IDS))) / len(DIM_IDS))
    dist_sim = max(-1.0, 1.0 - (rmsd / 3.2))
    dim_sim = 0.65 * vec_corr + 0.35 * dist_sim

    both_llm = item_a.get("vector_source") == "llm" and item_b.get("vector_source") == "llm"
    tag_sim = _tag_similarity(item_a, item_b)
    tag_signed = tag_sim * 2.0 - 0.5  # maps [0, 1] roughly into [-0.5, 1.5] clamped below
    w_dim = 0.90 if both_llm else 0.80
    combined = w_dim * dim_sim + (1.0 - w_dim) * max(-1.0, min(1.0, tag_signed))
    ta = item_a.get("_themes_s")
    tb = item_b.get("_themes_s")
    if ta is None:
        ta = frozenset(item_a.get("themes") or ())
    if tb is None:
        tb = frozenset(item_b.get("themes") or ())
    if ta and tb:
        shared = len(ta & tb) / min(len(ta), len(tb))
        combined = 0.84 * combined + 0.16 * shared
    key_b = item_b.get("key")
    if key_b is not None:
        ranks_a = item_a.get("_nb_ranks")
        if ranks_a is not None:
            rank = ranks_a.get(key_b)
            if rank is not None:
                combined += (1.0 - combined) * (0.50 - 0.25 * rank / item_a["_nb_len"])
        else:
            links = item_a.get("neighbors", ())
            if key_b in links:
                rank = links.index(key_b)
                combined += (1.0 - combined) * (0.50 - 0.25 * rank / len(links))
    key_a = item_a.get("key")
    if key_a is not None:
        ranks_b = item_b.get("_nb_ranks")
        if ranks_b is not None:
            rank = ranks_b.get(key_a)
            if rank is not None:
                combined += (1.0 - combined) * (0.50 - 0.25 * rank / item_b["_nb_len"])
        else:
            links = item_b.get("neighbors", ())
            if key_a in links:
                rank = links.index(key_a)
                combined += (1.0 - combined) * (0.50 - 0.25 * rank / len(links))
    return round(max(-1.0, min(1.0, combined)), 4)


def _sim_to_pct(sim: float) -> int:
    """Map similarity in [-1, 1] to an intuitive 0..99 affinity percentage."""
    pct = round(max(0.0, min(0.99, (sim + 0.35) / 1.35)) * 100)
    return int(max(0, min(99, pct)))


def _serialize_item(item: Dict, *, include_synopsis: bool = False) -> Dict:
    out = {
        "id": item["id"],
        "entity_key": item["entity_key"],
        "original_title": item.get("original_title"),
        "goodreads_id": item.get("goodreads_id"),
        "series_name": item.get("series_name"),
        "series_position": item.get("series_position"),
        "in_library": item["in_library"],
        "is_external": item["is_external"],
        "library_book_id": item["library_book_id"],
        "catalog_id": item["catalog_id"],
        "shelf": item["shelf"],
        "my_rating": item["my_rating"],
        "is_favorite": item["is_favorite"],
        "title": item["title"],
        "author": item["author"],
        "primary_genre": item["primary_genre"],
        "genres": item["genres"][:4],
        "graphic_novel": bool({"graphic-novel", "graphic-novels"} & set(item.get("themes", ()))),
        "is_fiction": item["is_fiction"],
        "hc_moods": item["hc_moods"][:5],
        "pages": item["pages"],
        "original_pub_year": item["original_pub_year"],
        "year_published": item.get("year_published"),
        "language": item["language"],
        "cover_path": item["cover_path"],
        "cover_url": item["cover_url"],
        "hc_book_id": item["hc_book_id"],
        "hc_slug": item["hc_slug"],
        "isbn13": item["isbn13"],
        "ext_rating": item["ext_rating"],
        "ext_votes": item["ext_votes"],
        "vector": item["vector_map"],
        "vector_source": item["vector_source"],
        "confidence": item["confidence"],
    }
    if include_synopsis:
        out["synopsis"] = item["synopsis"][:420]
    return out


def _describe_dim_position(dim_id: str, val: float) -> str:
    d = DIM_BY_ID[dim_id]
    if val >= 1.4:
        return f"{d['high']} ({val:+.1f})"
    if val <= -1.4:
        return f"{d['low']} ({val:+.1f})"
    return f"{d['name']} equilibrado ({val:+.1f})"


def search_by_sliders(
    corpus: Dict,
    targets: Dict[str, float],
    *,
    scope: str = "to-read",
    shelf: str = "all",
    catalog_mode: str = "exclude_read",
    fiction: str = "",
    length: str = "",
    era: str = "",
    limit: int = 20,
) -> Dict:
    """Rank books in scope by proximity to active slider targets (inactive dims ignored)."""
    pool = filter_corpus(
        corpus,
        scope=scope,
        shelf=shelf,
        catalog_mode=catalog_mode,
        fiction=fiction,
        length=length,
        era=era,
    )
    filter_sig = (scope, shelf, catalog_mode, fiction, length, era)
    hist_cache = corpus.get("_hist_cache")
    histograms = hist_cache.get(filter_sig) if isinstance(hist_cache, dict) else None
    if histograms is None:
        histograms = compute_histograms(pool)
        if isinstance(hist_cache, dict):
            if len(hist_cache) > 32:
                hist_cache.clear()
            hist_cache[filter_sig] = histograms

    active: List[Tuple[int, str, float]] = []
    for dim_id, raw_val in (targets or {}).items():
        if dim_id in DIM_INDEX and raw_val is not None:
            try:
                v = max(-4.0, min(4.0, float(raw_val)))
                active.append((DIM_INDEX[dim_id], dim_id, v))
            except (TypeError, ValueError):
                pass

    results: List[Dict] = []
    if not active:
        # No active dimensions: return curated preview sorted by community rating / favorites
        ordered = heapq.nlargest(
            limit,
            pool,
            key=lambda it: (
                1 if it["is_favorite"] else 0,
                float(it["ext_rating"] or 0.0),
                math.log1p(int(it["ext_votes"] or 0)),
            ),
        )
        for it in ordered:
            row = _serialize_item(it, include_synopsis=True)
            row["affinity"] = None
            row["distance"] = None
            row["dim_matches"] = []
            # Highlight top 3 strongest traits of this book
            strongest = sorted(range(len(DIM_IDS)), key=lambda i: abs(it["vector"][i]), reverse=True)[:3]
            row["reasons"] = [_describe_dim_position(DIM_IDS[i], it["vector"][i]) for i in strongest]
            results.append(row)
        return {
            "mode": "sliders",
            "active_dimensions": [],
            "total_in_scope": len(pool),
            "histograms": histograms,
            "items": results,
        }

    n_active = float(len(active))
    active_pairs = [(idx, target_v) for idx, _, target_v in active]
    scored_light: List[Tuple[float, float, int, Dict]] = []
    for pos_i, it in enumerate(pool):
        vec = it["vector"]
        sq_sum = 0.0
        for idx, target_v in active_pairs:
            delta = vec[idx] - target_v
            sq_sum += delta * delta
        rmsd = math.sqrt(sq_sum / n_active)
        tie_break = -(float(it["ext_rating"] or 3.5) * 0.015)
        scored_light.append((rmsd + tie_break, rmsd, pos_i, it))

    top_scored = heapq.nsmallest(limit, scored_light, key=lambda x: x[0])
    for _, rmsd, _, it in top_scored:
        vec = it["vector"]
        matches = [
            {
                "id": dim_id,
                "name": DIM_BY_ID[dim_id]["name"],
                "book_value": vec[idx],
                "target_value": round(target_v, 2),
                "delta": round(abs(vec[idx] - target_v), 2),
            }
            for idx, dim_id, target_v in active
        ]
        matches.sort(key=lambda m: m["delta"])
        row = _serialize_item(it, include_synopsis=True)
        row["affinity"] = int(max(1, min(99, round(100.0 * math.exp(-(rmsd * rmsd) / (2.0 * 2.35 * 2.35))))))
        row["distance"] = round(rmsd, 2)
        row["dim_matches"] = matches
        reasons = []
        for m in matches[:3]:
            d = DIM_BY_ID[m["id"]]
            pole = d["high"] if m["book_value"] >= 0.6 else (d["low"] if m["book_value"] <= -0.6 else d["name"])
            if m["delta"] <= 0.8:
                reasons.append(f"Clava {pole.lower()} ({m['book_value']:+.1f})")
            elif m["delta"] <= 1.6:
                reasons.append(f"Cerca en {d['name'].lower()} ({m['book_value']:+.1f})")
            else:
                reasons.append(f"{d['name']}: {m['book_value']:+.1f}")
        row["reasons"] = reasons
        results.append(row)

    return {
        "mode": "sliders",
        "active_dimensions": [dim_id for _, dim_id, _ in active],
        "total_in_scope": len(pool),
        "histograms": histograms,
        "items": results,
    }


def search_by_seeds(
    corpus: Dict,
    seed_ids: Sequence[str],
    *,
    scope: str = "to-read",
    shelf: str = "all",
    catalog_mode: str = "exclude_read",
    exclude_read: bool = True,
    fiction: str = "",
    length: str = "",
    era: str = "",
    limit: int = 20,
) -> Dict:
    """Rank books in scope by aggregated similarity to 1..10 chosen seed books."""
    seeds: List[Dict] = []
    seen_seed_keys: Set[str] = set()
    seed_fps: Set[str] = set()
    for sid in list(seed_ids)[:10]:
        it = corpus["by_id"].get(str(sid))
        if not it:
            continue
        if it["id"] in seen_seed_keys:
            continue
        seen_seed_keys.add(it["id"])
        seeds.append(it)
        fp = it.get("_fp")
        if fp is None:
            fp = make_title_author_fp(it["title"], it["author"])
        if fp:
            seed_fps.add(fp)

    pool = filter_corpus(
        corpus,
        scope=scope,
        shelf=shelf,
        catalog_mode=catalog_mode,
        exclude_read=exclude_read,
        fiction=fiction,
        length=length,
        era=era,
    )

    if not seeds:
        return {
            "mode": "seeds",
            "seeds": [],
            "total_in_scope": len(pool),
            "items": [],
        }

    # Compute mean vector of seeds for trait explanations
    mean_seed_vec = [
        sum(s["vector"][i] for s in seeds) / len(seeds)
        for i in range(len(DIM_IDS))
    ]

    n_seeds = len(seeds)
    scored: List[Tuple[float, int, Dict, List[float]]] = []
    for pos_i, cand in enumerate(pool):
        if cand["id"] in seen_seed_keys:
            continue
        cfp = cand.get("_fp")
        if cfp is None:
            cfp = make_title_author_fp(cand["title"], cand["author"])
        if cfp and cfp in seed_fps:
            continue

        if n_seeds == 1:
            s0 = pair_similarity(cand, seeds[0])
            scored.append((s0, pos_i, cand, [s0]))
        else:
            sims = [pair_similarity(cand, s) for s in seeds]
            mean_s = sum(sims) / n_seeds
            var_s = sum((x - mean_s) ** 2 for x in sims) / n_seeds
            agg = mean_s - 0.15 * math.sqrt(var_s)
            scored.append((agg, pos_i, cand, sims))

    top_seeds = heapq.nlargest(limit, scored, key=lambda x: x[0])
    seed_moods_union = {m for s in seeds for m in (s.get("hc_moods") or [])}
    results: List[Dict] = []
    for agg, _, cand, sims in top_seeds:
        row = _serialize_item(cand, include_synopsis=True)
        row["similarity"] = round(agg, 3)
        row["affinity"] = _sim_to_pct(agg)
        breakdown = [
            {
                "seed_id": s["id"],
                "seed_title": s["title"],
                "similarity": round(sim, 3),
                "affinity": _sim_to_pct(sim),
            }
            for s, sim in zip(seeds, sims)
        ]
        breakdown.sort(key=lambda b: b["similarity"], reverse=True)
        row["seed_breakdown"] = breakdown

        # Explain shared dimensional traits with seeds
        shared_dims = []
        for i, dim_id in enumerate(DIM_IDS):
            sv = mean_seed_vec[i]
            cv = cand["vector"][i]
            if abs(sv) >= 0.85 and abs(cv - sv) <= 1.25 and (sv * cv > 0):
                shared_dims.append((abs(sv) - abs(cv - sv) * 0.5, dim_id, cv))
        shared_dims.sort(key=lambda x: x[0], reverse=True)
        reasons = [_describe_dim_position(dim_id, cv) for _, dim_id, cv in shared_dims[:3]]
        shared_moods = (cand.get("_moods_s") or frozenset(cand.get("hc_moods") or ())) & seed_moods_union
        if shared_moods and len(reasons) < 3:
            reasons.append("Tono compartido: " + ", ".join(sorted(shared_moods)[:3]))
        if not reasons and breakdown:
            reasons.append(f"Muy afín a «{breakdown[0]['seed_title']}»")
        row["reasons"] = reasons
        results.append(row)

    return {
        "mode": "seeds",
        "seeds": [_serialize_item(s) for s in seeds],
        "total_in_scope": len(pool),
        "items": results,
    }


def compute_neighborhood_graph(
    corpus: Dict,
    focal_id: str,
    *,
    scope: str = "library",
    shelf: str = "all",
    catalog_mode: str = "all",
    exclude_read: bool = False,
    fiction: str = "",
    length: str = "",
    era: str = "",
    neighbors_limit: int = 18,
) -> Optional[Dict]:
    """Build focal book + ~15-20 nearest neighbors graph with similarity-weighted edges."""
    focal = corpus["by_id"].get(str(focal_id))
    if not focal:
        return None

    pool = filter_corpus(
        corpus,
        scope=scope,
        shelf=shelf,
        catalog_mode=catalog_mode,
        exclude_read=exclude_read,
        fiction=fiction,
        length=length,
        era=era,
    )
    focal_fp = focal.get("_fp")
    if focal_fp is None:
        focal_fp = make_title_author_fp(focal["title"], focal["author"])

    scored: List[Tuple[float, int, Dict]] = []
    for pos_i, cand in enumerate(pool):
        if cand["id"] == focal["id"]:
            continue
        cfp = cand.get("_fp")
        if cfp is None:
            cfp = make_title_author_fp(cand["title"], cand["author"])
        if focal_fp and cfp == focal_fp:
            continue
        scored.append((pair_similarity(focal, cand), pos_i, cand))

    top_k = max(4, min(25, neighbors_limit))
    top_neighbors = [(sim, cand) for sim, _, cand in heapq.nlargest(top_k, scored, key=lambda x: x[0])]

    nodes: List[Dict] = []
    focal_node = _serialize_item(focal, include_synopsis=True)
    focal_node["is_focal"] = True
    focal_node["similarity"] = 1.0
    focal_node["affinity"] = 100
    nodes.append(focal_node)

    edges: List[Dict] = []
    for sim, nb in top_neighbors:
        nb_node = _serialize_item(nb)
        nb_node["is_focal"] = False
        nb_node["similarity"] = round(sim, 3)
        nb_node["affinity"] = _sim_to_pct(sim)
        nodes.append(nb_node)
        edges.append({
            "source": focal["id"],
            "target": nb["id"],
            "weight": round(max(0.1, (sim + 1.0) / 2.0), 3),
            "similarity": round(sim, 3),
            "is_primary": True,
        })

    # Add top cross-edges among neighbors (keeps graph structured without hairball clutter)
    neighbor_items = [nb for _, nb in top_neighbors]
    cross_per_node: Dict[str, int] = defaultdict(int)
    cross_candidates: List[Tuple[float, str, str]] = []
    for i in range(len(neighbor_items)):
        for j in range(i + 1, len(neighbor_items)):
            sim_ij = pair_similarity(neighbor_items[i], neighbor_items[j])
            if sim_ij >= 0.72:
                cross_candidates.append((sim_ij, neighbor_items[i]["id"], neighbor_items[j]["id"]))
    cross_candidates.sort(key=lambda x: x[0], reverse=True)
    for sim_ij, a_id, b_id in cross_candidates:
        if cross_per_node[a_id] >= 2 or cross_per_node[b_id] >= 2:
            continue
        cross_per_node[a_id] += 1
        cross_per_node[b_id] += 1
        edges.append({
            "source": a_id,
            "target": b_id,
            "weight": round(max(0.1, (sim_ij + 1.0) / 2.0), 3),
            "similarity": round(sim_ij, 3),
            "is_primary": False,
        })

    return {
        "focal": focal_node,
        "nodes": nodes,
        "edges": edges,
        "scope_total": len(pool),
    }


def search_books_autocomplete(
    corpus: Dict,
    query: str = "",
    *,
    limit: int = 15,
    include_catalog: bool = True,
) -> List[Dict]:
    """Fast accent-insensitive autocomplete for seed/focal selection across library & catalog."""
    q = norm_text(query or "")
    cands = corpus["items"] if include_catalog else (corpus.get("library_items") or [it for it in corpus["items"] if it["in_library"]])

    if not q:
        # Suggest user's favorites & highest-rated read books first
        ranked = sorted(
            cands,
            key=lambda it: (
                2 if it["is_favorite"] else (1 if it["in_library"] and it["shelf"] == "read" else 0),
                float(it["my_rating"] or 0.0),
                float(it["ext_rating"] or 0.0),
            ),
            reverse=True,
        )[:limit]
        return [_serialize_item(it) for it in ranked]

    hits: List[Tuple[int, float, Dict]] = []
    tokens = q.split()
    for it in cands:
        nt = it.get("search_title") or plain(it["title"])
        na = it.get("search_author") or plain(it["author"])
        yr = str(it.get("original_pub_year") or "")
        hay = it.get("search_text") or f"{nt} {na} {yr} {plain(it.get('original_title'))}"
        if not all(tok in hay for tok in tokens):
            continue
        score = 0
        if nt == q or q in it.get("aliases", ()):
            score += 100
        elif nt.startswith(q):
            score += 60
        elif q in nt:
            score += 40
        elif q in na:
            score += 25
        else:
            score += 15
        if it["in_library"]:
            score += 20
            if it["is_favorite"]:
                score += 12
            elif it["shelf"] == "read":
                score += 6
        hits.append((score, float(it["ext_rating"] or 0.0), it))

    hits.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [_serialize_item(it) for _, _, it in hits[:limit]]
