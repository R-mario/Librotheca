import concurrent.futures
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

from utils import (
    ASSETS_COVERS_DIR,
    CACHE_DIR,
    CONFIG_DIR,
    load_json,
    norm_text,
    save_json,
    slugify_filename,
)

HEADERS = {"User-Agent": "BibliotecaLecturasApp/1.0 (personal-reading-analytics)"}

# Common country names in Spanish + ISO-2 mapping for Wikidata country labels
COUNTRY_ES = {
    "united states": ("Estados Unidos", "US"),
    "united states of america": ("Estados Unidos", "US"),
    "united kingdom": ("Reino Unido", "GB"),
    "england": ("Reino Unido", "GB"),
    "scotland": ("Reino Unido", "GB"),
    "wales": ("Reino Unido", "GB"),
    "spain": ("España", "ES"),
    "france": ("Francia", "FR"),
    "germany": ("Alemania", "DE"),
    "russia": ("Rusia", "RU"),
    "russian empire": ("Rusia", "RU"),
    "soviet union": ("Rusia", "RU"),
    "argentina": ("Argentina", "AR"),
    "colombia": ("Colombia", "CO"),
    "mexico": ("México", "MX"),
    "chile": ("Chile", "CL"),
    "peru": ("Perú", "PE"),
    "uruguay": ("Uruguay", "UY"),
    "china": ("China", "CN"),
    "people's republic of china": ("China", "CN"),
    "japan": ("Japón", "JP"),
    "canada": ("Canadá", "CA"),
    "australia": ("Australia", "AU"),
    "ireland": ("Irlanda", "IE"),
    "italy": ("Italia", "IT"),
    "portugal": ("Portugal", "PT"),
    "poland": ("Polonia", "PL"),
    "austria": ("Austria", "AT"),
    "switzerland": ("Suiza", "CH"),
    "belgium": ("Bélgica", "BE"),
    "netherlands": ("Países Bajos", "NL"),
    "sweden": ("Suecia", "SE"),
    "norway": ("Noruega", "NO"),
    "denmark": ("Dinamarca", "DK"),
    "czech republic": ("República Checa", "CZ"),
    "czechoslovakia": ("República Checa", "CZ"),
    "hungary": ("Hungría", "HU"),
    "romania": ("Rumanía", "RO"),
    "moldova": ("Moldavia", "MD"),
    "south korea": ("Corea del Sur", "KR"),
    "nigeria": ("Nigeria", "NG"),
    "south africa": ("Sudáfrica", "ZA"),
    "israel": ("Israel", "IL"),
    "brazil": ("Brasil", "BR"),
    "greece": ("Grecia", "GR"),
    "ancient rome": ("Roma Antigua", "IT"),
    "roman empire": ("Roma Antigua", "IT"),
    "algeria": ("Argelia", "DZ"),
    "india": ("India", "IN"),
    "new zealand": ("Nueva Zelanda", "NZ"),
    "finland": ("Finlandia", "FI"),
    "iceland": ("Islandia", "IS"),
    "ukraine": ("Ucrania", "UA"),
    "cuba": ("Cuba", "CU"),
    "venezuela": ("Venezuela", "VE"),
}


def _http_get_json(url: str, timeout: int = 10) -> Optional[Dict]:
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    return None


def _download_image(url: str, out_path: str, timeout: int = 12) -> bool:
    if not url:
        return False
    url = url.replace("http://", "https://")
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = resp.read()
            # Filter out tiny 1x1 placeholder images from Open Library
            if len(data) < 1800:
                return False
            os.makedirs(os.path.dirname(out_path), exist_ok=True)
            with open(out_path, "wb") as f:
                f.write(data)
            return True
    except Exception:
        return False


def _fetch_google_books(book: Dict) -> Dict:
    queries = []
    if book.get("isbn13"):
        queries.append(f"isbn:{book['isbn13']}")
    if book.get("isbn"):
        queries.append(f"isbn:{book['isbn']}")
    # Title + author fallback
    clean_t = re.sub(r"\([^)]*\)", "", book["title"]).strip()
    queries.append(f'intitle:{clean_t} inauthor:{book["author"]}')

    for q in queries:
        url = "https://www.googleapis.com/books/v1/volumes?maxResults=3&q=" + urllib.parse.quote(q)
        data = _http_get_json(url, timeout=8)
        if not data or not data.get("items"):
            continue
        info = data["items"][0].get("volumeInfo", {})
        img_links = info.get("imageLinks") or {}
        cover_url = img_links.get("thumbnail") or img_links.get("smallThumbnail") or ""
        if cover_url:
            cover_url = cover_url.replace("&edge=curl", "").replace("zoom=1", "zoom=2")
        return {
            "synopsis": info.get("description") or "",
            "categories": info.get("categories") or [],
            "language": (info.get("language") or "")[:2].lower() or None,
            "pages": info.get("pageCount"),
            "cover_url": cover_url,
            "published_date": info.get("publishedDate") or "",
        }
    return {}


