import hashlib
import json
import os
import re
import tempfile
import threading
import unicodedata
from datetime import datetime

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(APP_ROOT, "config")
CACHE_DIR = os.path.join(APP_ROOT, "cache")
EBOOKS_CACHE_DIR = os.path.join(CACHE_DIR, "ebooks")
GPB_HTML_DIR = os.path.join(CACHE_DIR, "gpb_html")
ASSETS_COVERS_DIR = os.path.join(APP_ROOT, "assets", "covers")
DATA_DIR = os.path.join(APP_ROOT, "data")
VAULT_DIR = os.path.join(APP_ROOT, "vault")
VAULT_BOOKS_DIR = os.path.join(VAULT_DIR, "Libros")


def _normalize_cross_platform_path(raw: str) -> str:
    """Translate Windows drive paths <-> WSL /mnt/<drive> paths when needed."""
    p = (raw or "").strip()
    if not p:
        return ""
    if os.name != "nt":
        m = re.match(r"^([A-Za-z]):[\\/](.*)$", p)
        if m:
            drive = m.group(1).lower()
            rest = m.group(2).replace("\\", "/")
            wsl_path = f"/mnt/{drive}/{rest}"
            if os.path.exists(wsl_path) or os.path.isdir(f"/mnt/{drive}"):
                return wsl_path
    else:
        m = re.match(r"^/mnt/([A-Za-z])/(.*)$", p)
        if m:
            drive = m.group(1).upper()
            rest = m.group(2).replace("/", "\\")
            return f"{drive}:\\{rest}"
    return os.path.expanduser(p)


def get_secrets_path() -> str:
    env_p = os.environ.get("BIBLIOTECA_SECRETS_PATH", "").strip()
    if env_p:
        return _normalize_cross_platform_path(env_p)
    return os.path.join(CONFIG_DIR, "secrets.json")


def load_secrets() -> dict:
    p = get_secrets_path()
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def resolve_zlibrary_download_dir() -> str:
    """Resolve where EPUBs downloaded via Z-Library are saved.

    Precedence:
      1. BIBLIOTECA_ZLIB_DOWNLOAD_DIR environment variable
      2. 'zlibrary_download_dir' key in config/secrets.json
      3. APP_ROOT/cache/ebooks (keeps Lecturas/ strictly read-only by default)
    """
    env_dir = os.environ.get("BIBLIOTECA_ZLIB_DOWNLOAD_DIR", "").strip()
    if env_dir:
        return _normalize_cross_platform_path(env_dir)
    sec = load_secrets()
    cfg_dir = (sec.get("zlibrary_download_dir") or "").strip()
    if cfg_dir:
        return _normalize_cross_platform_path(cfg_dir)
    return EBOOKS_CACHE_DIR


def resolve_lecturas_dir() -> str:
    """Resolve the read-only Lecturas/ source directory.

    Precedence:
      1. BIBLIOTECA_LECTURAS_DIR environment variable
      2. 'lecturas_dir' key in config/secrets.json
      3. Parent directory of APP_ROOT (legacy layout inside Lecturas/)
    """
    env_dir = os.environ.get("BIBLIOTECA_LECTURAS_DIR", "").strip()
    if env_dir:
        return _normalize_cross_platform_path(env_dir)
    sec_path = os.path.join(CONFIG_DIR, "secrets.json")
    if os.path.isfile(sec_path):
        try:
            with open(sec_path, "r", encoding="utf-8") as f:
                sec = json.load(f)
            cfg_dir = (sec.get("lecturas_dir") or "").strip()
            if cfg_dir:
                return _normalize_cross_platform_path(cfg_dir)
        except Exception:
            pass
    return os.path.dirname(APP_ROOT)


LECTURAS_DIR = resolve_lecturas_dir()

def get_gpb_drive_folder_id() -> str:
    env_id = os.environ.get("GPB_DRIVE_FOLDER_ID", "").strip()
    if env_id:
        return env_id
    sec = load_json(os.path.join(CONFIG_DIR, "secrets.json"), {})
    return (sec.get("gpb_drive_folder_id") or "").strip()