def _fetch_open_library(book: Dict) -> Dict:
    params = {}
    if book.get("isbn13"):
        params["isbn"] = book["isbn13"]
    else:
        clean_t = re.sub(r"\([^)]*\)", "", book["title"]).strip()
        params["title"] = clean_t
        params["author"] = book["author"]
    params["limit"] = "2"
    params["fields"] = "key,title,author_name,first_publish_year,subject,cover_i,isbn,language"
    url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(params)
    data = _http_get_json(url, timeout=10)
    if not data or not data.get("docs"):
        # Retry by title+author if ISBN failed
        if "isbn" in params:
            clean_t = re.sub(r"\([^)]*\)", "", book["title"]).strip()
            url2 = "https://openlibrary.org/search.json?" + urllib.parse.urlencode({
                "title": clean_t,
                "author": book["author"],
                "limit": "2",
                "fields": "key,title,author_name,first_publish_year,subject,cover_i,isbn,language",
            })
            data = _http_get_json(url2, timeout=10)
    if not data or not data.get("docs"):
        return {}

    doc = data["docs"][0]
    cover_i = doc.get("cover_i")
    cover_url = f"https://covers.openlibrary.org/b/id/{cover_i}-M.jpg" if cover_i else ""
    subjects = (doc.get("subject") or [])[:15]
    return {
        "first_publish_year": doc.get("first_publish_year"),
        "subjects": subjects,
        "cover_url": cover_url,
    }


def _sparql_enrich_authors(authors: List[str], author_cache: Dict) -> int:
    """Resolve nationality and gender for up to 170 authors in just 2-3 Wikidata SPARQL requests."""
    need = [a for a in authors if not author_cache.get(a, {}).get("country")]
    if not need:
        return 0

    print(f"  [Enrich] Consultando Wikidata SPARQL en lote para {len(need)} autores...")
    gender_map = {"Q6581097": "Hombre", "Q6581072": "Mujer", "Q48270": "No binario", "Q1097630": "Intersexual"}
    fetched = 0
    sparql_headers = {
        "User-Agent": "MiLibroteca/1.0 (personal-reading-analytics) Python/3.11",
        "Accept": "application/sparql-results+json",
    }

    for i in range(0, len(need), 40):
        chunk = need[i:i + 40]
        # Build VALUES with both @en and @es literals
        vals = []
        for a in chunk:
            safe = a.replace("\\", "\\\\").replace('"', '\\"')
            vals.append(f'"{safe}"@en')
            vals.append(f'"{safe}"@es')
        query = f"""
        SELECT ?label ?item ?sitelinks ?gender ?countryLabel WHERE {{
          VALUES ?label {{ {" ".join(vals)} }}
          ?item rdfs:label ?label .
          ?item wdt:P31 wd:Q5 .
          ?item wikibase:sitelinks ?sitelinks .
          OPTIONAL {{ ?item wdt:P21 ?gender . }}
          OPTIONAL {{
            ?item wdt:P27 ?country .
            ?country rdfs:label ?countryLabel .
            FILTER(LANG(?countryLabel) = "en")
          }}
        }}
        ORDER BY DESC(?sitelinks)
        """
        url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": query, "format": "json"})
        req = urllib.request.Request(url, headers=sparql_headers)
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            continue

        by_name: Dict[str, Dict] = {}
        for row in data.get("results", {}).get("bindings", []):
            lbl = row.get("label", {}).get("value", "")
            if not lbl:
                continue
            ent = by_name.setdefault(lbl, {})
            if "item" in row and not ent.get("qid"):
                ent["qid"] = row["item"]["value"].rsplit("/", 1)[-1]
            if "gender" in row and not ent.get("gender"):
                gqid = row["gender"]["value"].rsplit("/", 1)[-1]
                if gqid in gender_map:
                    ent["gender"] = gender_map[gqid]
            if "countryLabel" in row and not ent.get("country"):
                cl_en = row["countryLabel"]["value"].lower()
                if cl_en in COUNTRY_ES:
                    ent["country"], ent["country_code"] = COUNTRY_ES[cl_en]
                else:
                    ent["country"] = row["countryLabel"]["value"]
                    ent["country_code"] = None

        for a in chunk:
            if a in by_name and (by_name[a].get("country") or by_name[a].get("gender")):
                author_cache.setdefault(a, {}).update(by_name[a])
                author_cache[a].pop("not_found", None)
                fetched += 1
        time.sleep(0.5)

    return fetched


def _batch_enrich_wikidata_authors(authors: List[str], author_cache: Dict) -> int:
    return _sparql_enrich_authors(authors, author_cache)


NOISE_TAGS = (
    "spanish language", "catalan language", "english language", "french language",
    "large type", "protected daisy", "staff picks", "translations into", "reading level",
    "new york times", "bestseller", "award winner", "did-not-finish", "on_kobo",
    "mediabox", "general", "fiction / general", "juvenile", "study guide", "accessible book",
)

# Exact/phrase genre mapping rules (checked cleanly, never matching 'science' inside 'science fiction')
EXACT_GENRE_RULES = {
    "Ciencia Ficción": [
        "science fiction", "sci-fi", "scifi", "ciencia ficcion", "ciencia ficción",
        "dystopia", "dystopian", "distopia", "distopía", "cyberpunk", "space opera",
        "speculative fiction", "post-apocalyptic", "time travel", "first contact",
        "hard science fiction", "space", "aliens", "robots", "artificial intelligence fiction",
    ],
    "Terror y Horror Cósmico": [
        "horror", "terror", "cosmic horror", "lovecraftian", "psychological horror",
        "folk horror", "supernatural horror", "weird fiction", "ghost stories",
        "vampires", "occult fiction", "haunted houses", "macabre", "dark fiction",
    ],
    "Fantasía": [
        "fantasy", "fantasia", "fantasía", "epic fantasy", "high fantasy", "dark fantasy",
        "urban fantasy", "sword and sorcery", "magical realism", "realismo magico",
        "realismo mágico", "fantastico", "fantástico", "cosmere", "mythology", "romantasy",
    ],
    "Thriller, Misterio y Policiaca": [
        "thriller", "mystery", "misterio", "crime", "crime fiction", "detective",
        "suspense", "noir", "policiaca", "policíaca", "police procedural", "murder mystery",
        "psychological thriller", "espionage",
    ],
    "Relatos y Cuentos": [
        "short stories", "relato", "relatos", "cuentos", "anthology", "antologia",
        "short fiction", "stories",
    ],
    "Clásicos y Literatura Universal": [
        "classics", "clasicos", "clásicos", "classic literature", "classic fiction",
        "19th century literature", "russian literature", "victorian", "gothic fiction",
        "gothic novel", "modernist",
    ],
    "Ficción Literaria y Contemporánea": [
        "literary fiction", "contemporary", "contemporary fiction", "historical fiction",
        "ficcion historica", "ficción histórica", "coming of age", "drama", "satire",
        "humour", "humor", "romance", "family saga", "novela",
    ],
    "Filosofía": [
        "philosophy", "filosofia", "filosofía", "filosofía y humanismo", "ethics", "etica", "ética",
        "metaphysics", "epistemology", "existentialism", "stoicism", "logic", "free will",
        "aesthetics", "phenomenology", "ontologia", "ontology", "political philosophy",
    ],
    "Psicología y Ciencia Cognitiva": [
        "psychology", "psicologia", "psicología", "cognitive science", "behaviorism",
        "conductismo", "neuroscience", "neurociencia", "consciousness", "psychiatry",
        "psiquiatria", "psychotherapy", "linguistics", "lingüística", "linguistica",
        "behavioral psychology", "mental health",
    ],
    "Ciencia y Divulgación": [
        "popular science", "divulgacion", "divulgación", "biology", "biologia", "biología",
        "evolution", "evolucion", "evolución", "genetics", "genetica", "genética",
        "physics", "fisica", "física", "quantum physics", "astronomy", "cosmology",
        "mathematics", "matematicas", "computer science", "artificial intelligence",
        "medicine", "natural history", "anthropology", "antropologia", "science",
    ],
    "Política, Economía y Sociedad": [
        "politics", "politica", "política", "political science", "marxism", "marxismo",
        "capitalism", "capitalismo", "economics", "economia", "economía", "sociology",
        "sociologia", "ciencias sociales", "social science", "feminism", "feminismo",
        "activism", "animal rights", "cultural criticism", "current affairs", "society",
    ],
    "Historia y Memorias": [
        "history", "historia", "memoir", "memoirs", "memorias", "biography", "biografia",
        "autobiography", "world history", "spanish history", "nonfiction history",
    ],
}