GPB_DRIVE_FOLDER_ID = os.environ.get("GPB_DRIVE_FOLDER_ID", "").strip()

COLOR_MAP_HEX = {
    "yellow": "#fde096",
    "green": "#c5e1a5",
    "blue": "#93e3ed",
    "red": "#ffb8a1",
    "pink": "#ffb8a1",
    "none": "#cbd5e1",
}

GPB_HEX_TO_COLOR = {
    "#fde096": "yellow",
    "#fff2a6": "yellow",
    "#fce8b2": "yellow",
    "#c5e1a5": "green",
    "#b7e1cd": "green",
    "#93e3ed": "blue",
    "#a4c2f4": "blue",
    "#ffb8a1": "red",
    "#f4c7c3": "red",
    "#f8bbd0": "red",
}

# Kobo Clara/Libra Colour color codes (0=yellow, 1=red/pink, 2=blue, 3=green, 4=default/yellow-amber)
KOBO_COLOR_MAP = {
    0: ("yellow", "#fde096"),
    1: ("red", "#ffb8a1"),
    2: ("blue", "#93e3ed"),
    3: ("green", "#c5e1a5"),
    4: ("yellow", "#fde096"),
}

SPANISH_MONTHS = {
    "enero": 1, "ene": 1,
    "febrero": 2, "feb": 2,
    "marzo": 3, "mar": 3,
    "abril": 4, "abr": 4,
    "mayo": 5, "may": 5,
    "junio": 6, "jun": 6,
    "julio": 7, "jul": 7,
    "agosto": 8, "ago": 8,
    "septiembre": 9, "sep": 9, "setiembre": 9,
    "octubre": 10, "oct": 10,
    "noviembre": 11, "nov": 11,
    "diciembre": 12, "dic": 12,
}

ENGLISH_MONTHS = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}


def ensure_dirs():
    for d in [CONFIG_DIR, CACHE_DIR, GPB_HTML_DIR, ASSETS_COVERS_DIR, DATA_DIR, VAULT_DIR, VAULT_BOOKS_DIR]:
        os.makedirs(d, exist_ok=True)


def norm_text(s: str) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return " ".join(s.split())


def norm_title_core(s: str) -> str:
    if not s:
        return ""
    # Strip subtitle after ':', ';', '|', em-dash, '. ', or Play Books comma-subtitles
    base = re.split(r"[:;|—–]|\.\s+|,\s+(?:el|la|los|las|un|una|the|a|an)\b", s, maxsplit=1, flags=re.IGNORECASE)[0]
    base = re.sub(r"\([^)]*\)", " ", base)
    return norm_text(base)


def author_last_name(author: str) -> str:
    if not author:
        return ""
    a = author.strip()
    if "," in a:
        part = a.split(",")[0].strip()
    else:
        parts = a.split()
        part = parts[-1] if parts else a
    return norm_text(part)


def clean_isbn(val: str) -> str:
    if not val:
        return ""
    cleaned = re.sub(r'[^0-9Xx]', '', val)
    return cleaned.upper()


def slugify_filename(name: str, max_len: int = 80) -> str:
    if not name:
        return "sin_titulo"
    # Keep Spanish accents readable in Obsidian filenames, remove forbidden Windows chars
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = cleaned.rstrip(". ")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(". ")
    return cleaned or "sin_titulo"


def stable_id(prefix: str, *parts: str) -> str:
    raw = "|".join(str(p or "") for p in parts)
    h = hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return f"{prefix}:{h}"