# Clean author priors for books whose Spanish editions often have sparse or noisy API tags
AUTHOR_GENRE_PRIORS = {
    "brandon sanderson": ("Fantasía", 1),
    "andrzej sapkowski": ("Fantasía", 1),
    "sarah j. maas": ("Fantasía", 1),
    "r.f. kuang": ("Fantasía", 1),
    "r. f. kuang": ("Fantasía", 1),
    "patrick rothfuss": ("Fantasía", 1),
    "j.r.r. tolkien": ("Fantasía", 1),
    "isaac asimov": ("Ciencia Ficción", 1),
    "ursula k. le guin": ("Ciencia Ficción", 1),
    "liu cixin": ("Ciencia Ficción", 1),
    "peter watts": ("Ciencia Ficción", 1),
    "greg egan": ("Ciencia Ficción", 1),
    "ted chiang": ("Ciencia Ficción", 1),
    "andy weir": ("Ciencia Ficción", 1),
    "dan simmons": ("Ciencia Ficción", 1),
    "aldous huxley": ("Ciencia Ficción", 1),
    "ray bradbury": ("Ciencia Ficción", 1),
    "philip k. dick": ("Ciencia Ficción", 1),
    "stanislaw lem": ("Ciencia Ficción", 1),
    "stanisław lem": ("Ciencia Ficción", 1),
    "blake crouch": ("Ciencia Ficción", 1),
    "qntm": ("Ciencia Ficción", 1),
    "jeff vandermeer": ("Ciencia Ficción", 1),
    "c.m. kosemen": ("Ciencia Ficción", 1),
    "arkady strugatsky": ("Ciencia Ficción", 1),
    "boris arkady": ("Ciencia Ficción", 1),
    "tom sweterlitsch": ("Ciencia Ficción", 1),
    "stephen king": ("Terror y Horror Cósmico", 1),
    "h.p. lovecraft": ("Terror y Horror Cósmico", 1),
    "john langan": ("Terror y Horror Cósmico", 1),
    "philip fracassi": ("Terror y Horror Cósmico", 1),
    "dathan auerbach": ("Terror y Horror Cósmico", 1),
    "laird barron": ("Terror y Horror Cósmico", 1),
    "william peter blatty": ("Terror y Horror Cósmico", 1),
    "mariana enriquez": ("Terror y Horror Cósmico", 1),
    "mariana enríquez": ("Terror y Horror Cósmico", 1),
    "juan gómez-jurado": ("Thriller, Misterio y Policiaca", 1),
    "joël dicker": ("Thriller, Misterio y Policiaca", 1),
    "agatha christie": ("Thriller, Misterio y Policiaca", 1),
    "alex michaelides": ("Thriller, Misterio y Policiaca", 1),
    "j.m. mulet": ("Ciencia y Divulgación", 0),
    "richard dawkins": ("Ciencia y Divulgación", 0),
    "stephen jay gould": ("Ciencia y Divulgación", 0),
    "antonio martínez ron": ("Ciencia y Divulgación", 0),
    "erwin schrödinger": ("Ciencia y Divulgación", 0),
    "kathryn paige harden": ("Ciencia y Divulgación", 0),
    "arturo quirantes sierra": ("Ciencia y Divulgación", 0),
    "randall munroe": ("Ciencia y Divulgación", 0),
    "nick bostrom": ("Ciencia y Divulgación", 0),
    "b.f. skinner": ("Psicología y Ciencia Cognitiva", 0),
    "b. f. skinner": ("Psicología y Ciencia Cognitiva", 0),
    "oliver sacks": ("Psicología y Ciencia Cognitiva", 0),
    "guy deutscher": ("Psicología y Ciencia Cognitiva", 0),
    "vicente pérez fernández": ("Psicología y Ciencia Cognitiva", 0),
    "ludwig wittgenstein": ("Filosofía", 0),
    "byung-chul han": ("Filosofía", 0),
    "albert camus": ("Filosofía", 0),
    "lucio anneo séneca": ("Filosofía", 0),
    "seneca": ("Filosofía", 0),
    "peter singer": ("Filosofía", 0),
    "gustavo bueno": ("Filosofía", 0),
    "mark fisher": ("Política, Economía y Sociedad", 0),
    "ernest mandel": ("Política, Economía y Sociedad", 0),
    "friedrich engels": ("Política, Economía y Sociedad", 0),
    "césar rendueles": ("Política, Economía y Sociedad", 0),
    "oscar wilde": ("Clásicos y Literatura Universal", 1),
    "emily brontë": ("Clásicos y Literatura Universal", 1),
    "fyodor dostoevsky": ("Clásicos y Literatura Universal", 1),
    "fiodor dostoyevski": ("Clásicos y Literatura Universal", 1),
    "jane austen": ("Clásicos y Literatura Universal", 1),
    "ernest hemingway": ("Clásicos y Literatura Universal", 1),
    "stefan zweig": ("Clásicos y Literatura Universal", 1),
    "george orwell": ("Clásicos y Literatura Universal", 1),
    "jorge luis borges": ("Relatos y Cuentos", 1),
}

NON_FICTION_SET = {
    "Filosofía",
    "Psicología y Ciencia Cognitiva",
    "Ciencia y Divulgación",
    "Política, Economía y Sociedad",
    "Historia y Memorias",
}

_ES_STOP = {
    "de", "la", "que", "el", "en", "y", "los", "las", "un", "una", "por", "con", "del",
    "para", "como", "pero", "más", "mas", "sus", "este", "esta", "eso", "todo", "muy",
    "también", "tambien", "sobre", "entre", "cuando", "porque", "libro", "historia", "personajes",
    "sin", "sino", "aunque", "donde", "había", "habia", "puede", "solo", "nada",
}
_EN_STOP = {
    "the", "of", "and", "to", "in", "is", "that", "it", "for", "with", "as", "this", "was",
    "but", "not", "are", "from", "have", "they", "you", "one", "book", "story", "read",
    "reading", "about", "which", "their", "what", "been", "would", "there", "more", "some",
}
_CA_STOP = {
    "els", "les", "amb", "per", "dels", "aquest", "aquesta", "també", "molt", "més", "però",
    "com", "sobre", "quan", "perquè", "llibre", "història", "seva", "seus", "això", "només",
    "tot", "tots", "sense", "entre", "fins", "estan", "són", "d'un", "d'una", "l'ànima",
}

_CATALAN_PUBLISHERS = (
    "club editor", "edicions 62", "periscopi", "l'altra", "empuries", "empúries",
    "proa", "quaderns crema", "bromera", "la campana", "angle editorial", "labutxaca",
    "editorial males herbes", "males herbes", "editorial barcino", "navona", "col·lecció",
)
_ENGLISH_PUBLISHERS = (
    "tor", "orbit", "gollancz", "ballantine", "word horde", "del rey", "routledge",
    "oxford university", "cambridge university", "mit press", "harpercollins",
    "simon & schuster", "scribner", "macmillan", "farrar", "grove press", "random house",
    "bantam", "ace books", "daw books", "knopf", "anchor books", "picador", "bloomsbury",
    "faber", "w. w. norton", "thomas & mercer", "lulu.com", "subterranean", "night shade",
    "tordotcom", "harper voyager", "pan books", "penguin classics", "hodder", "gollancz",
)
_SPANISH_PUBLISHERS = (
    "anagrama", "impedimenta", "blackie", "alamut", "nova", "destino", "austral",
    "tusquets", "siruela", "planeta", "alianza", "catedra", "cátedra", "herder", "ariel",
    "debate", "seix barral", "reservoir", "pluton", "plutón", "eneida", "emecé", "emece",
    "punto de lectura", "alfaguara", "minotauro", "valdemar", "akal", "trotta",
    "paidós", "paidos", "critica", "crítica", "salamandra", "debolsillo", "b de bolsillo",
    "lumen", "acantilado", "editorial", "ediciones", "epublibre", "ediciones b", "plaza & janés",
    "plaza y janés", "ra-ma", "paidos", "galaxia gutenberg", "sexto piso", "cajón de sastre",
)


def _detect_text_language(text: str) -> Optional[str]:
    if not text or len(text.strip()) < 22:
        return None
    low = text.lower()
    words = re.findall(r"[a-zA-Záéíóúüñçàèìòùï·']+", low)
    if len(words) < 5:
        return None
    es = sum(1 for w in words if w in _ES_STOP)
    en = sum(1 for w in words if w in _EN_STOP)
    ca = sum(1 for w in words if w in _CA_STOP)
    ca += len(re.findall(r"(?:l·l|\bamb\b|\bels\b|\bles\b|\bperò\b|\bperquè\b|\baquest|\bjo\b|\bd'|\bl')", low)) * 2
    es += len(re.findall(r"[ñ¿¡]", low)) * 2
    scores = {"es": es, "en": en, "ca": ca}
    best = max(scores, key=scores.get)
    second = sorted(scores.values(), reverse=True)[1]
    if scores[best] >= 3 and scores[best] >= second * 1.35:
        return best
    return None


def detect_reading_language(book: Dict):
    """
    Infer the language the user ACTUALLY read the book in, prioritized by reliability:
      1. Text of highlights (Kobo / Google Play Books) -> highest accuracy
      2. Text of user's own Goodreads review
      3. Explicit Catalan/Spanish title & publisher markers + ISBN13 country prefix
      4. English publisher + English title
      5. Fallback existing language / edition
    """
    # 1. Highlights text (sample up to first 15 highlights)
    hls = book.get("highlights") or []
    if hls:
        sample = " ".join(h.get("quote", "") for h in hls[:15] if h.get("quote"))
        lang_hl = _detect_text_language(sample)
        if lang_hl:
            book["language"] = lang_hl
            book["language_source"] = "highlights"
            return

    # 2. User's review text
    review = (book.get("my_review") or "").strip()
    if review:
        lang_rev = _detect_text_language(review)
        if lang_rev:
            book["language"] = lang_rev
            book["language_source"] = "review"
            return

    title = (book.get("title") or "").strip()
    t_low = title.lower()
    p_low = (book.get("publisher") or "").lower()
    isbn13 = book.get("isbn13") or ""

    # 3. Explicit Catalan cues (publisher or unmistakable Catalan title)
    if any(cp in p_low for cp in _CATALAN_PUBLISHERS) or re.search(
        r"\b(canto jo|muntanya|conegut|els homes|la plaça|l'ànima|mil cretins|d'un|perquè)\b", t_low
    ):
        book["language"] = "ca"
        book["language_source"] = "publisher" if any(cp in p_low for cp in _CATALAN_PUBLISHERS) else "edition"
        return

    # 4. Explicit Spanish edition cues (title explicitly marked Spanish Edition, Spanish accents/articles, Spanish publisher or ISBN)
    if "spanish edition" in t_low or re.search(r"[ñ¿¡]", t_low) or any(sp in p_low for sp in _SPANISH_PUBLISHERS):
        book["language"] = "es"
        book["language_source"] = "publisher" if any(sp in p_low for sp in _SPANISH_PUBLISHERS) else "edition"
        return

    if isbn13.startswith(("97884", "978950", "978607", "978968", "978958")):
        book["language"] = "es"
        book["language_source"] = "isbn"
        return

    # 5. English publisher + non-Spanish title
    has_es_title = bool(re.search(r"[áéíóúñ¿¡]|\b(el|la|los|las|un|una|del|sobre|entre|novela|cuentos|relatos)\b", t_low))
    if not has_es_title and any(ep in p_low for ep in _ENGLISH_PUBLISHERS):
        book["language"] = "en"
        book["language_source"] = "publisher"
        return

    # 6. Fallback
    if has_es_title:
        book["language"] = "es"
    elif not book.get("language"):
        book["language"] = "es"
    book["language_source"] = "edition"