def parse_human_date(text: str) -> str:
    """Parse Spanish ('15 de marzo de 2025') or English ('March 15, 2025') or ISO dates into YYYY-MM-DD."""
    if not text:
        return ""
    t = text.strip()
    # ISO already
    m_iso = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[T\s](\d{2}:\d{2}(?::\d{2})?))?", t)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        ts = f"T{m_iso.group(4)}" if m_iso.group(4) else ""
        return f"{y:04d}-{mo:02d}-{d:02d}{ts}"

    low = unicodedata.normalize("NFKD", t.lower())
    low = "".join(c for c in low if not unicodedata.combining(c))

    # Spanish: "15 de marzo de 2025" or "15 mar 2025"
    m_es = re.search(r"(\d{1,2})\s+(?:de\s+)?([a-z]+)\.?\s+(?:de\s+|del\s+)?(\d{4})", low)
    if m_es:
        day = int(m_es.group(1))
        mon_str = m_es.group(2)
        year = int(m_es.group(3))
        mon = SPANISH_MONTHS.get(mon_str) or ENGLISH_MONTHS.get(mon_str)
        if mon:
            return f"{year:04d}-{mon:02d}-{day:02d}"

    # English: "March 15, 2025" or "Mar 15 2025"
    m_en = re.search(r"([a-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", low)
    if m_en:
        mon_str = m_en.group(1)
        day = int(m_en.group(2))
        year = int(m_en.group(3))
        mon = ENGLISH_MONTHS.get(mon_str) or SPANISH_MONTHS.get(mon_str)
        if mon:
            return f"{year:04d}-{mon:02d}-{day:02d}"

    return ""


_JSON_LOCKS_GUARD = threading.Lock()
_JSON_LOCKS = {}


def get_json_lock(path: str) -> threading.Lock:
    key = os.path.abspath(path)
    with _JSON_LOCKS_GUARD:
        lk = _JSON_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _JSON_LOCKS[key] = lk
        return lk


def load_json(path: str, default=None):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {} if default is None else default


def _write_json_unlocked(path: str, data):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        raise


def save_json(path: str, data):
    lk = get_json_lock(path)
    with lk:
        _write_json_unlocked(path, data)


def update_json(path: str, default_factory, mutator):
    """Atomically load, mutate, and save a JSON file under its per-path lock."""
    lk = get_json_lock(path)
    with lk:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = default_factory() if callable(default_factory) else default_factory
        res = mutator(data)
        if res is not None:
            data = res
        _write_json_unlocked(path, data)
        return data


DEFAULT_NON_FICTION_GENRES = {
    "Filosofía",
    "Psicología y Ciencia Cognitiva",
    "Ciencia y Divulgación",
    "Política, Economía y Sociedad",
    "Historia y Memorias",
}


_TAXONOMY_CACHE_LOCK = threading.Lock()
_TAXONOMY_CACHE = {"sig": None, "data": {}}


def load_taxonomy() -> dict:
    tax_path = os.path.join(CONFIG_DIR, "taxonomy.json")
    try:
        st = os.stat(tax_path)
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        sig = None
    with _TAXONOMY_CACHE_LOCK:
        if _TAXONOMY_CACHE["sig"] == sig and sig is not None:
            return _TAXONOMY_CACHE["data"]
    data = load_json(tax_path, {}) if sig is not None else {}
    with _TAXONOMY_CACHE_LOCK:
        _TAXONOMY_CACHE["sig"] = sig
        _TAXONOMY_CACHE["data"] = data
    return data


def get_macro_genres() -> list:
    tax = load_taxonomy()
    mg = tax.get("macro_genres") or {}
    if isinstance(mg, dict) and mg:
        return list(mg.keys())
    return [
        "Ciencia Ficción",
        "Fantasía",
        "Terror y Horror Cósmico",
        "Thriller, Misterio y Policiaca",
        "Ficción Literaria y Contemporánea",
        "Clásicos y Literatura Universal",
        "Relatos y Cuentos",
        "Filosofía",
        "Psicología y Ciencia Cognitiva",
        "Ciencia y Divulgación",
        "Política, Economía y Sociedad",
        "Historia y Memorias",
    ]


def get_nonfiction_genres() -> set:
    tax = load_taxonomy()
    nf = tax.get("non_fiction_genres")
    if isinstance(nf, list) and nf:
        return set(nf)
    return set(DEFAULT_NON_FICTION_GENRES)