def _match_tag_to_genre(tag_raw: str) -> List[str]:
    """Map a single clean genre/tag string to matching macro-genres without false substring collisions."""
    t = tag_raw.strip().lower()
    if not t or any(noise in t for noise in NOISE_TAGS):
        return []

    # Reject 'science' match if tag is clearly 'science fiction' / 'sci-fi'
    is_scifi_tag = ("science fiction" in t or "sci-fi" in t or "ciencia ficcion" in t or "ciencia ficción" in t)
    is_histfic_tag = ("historical fiction" in t or "ficcion historica" in t or "ficción histórica" in t)
    is_fic_prefix = t.startswith("fiction /") or t.startswith("ficción /") or "fiction" in t or "novela" in t

    hits = []
    for genre, phrases in EXACT_GENRE_RULES.items():
        if genre == "Ciencia y Divulgación" and (is_scifi_tag or is_fic_prefix):
            continue
        if genre == "Historia y Memorias" and is_histfic_tag:
            continue
        if genre == "Filosofía" and is_fic_prefix and "philosoph" not in t:
            continue
        for ph in phrases:
            # Exact equality or full word-boundary phrase match
            if t == ph or re.search(r"(?<![a-z0-9áéíóúñ])" + re.escape(ph) + r"(?![a-z0-9áéíóúñ])", t):
                hits.append(genre)
                break
    return hits


def classify_book_taxonomy(book: Dict, taxonomy: Dict):
    scores: Dict[str, float] = {}
    hc_genres = book.get("hc_genres") or []  # list of [tag, count]
    raw_tags = book.get("raw_tags") or []
    shelves = set(book.get("custom_shelves") or [])
    author_low = (book.get("author") or "").strip().lower()
    title_low = (book.get("title") or "").strip().lower()

    # Detect explicit Fiction vs Non-Fiction signal from Hardcover / Google Books / Calibre
    fic_votes = 0
    nf_votes = 0
    for tag, cnt in hc_genres:
        tl = tag.lower()
        if tl in ("fiction", "literary fiction", "science fiction", "fantasy", "horror", "thriller", "mystery", "dystopian", "historical fiction", "romance", "classics", "short stories"):
            fic_votes += max(1, min(cnt, 5))
        elif tl in ("nonfiction", "non-fiction", "science", "philosophy", "psychology", "history", "biography", "memoir", "politics", "economics", "sociology", "essays", "linguistics", "biology"):
            nf_votes += max(1, min(cnt, 5))
    for rt in raw_tags:
        rl = rt.lower()
        if rl == "fiction" or rl.startswith("fiction /") or rl in ("novela", "literary fiction"):
            fic_votes += 2
        elif rl in ("nonfiction", "non-fiction", "ensayo", "science", "philosophy", "psychology"):
            nf_votes += 2
    if "nerd" in shelves or "philosophy" in shelves or "politics" in shelves:
        nf_votes += 3

    # 1. Hardcover community-voted genres (highest quality!)
    for idx, (tag, cnt) in enumerate(hc_genres):
        weight = max(2.0, 9.0 - idx * 1.5) + min(cnt, 20) * 0.2
        for g in _match_tag_to_genre(tag):
            scores[g] = scores.get(g, 0.0) + weight

    # 2. Raw tags (Calibre + Google Books + Open Library)
    for rt in raw_tags:
        # Split Google Books hierarchical "Fiction / Science Fiction / Hard Science Fiction"
        parts = [p.strip() for p in rt.split("/") if p.strip()]
        for part in parts:
            for g in _match_tag_to_genre(part):
                scores[g] = scores.get(g, 0.0) + 3.0

    # 3. User's own Goodreads custom shelves
    if "philosophy" in shelves:
        scores["Filosofía"] = scores.get("Filosofía", 0.0) + 12.0
    if "politics" in shelves:
        scores["Política, Economía y Sociedad"] = scores.get("Política, Economía y Sociedad", 0.0) + 12.0
    if "nerd" in shelves:
        # Boost whichever non-fiction science/psych genre already has signal, else Ciencia y Divulgación
        if scores.get("Psicología y Ciencia Cognitiva", 0) > scores.get("Ciencia y Divulgación", 0):
            scores["Psicología y Ciencia Cognitiva"] = scores.get("Psicología y Ciencia Cognitiva", 0.0) + 8.0
        else:
            scores["Ciencia y Divulgación"] = scores.get("Ciencia y Divulgación", 0.0) + 8.0

    # 4. Author priors (strong stabilizer for Spanish editions with missing tags)
    if author_low in AUTHOR_GENRE_PRIORS:
        prior_g, prior_fic = AUTHOR_GENRE_PRIORS[author_low]
        scores[prior_g] = scores.get(prior_g, 0.0) + 10.0
        if prior_fic == 1:
            fic_votes += 4
        else:
            nf_votes += 4

    # 5. Short story title signal ("cuentos", "relatos", "stories")
    if re.search(r"\b(cuentos|relatos|short stories|other stories)\b", title_low):
        scores["Relatos y Cuentos"] = scores.get("Relatos y Cuentos", 0.0) + 12.0

    # 6. Classic books published before 1930: prefer Classics over Terror for Gothic literature (e.g. Dorian Gray, Wuthering Heights),
    #    keeping Dracula/Lovecraft/Jekyll intact if Horror clearly dominates
    orig_y = book.get("original_pub_year")
    if orig_y and orig_y <= 1930 and fic_votes >= nf_votes:
        scores["Clásicos y Literatura Universal"] = scores.get("Clásicos y Literatura Universal", 0.0) + 6.0

    # 7. Enforce Fiction vs Non-Fiction separation so Sci-Fi novels never land in Science/History!
    clearly_fiction = fic_votes > nf_votes and "nerd" not in shelves and "philosophy" not in shelves and "politics" not in shelves
    clearly_nonfiction = nf_votes > fic_votes + 1

    if clearly_fiction:
        for nf_g in NON_FICTION_SET:
            if nf_g in scores:
                scores[nf_g] *= 0.25
    elif clearly_nonfiction:
        for f_g in list(scores.keys()):
            if f_g not in NON_FICTION_SET:
                scores[f_g] *= 0.35

    # Downweight overly generic Literary Fiction when a specific fiction genre scored strongly
    if "Ficción Literaria y Contemporánea" in scores and len(scores) > 1:
        max_spec = max((v for k, v in scores.items() if k != "Ficción Literaria y Contemporánea"), default=0)
        if max_spec >= 6.0:
            scores["Ficción Literaria y Contemporánea"] *= 0.65

    if scores:
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        primary = ranked[0][0]
        matched_tags = [k for k, v in ranked[:4] if v >= 3.0]
    else:
        primary = "Ficción Literaria y Contemporánea"
        matched_tags = [primary]

    book["primary_genre"] = primary
    book["genres"] = matched_tags or [primary]
    book["is_fiction"] = 0 if primary in NON_FICTION_SET else 1


def enrich_books(books: List[Dict], skip_network: bool = False, download_covers: bool = True) -> Dict:
    taxonomy = load_json(os.path.join(CONFIG_DIR, "taxonomy.json"), {})
    cache_path = os.path.join(CACHE_DIR, "api_cache.json")
    cache = load_json(cache_path, {"books": {}, "authors": {}})
    cache.setdefault("books", {})
    cache.setdefault("authors", {})

    stats = {
        "api_books_fetched": 0,
        "api_authors_fetched": 0,
        "covers_downloaded": 0,
        "covers_present": 0,
    }

    if not skip_network:
        # 1. Fetch book metadata (Google Books + Open Library) for uncached books
        to_fetch_books = []
        for b in books:
            key = b.get("isbn13") or b["id"]
            if key not in cache["books"]:
                to_fetch_books.append((key, b))

        if to_fetch_books:
            print(f"  [Enrich] Consultando metadatos externos para {len(to_fetch_books)} libros...")

            def _worker_book(item):
                key, b = item
                gb = _fetch_google_books(b)
                ol = _fetch_open_library(b)
                return key, {"gb": gb, "ol": ol}

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                for key, res in ex.map(_worker_book, to_fetch_books):
                    cache["books"][key] = res
                    stats["api_books_fetched"] += 1
                    if stats["api_books_fetched"] % 30 == 0:
                        save_json(cache_path, cache)
            save_json(cache_path, cache)

        # 2. Fetch unique author nationality/gender from Wikidata (batched!)
        unique_authors = sorted({b["author"] for b in books if b.get("author")})
        stats["api_authors_fetched"] = _batch_enrich_wikidata_authors(unique_authors, cache["authors"])
        if stats["api_authors_fetched"] > 0:
            save_json(cache_path, cache)

        # 2b. Backfill missing synopses (Goodreads edition first, then Open Library / Google Books)
        from goodreads_fetch import fetch_synopsis_for_book
        need_syn = []
        for b in books:
            key = b.get("isbn13") or b["id"]
            bcache = cache["books"].get(key) or {}
            has_syn = bool((b.get("synopsis") or "").strip() or (bcache.get("synopsis") or "").strip() or ((bcache.get("gb") or {}).get("synopsis") or "").strip())
            if not has_syn and not bcache.get("synopsis_checked"):
                need_syn.append((key, b))
        if need_syn:
            print(f"  [Enrich] Buscando sinopsis faltantes para {len(need_syn)} libros...")

            def _worker_syn(item):
                key, b = item
                syn, src = fetch_synopsis_for_book(b)
                return key, syn, src

            syn_count = 0
            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
                for key, syn, src in ex.map(_worker_syn, need_syn):
                    ent = cache["books"].setdefault(key, {})
                    if syn:
                        ent["synopsis"] = syn
                        ent["synopsis_source"] = src
                        syn_count += 1
                    ent["synopsis_checked"] = True
                    if syn_count and syn_count % 25 == 0:
                        save_json(cache_path, cache)
            save_json(cache_path, cache)
            stats["synopses_fetched"] = syn_count

    # 3. Apply cached metadata + download missing covers
    cover_jobs: List[Tuple[Dict, str, str]] = []
    for b in books:
        key = b.get("isbn13") or b["id"]
        bcache = cache["books"].get(key, {})
        gb = bcache.get("gb") or {}
        ol = bcache.get("ol") or {}

        # Synopsis (prefer cached synopsis from Goodreads/OL/GB, then legacy gb.synopsis)
        if not b.get("synopsis"):
            cached_syn = (bcache.get("synopsis") or gb.get("synopsis") or "").strip()
            if cached_syn:
                b["synopsis"] = cached_syn

        # Raw tags from Google Books categories + Open Library subjects
        extra_tags = list(gb.get("categories") or []) + list(ol.get("subjects") or [])
        if extra_tags:
            b["raw_tags"] = list(dict.fromkeys((b.get("raw_tags") or []) + extra_tags))

        # Original publication year fallback
        if not b.get("original_pub_year") and ol.get("first_publish_year"):
            b["original_pub_year"] = int(ol["first_publish_year"])

        # Pages fallback
        if not b.get("pages") and gb.get("pages"):
            b["pages"] = int(gb["pages"])

        # Author metadata from Wikidata
        acache = cache["authors"].get(b.get("author", ""), {})
        if acache.get("country"):
            b["author_country"] = acache["country"]
            b["author_country_code"] = acache.get("country_code")
        if acache.get("gender"):
            b["author_gender"] = acache["gender"]

        # Cover check (also replace generic/placeholder covers)
        from cover_fetcher import is_cover_missing_or_placeholder
        if is_cover_missing_or_placeholder(b.get("cover_path")):
            b["cover_path"] = None
            slug = slugify_filename(b["title"], 45)
            bid_clean = re.sub(r"[^a-zA-Z0-9]", "_", b["id"])
            fname = f"api_{bid_clean}_{slug}.jpg"
            abs_out = os.path.join(ASSETS_COVERS_DIR, fname)
            rel_out = f"assets/covers/{fname}"
            if os.path.exists(abs_out):
                b["cover_path"] = rel_out
            elif download_covers and not skip_network:
                url = gb.get("cover_url") or ol.get("cover_url")
                if url:
                    cover_jobs.append((b, url, abs_out, rel_out))

        # Normalize genre taxonomy
        classify_book_taxonomy(b, taxonomy)

    if cover_jobs:
        print(f"  [Enrich] Descargando {len(cover_jobs)} portadas en caché local...")

        def _dl(job):
            b, url, abs_out, rel_out = job
            ok = _download_image(url, abs_out)
            if not ok and b.get("isbn13"):
                # Open Library ISBN cover fallback
                ok = _download_image(f"https://covers.openlibrary.org/b/isbn/{b['isbn13']}-M.jpg", abs_out)
            return b, rel_out, ok

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            for b, rel_out, ok in ex.map(_dl, cover_jobs):
                if ok:
                    b["cover_path"] = rel_out
                    stats["covers_downloaded"] += 1

    stats["covers_present"] = sum(1 for b in books if b.get("cover_path"))
    return stats
