"""
Stdlib-only client for Z-Library EAPI (mobile/app JSON API).

Supports:
- Authentication via `remix_userid` + `remix_userkey` cookies (recommended)
  or `email` + `password` login with cached session tokens.
- Daily download quota inspection (`GET /eapi/user/profile`).
- EPUB book search (`POST /eapi/book/search`) ranked for a library book.
- Verified EPUB download (`GET /eapi/book/{id}/{hash}/file`) saved atomically
  into `resolve_zlibrary_download_dir()` (default: `cache/ebooks/`) with a
  book-id manifest so `quote_context` matches it immediately.
"""

import gzip
import ipaddress
import json
import os
import re
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from utils import (
    CACHE_DIR,
    author_last_name,
    clean_isbn,
    load_json,
    load_secrets,
    norm_text,
    norm_title_core,
    resolve_zlibrary_download_dir,
    save_json,
    slugify_filename,
)

DEFAULT_ZLIBRARY_DOMAIN = "https://zlib.bz"
DEFAULT_USER_AGENT = "ZLibraryAndroid/1.1.9"
SESSION_CACHE_PATH = os.path.join(CACHE_DIR, "zlibrary_session.json")
MANIFEST_FILENAME = ".zlibrary_manifest.json"
MAX_EPUB_BYTES = 150 * 1024 * 1024  # 150 MB safety cap
HTTP_TIMEOUT_SECONDS = 25
DOWNLOAD_TIMEOUT_SECONDS = 90

_SESSION_LOCK = threading.Lock()
_MEM_SESSION: Dict[str, str] = {}


class ZLibraryError(RuntimeError):
    """Base error for Z-Library API operations."""

    def __init__(self, message: str, status_code: int = 502, code: str = "zlibrary_error"):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class ZLibraryNotConfiguredError(ZLibraryError):
    def __init__(self, message: str = "Z-Library no está configurado en config/secrets.json."):
        super().__init__(message, status_code=400, code="not_configured")


class ZLibraryAuthError(ZLibraryError):
    def __init__(self, message: str = "Credenciales o sesión de Z-Library inválidas o caducadas."):
        super().__init__(message, status_code=401, code="auth_error")


class ZLibraryQuotaError(ZLibraryError):
    def __init__(self, message: str = "No te quedan descargas diarias disponibles en Z-Library hoy."):
        super().__init__(message, status_code=429, code="quota_exceeded")


# ==================== CONFIG & SESSION ====================


def _normalize_domain(raw: str) -> str:
    d = (raw or "").strip()
    if not d:
        return DEFAULT_ZLIBRARY_DOMAIN
    if not re.match(r"^https?://", d, flags=re.IGNORECASE):
        d = "https://" + d
    parsed = urllib.parse.urlparse(d)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ZLibraryError(f"Dominio de Z-Library inválido: {raw!r}", status_code=400, code="invalid_domain")
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")


def get_zlibrary_config() -> Dict[str, str]:
    """Load Z-Library config from environment variables or secrets.json."""
    sec = load_secrets()

    def _pick(env_key: str, sec_key: str, default: str = "") -> str:
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
        raw = sec.get(sec_key)
        if raw is None:
            return default
        return str(raw).strip() or default

    domain_raw = _pick("ZLIBRARY_DOMAIN", "zlibrary_domain", DEFAULT_ZLIBRARY_DOMAIN)
    try:
        domain = _normalize_domain(domain_raw)
    except ZLibraryError:
        domain = DEFAULT_ZLIBRARY_DOMAIN

    return {
        "domain": domain,
        "remix_userid": _pick("ZLIBRARY_REMIX_USERID", "zlibrary_remix_userid") or _pick("REMIX_USERID", "remix_userid"),
        "remix_userkey": _pick("ZLIBRARY_REMIX_USERKEY", "zlibrary_remix_userkey") or _pick("REMIX_USERKEY", "remix_userkey"),
        "email": _pick("ZLIBRARY_EMAIL", "zlibrary_email"),
        "password": _pick("ZLIBRARY_PASSWORD", "zlibrary_password"),
        "user_agent": _pick("ZLIBRARY_USER_AGENT", "zlibrary_user_agent", DEFAULT_USER_AGENT),
        "download_dir": resolve_zlibrary_download_dir(),
    }


def is_zlibrary_configured(cfg: Optional[Dict[str, str]] = None) -> bool:
    c = cfg or get_zlibrary_config()
    has_cookies = bool(c.get("remix_userid") and c.get("remix_userkey"))
    has_login = bool(c.get("email") and c.get("password"))
    return has_cookies or has_login


def _validate_remote_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ZLibraryError("URL de descarga de Z-Library inválida.", status_code=502, code="invalid_url")
    host = parsed.hostname.lower().strip("[]")
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise ZLibraryError("URL de descarga bloqueada por seguridad.", status_code=502, code="blocked_url")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ZLibraryError("URL de descarga apunta a una dirección no pública.", status_code=502, code="blocked_url")
    except ValueError:
        pass
    return url


def _load_cached_session(domain: str, email: str) -> Tuple[str, str]:
    with _SESSION_LOCK:
        if (
            _MEM_SESSION.get("domain") == domain
            and _MEM_SESSION.get("email") == email
            and _MEM_SESSION.get("remix_userid")
            and _MEM_SESSION.get("remix_userkey")
        ):
            return _MEM_SESSION["remix_userid"], _MEM_SESSION["remix_userkey"]
    data = load_json(SESSION_CACHE_PATH, {})
    if (
        isinstance(data, dict)
        and data.get("domain") == domain
        and data.get("email") == email
        and data.get("remix_userid")
        and data.get("remix_userkey")
    ):
        uid = str(data["remix_userid"]).strip()
        ukey = str(data["remix_userkey"]).strip()
        with _SESSION_LOCK:
            _MEM_SESSION.update({"domain": domain, "email": email, "remix_userid": uid, "remix_userkey": ukey})
        return uid, ukey
    return "", ""


def _save_cached_session(domain: str, email: str, uid: str, ukey: str) -> None:
    payload = {
        "domain": domain,
        "email": email,
        "remix_userid": str(uid),
        "remix_userkey": str(ukey),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    with _SESSION_LOCK:
        _MEM_SESSION.update(payload)
    try:
        save_json(SESSION_CACHE_PATH, payload)
        try:
            os.chmod(SESSION_CACHE_PATH, 0o600)
        except OSError:
            pass
    except Exception:
        pass


def _clear_cached_session() -> None:
    with _SESSION_LOCK:
        _MEM_SESSION.clear()
    try:
        if os.path.isfile(SESSION_CACHE_PATH):
            os.unlink(SESSION_CACHE_PATH)
    except OSError:
        pass


# ==================== HTTP / EAPI LAYER ====================


def _build_headers(cfg: Dict[str, str], uid: str = "", ukey: str = "", content_type: Optional[str] = None) -> Dict[str, str]:
    headers = {
        "User-Agent": cfg.get("user_agent") or DEFAULT_USER_AGENT,
        "Accept": "application/json, text/plain, */*",
        "Accept-Encoding": "gzip",
        "source": "android",
    }
    if content_type:
        headers["Content-Type"] = content_type
    if uid and ukey:
        headers["Cookie"] = f"remix_userid={uid}; remix_userkey={ukey}"
        headers["remix-userid"] = str(uid)
        headers["remix-userkey"] = str(ukey)
    return headers


def _decode_response_bytes(raw: bytes, content_encoding: str = "") -> str:
    if "gzip" in (content_encoding or "").lower() or raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except Exception:
            pass
    return raw.decode("utf-8", errors="replace")


def _extract_cookies_from_headers(headers) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if headers is None:
        return out
    get_all = getattr(headers, "get_all", None)
    raw_list = get_all("Set-Cookie") if callable(get_all) else []
    if not raw_list:
        val = headers.get("Set-Cookie")
        if val:
            raw_list = [val]
    for line in raw_list:
        for name in ("remix_userid", "remix_userkey"):
            m = re.search(rf"(?:^|[;,\s]){name}=([^;\s,]+)", line)
            if m:
                out[name] = m.group(1).strip()
    return out


def _http_json(
    url: str,
    method: str = "GET",
    form_fields: Optional[List[Tuple[str, str]]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = HTTP_TIMEOUT_SECONDS,
) -> Tuple[int, Dict, Dict[str, str]]:
    data = None
    hdrs = dict(headers or {})
    if form_fields is not None:
        data = urllib.parse.urlencode(form_fields).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")

    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read()
            text = _decode_response_bytes(raw, resp.headers.get("Content-Encoding", ""))
            cookies = _extract_cookies_from_headers(resp.headers)
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read()
            text = _decode_response_bytes(raw, exc.headers.get("Content-Encoding", "") if exc.headers else "")
        except Exception:
            text = ""
        if status in (401, 403):
            if "<html" in text.lower() or "cloudflare" in text.lower() or "just a moment" in text.lower():
                raise ZLibraryError(
                    "Z-Library bloqueó la petición (Cloudflare/WAF). Prueba a usar tus cookies remix_userid/remix_userkey o cambia zlibrary_domain en config/secrets.json.",
                    status_code=502,
                    code="waf_blocked",
                )
            raise ZLibraryAuthError(
                "Z-Library rechazó la autenticación (401/403). Revisa remix_userid y remix_userkey en config/secrets.json."
            )
        try:
            parsed_err = json.loads(text)
            msg = parsed_err.get("error") or parsed_err.get("message") or f"HTTP {status}"
        except Exception:
            msg = f"Z-Library devolvió HTTP {status}"
        raise ZLibraryError(str(msg), status_code=502, code="http_error")
    except urllib.error.URLError as exc:
        raise ZLibraryError(
            f"No se pudo conectar con Z-Library ({exc.reason}). Comprueba tu conexión o el dominio en zlibrary_domain.",
            status_code=502,
            code="network_error",
        )
    except TimeoutError:
        raise ZLibraryError("Tiempo de espera agotado al conectar con Z-Library.", status_code=504, code="timeout")

    try:
        payload = json.loads(text)
    except Exception:
        low = text.lower()
        if "cloudflare" in low or "captcha" in low or "just a moment" in low or "<html" in low:
            raise ZLibraryError(
                "Z-Library devolvió una página HTML en lugar de JSON (posible bloqueo WAF o dominio caído). Revisa zlibrary_domain y tus cookies en config/secrets.json.",
                status_code=502,
                code="non_json_response",
            )
        raise ZLibraryError("Respuesta inesperada (no JSON) de Z-Library.", status_code=502, code="invalid_json")

    if not isinstance(payload, dict):
        raise ZLibraryError("Formato de respuesta inesperado de Z-Library.", status_code=502, code="invalid_json")
    return status, payload, cookies


def _login_with_credentials(cfg: Dict[str, str]) -> Tuple[str, str]:
    email = cfg.get("email") or ""
    password = cfg.get("password") or ""
    if not email or not password:
        raise ZLibraryNotConfiguredError()

    url = f"{cfg['domain']}/eapi/user/login"
    _, payload, cookies = _http_json(
        url,
        method="POST",
        form_fields=[("email", email), ("password", password)],
        headers=_build_headers(cfg, content_type="application/x-www-form-urlencoded"),
    )
    if payload.get("success") == 0:
        err = payload.get("error") or payload.get("message") or "Error al iniciar sesión en Z-Library."
        raise ZLibraryAuthError(str(err))

    user = payload.get("user") if isinstance(payload.get("user"), dict) else {}
    uid = str(user.get("id") or payload.get("remix_userid") or cookies.get("remix_userid") or "").strip()
    ukey = str(user.get("remix_userkey") or payload.get("remix_userkey") or cookies.get("remix_userkey") or "").strip()
    if not uid or not ukey:
        raise ZLibraryAuthError(
            "No se recibieron remix_userid/remix_userkey tras el login. Configúralos directamente desde tu navegador en config/secrets.json."
        )
    _save_cached_session(cfg["domain"], email, uid, ukey)
    return uid, ukey


def _resolve_session(cfg: Dict[str, str], force_relogin: bool = False) -> Tuple[str, str]:
    if not is_zlibrary_configured(cfg):
        raise ZLibraryNotConfiguredError()

    if cfg.get("remix_userid") and cfg.get("remix_userkey"):
        return cfg["remix_userid"], cfg["remix_userkey"]

    email = cfg.get("email") or ""
    if not force_relogin:
        uid, ukey = _load_cached_session(cfg["domain"], email)
        if uid and ukey:
            return uid, ukey
    else:
        _clear_cached_session()
    return _login_with_credentials(cfg)


def _eapi_request(
    endpoint: str,
    method: str = "GET",
    form_fields: Optional[List[Tuple[str, str]]] = None,
    cfg: Optional[Dict[str, str]] = None,
) -> Dict:
    c = cfg or get_zlibrary_config()
    uid, ukey = _resolve_session(c, force_relogin=False)
    url = f"{c['domain']}{endpoint}"
    can_relogin = bool(c.get("email") and c.get("password") and not (c.get("remix_userid") and c.get("remix_userkey")))

    for attempt in range(2):
        try:
            _, payload, _ = _http_json(
                url,
                method=method,
                form_fields=form_fields,
                headers=_build_headers(
                    c,
                    uid=uid,
                    ukey=ukey,
                    content_type="application/x-www-form-urlencoded" if form_fields is not None else None,
                ),
            )
            if payload.get("success") == 0:
                err_txt = str(payload.get("error") or payload.get("message") or "Error de Z-Library")
                low = err_txt.lower()
                if any(tok in low for tok in ("auth", "login", "unauthorized", "token", "userkey", "access denied")):
                    if attempt == 0 and can_relogin:
                        uid, ukey = _resolve_session(c, force_relogin=True)
                        continue
                    raise ZLibraryAuthError(err_txt)
                if any(tok in low for tok in ("limit", "daily", "quota", "exceeded")):
                    raise ZLibraryQuotaError(err_txt)
                raise ZLibraryError(err_txt, status_code=502, code="api_error")
            return payload
        except ZLibraryAuthError:
            if attempt == 0 and can_relogin:
                uid, ukey = _resolve_session(c, force_relogin=True)
                continue
            raise
    raise ZLibraryAuthError()


# ==================== QUOTA / PROFILE ====================


def _to_int_or_none(val) -> Optional[int]:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def parse_quota_payload(payload: Dict) -> Dict:
    """Normalize Z-Library /eapi/user/profile quota fields across API variants."""
    user = payload.get("user") if isinstance(payload.get("user"), dict) else payload
    if not isinstance(user, dict):
        user = {}

    used = None
    for key in ("downloads_today", "dailyDownloadsCount", "downloadsToday", "daily_downloads_count"):
        used = _to_int_or_none(user.get(key))
        if used is not None:
            break

    limit = None
    for key in ("downloads_limit", "dailyDownloadLimit", "downloadsLimit", "daily_downloads_limit"):
        limit = _to_int_or_none(user.get(key))
        if limit is not None:
            break

    remaining = None
    for key in ("downloads_left", "downloadsLeft", "daily_remaining", "dailyRemaining", "remaining_downloads"):
        remaining = _to_int_or_none(user.get(key))
        if remaining is not None:
            break

    if remaining is None and limit is not None and used is not None:
        remaining = max(0, limit - used)
    elif used is None and limit is not None and remaining is not None:
        used = max(0, limit - remaining)

    reset_at = (
        user.get("downloads_reset_at")
        or user.get("downloadsResetAt")
        or user.get("daily_reset")
        or ""
    )
    return {
        "limit": limit,
        "used": used,
        "remaining": remaining,
        "reset_at": str(reset_at) if reset_at else "",
    }


def get_quota(cfg: Optional[Dict[str, str]] = None) -> Dict:
    c = cfg or get_zlibrary_config()
    if not is_zlibrary_configured(c):
        return {
            "configured": False,
            "limit": None,
            "used": None,
            "remaining": None,
            "reset_at": "",
            "domain": c["domain"],
        }
    payload = _eapi_request("/eapi/user/profile", method="GET", cfg=c)
    q = parse_quota_payload(payload)
    q["configured"] = True
    q["domain"] = c["domain"]
    return q


# ==================== BOOK SEARCH ====================


def _clean_search_title(title: str) -> str:
    if not title:
        return ""
    # Remove trailing series info in parentheses like "(The Stormlight Archive, #1)" or "(Spanish Edition)"
    cleaned = re.sub(r"\s*\([^)]*\)\s*", " ", title)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -–—:;,.")
    return cleaned or title.strip()


def _guess_preferred_language(book: Dict) -> str:
    lang = norm_text(book.get("language") or "")
    if lang in ("es", "spa", "spanish", "espanol", "castellano"):
        return "spanish"
    if lang in ("en", "eng", "english", "ingles"):
        return "english"
    # Infer heuristically from title Spanish accents/articles
    title = book.get("title") or ""
    if re.search(r"[áéíóúñü¿¡]", title, flags=re.IGNORECASE):
        return "spanish"
    low_words = set(norm_text(title).split())
    es_markers = {"el", "la", "los", "las", "del", "una", "sobre", "historia", "vida", "mundo", "cielo"}
    en_markers = {"the", "and", "of", "with", "into", "from", "guide", "about", "what", "why"}
    es_hits = len(low_words & es_markers)
    en_hits = len(low_words & en_markers)
    if es_hits > en_hits:
        return "spanish"
    if en_hits > es_hits:
        return "english"
    return ""


def _format_filesize(size_bytes: Optional[int], fallback_str: str = "") -> str:
    if fallback_str:
        return fallback_str
    if not size_bytes or size_bytes <= 0:
        return ""
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    if size_bytes >= 1024:
        return f"{round(size_bytes / 1024)} KB"
    return f"{size_bytes} B"


def _normalize_search_item(raw: Dict) -> Optional[Dict]:
    if not isinstance(raw, dict):
        return None
    ext = str(raw.get("extension") or raw.get("format") or "").strip().lower()
    if ext not in ("epub", "kepub"):
        return None
    bid = str(raw.get("id") or "").strip()
    bhash = str(raw.get("hash") or "").strip()
    if not bid or not bhash:
        return None

    size_bytes = _to_int_or_none(raw.get("filesize") or raw.get("size"))
    size_str = _format_filesize(size_bytes, str(raw.get("filesizeString") or raw.get("sizeString") or "").strip())
    year_val = str(raw.get("year") or "").strip()
    if year_val == "0":
        year_val = ""
    pages_val = _to_int_or_none(raw.get("pages"))

    return {
        "id": bid,
        "hash": bhash,
        "title": str(raw.get("title") or "").strip(),
        "author": str(raw.get("author") or "").strip(),
        "year": year_val,
        "language": str(raw.get("language") or "").strip(),
        "publisher": str(raw.get("publisher") or "").strip(),
        "extension": ext,
        "filesize_bytes": size_bytes,
        "filesize_str": size_str,
        "pages": pages_val if (pages_val and pages_val > 0) else None,
        "isbn": str(raw.get("isbn") or "").strip(),
        "cover": str(raw.get("cover") or "").strip(),
    }


def _score_candidate(cand: Dict, book: Dict, pref_lang: str) -> float:
    score = 0.0
    target_titles = [
        norm_text(book.get("title") or ""),
        norm_title_core(book.get("title") or ""),
        norm_text(book.get("original_title") or ""),
        norm_title_core(book.get("original_title") or ""),
    ]
    target_titles = [t for t in dict.fromkeys(target_titles) if t]

    ct = norm_text(cand.get("title") or "")
    ct_core = norm_title_core(cand.get("title") or "")
    for tt in target_titles:
        if ct == tt or ct_core == tt:
            score = max(score, 100.0)
        elif len(tt) >= 5 and (tt in ct or ct in tt):
            score = max(score, 80.0)
        else:
            t_set = {w for w in tt.split() if len(w) >= 3}
            c_set = {w for w in ct.split() if len(w) >= 3}
            if t_set and c_set:
                ov = len(t_set & c_set) / max(1, min(len(t_set), len(c_set)))
                score = max(score, ov * 70.0)

    a_last = author_last_name(book.get("author") or "")
    ca = norm_text(cand.get("author") or "")
    if a_last and a_last in ca:
        score += 25.0

    # Language preference boost (helps pick Spanish edition for Spanish quotes, etc.)
    clang = norm_text(cand.get("language") or "")
    if pref_lang and clang and (pref_lang in clang or clang in pref_lang):
        score += 18.0

    # Prefer EPUB over KEPUB slightly, and non-trivial file sizes
    if cand.get("extension") == "epub":
        score += 4.0
    if cand.get("filesize_bytes") and cand["filesize_bytes"] > 20_000:
        score += 2.0

    return round(score, 2)


def _build_search_queries(book: Dict, custom_query: Optional[str] = None) -> List[str]:
    if custom_query and custom_query.strip():
        return [custom_query.strip()]

    queries: List[str] = []
    title_clean = _clean_search_title(book.get("title") or "")
    orig_clean = _clean_search_title(book.get("original_title") or "")
    author = (book.get("author") or "").strip()
    a_last = author.split()[-1] if author else ""

    if title_clean and a_last:
        queries.append(f"{title_clean} {a_last}")
    if title_clean:
        queries.append(title_clean)
    if orig_clean and norm_text(orig_clean) != norm_text(title_clean):
        if a_last:
            queries.append(f"{orig_clean} {a_last}")
        queries.append(orig_clean)
    isbn = clean_isbn(book.get("isbn13") or "") or clean_isbn(book.get("isbn") or "")
    if isbn:
        queries.append(isbn)

    deduped: List[str] = []
    seen = set()
    for q in queries:
        qn = q.strip()
        if qn and qn.lower() not in seen:
            seen.add(qn.lower())
            deduped.append(qn)
    return deduped


def _eapi_search_once(
    query: str,
    cfg: Dict[str, str],
    language: Optional[str] = None,
    limit: int = 16,
) -> List[Dict]:
    fields: List[Tuple[str, str]] = [
        ("message", query),
        ("page", "1"),
        ("limit", str(max(10, min(50, int(limit))))),
        ("extensions[]", "epub"),
    ]
    if language and language.strip():
        fields.append(("languages[]", language.strip().lower()))

    payload = _eapi_request("/eapi/book/search", method="POST", form_fields=fields, cfg=cfg)
    raw_books = payload.get("books")
    if not isinstance(raw_books, list):
        return []
    out = []
    for item in raw_books:
        norm = _normalize_search_item(item)
        if norm:
            out.append(norm)
    return out


def search_epubs_for_book(
    book: Dict,
    custom_query: Optional[str] = None,
    language: Optional[str] = None,
    limit: int = 8,
    cfg: Optional[Dict[str, str]] = None,
) -> Dict:
    """Search Z-Library for EPUB editions matching `book` without spending any download."""
    c = cfg or get_zlibrary_config()
    if not is_zlibrary_configured(c):
        raise ZLibraryNotConfiguredError()

    queries = _build_search_queries(book, custom_query=custom_query)
    if not queries:
        raise ZLibraryError("No hay título ni autor para buscar en Z-Library.", status_code=400, code="empty_query")

    used_query = queries[0]
    found: List[Dict] = []
    for q in queries:
        used_query = q
        found = _eapi_search_once(q, cfg=c, language=language, limit=max(16, limit * 2))
        if found:
            break

    # Deduplicate by (id, hash) and rank
    pref_lang = norm_text(language or "") or _guess_preferred_language(book)
    dedup: Dict[Tuple[str, str], Dict] = {}
    for item in found:
        key = (item["id"], item["hash"])
        if key not in dedup:
            item["score"] = _score_candidate(item, book, pref_lang)
            dedup[key] = item

    ranked = sorted(dedup.values(), key=lambda x: (-x["score"], x.get("title") or ""))[: max(1, min(20, int(limit)))]

    # Always return current daily quota alongside search results so the UI can warn accurately
    quota = get_quota(cfg=c)
    return {
        "query": used_query,
        "results": ranked,
        "quota": quota,
    }


# ==================== MANIFEST & EPUB DOWNLOAD ====================


def get_manifest_path(download_dir: Optional[str] = None) -> str:
    d = download_dir or resolve_zlibrary_download_dir()
    return os.path.join(d, MANIFEST_FILENAME)


def load_download_manifest(download_dir: Optional[str] = None) -> Dict[str, Dict]:
    data = load_json(get_manifest_path(download_dir), {})
    return data if isinstance(data, dict) else {}


def _record_manifest_entry(
    download_dir: str,
    book_id: str,
    filename: str,
    zl_id: str,
    zl_hash: str,
    title: str,
    author: str,
) -> None:
    if not book_id:
        return
    mpath = get_manifest_path(download_dir)
    manifest = load_download_manifest(download_dir)
    manifest[book_id] = {
        "filename": filename,
        "zl_id": str(zl_id),
        "zl_hash": str(zl_hash),
        "title": title,
        "author": author,
        "downloaded_at": datetime.now().isoformat(timespec="seconds"),
    }
    save_json(mpath, manifest)


def _validate_epub_file(path: str) -> None:
    if not os.path.isfile(path) or os.path.getsize(path) < 100:
        raise ZLibraryError(
            "El archivo descargado desde Z-Library está vacío o incompleto.",
            status_code=502,
            code="invalid_epub",
        )
    if not zipfile.is_zipfile(path):
        raise ZLibraryError(
            "Z-Library no devolvió un EPUB válido (posible página de aviso, límite o bloqueo temporal).",
            status_code=502,
            code="invalid_epub",
        )
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = [n.lower() for n in zf.namelist()]
            has_epub_marker = any(
                n == "mimetype"
                or n.endswith(".opf")
                or n.endswith((".xhtml", ".html", ".htm"))
                for n in names
            )
            if not has_epub_marker:
                raise ZLibraryError(
                    "El archivo ZIP descargado no contiene estructura de EPUB válida.",
                    status_code=502,
                    code="invalid_epub",
                )
    except ZLibraryError:
        raise
    except Exception as exc:
        raise ZLibraryError(f"El EPUB descargado está dañado ({exc}).", status_code=502, code="invalid_epub")


def download_epub_for_book(
    book: Dict,
    zl_id: str,
    zl_hash: str,
    zl_title: str = "",
    zl_author: str = "",
    cfg: Optional[Dict[str, str]] = None,
) -> Dict:
    """
    Spend 1 Z-Library daily download to fetch a specific EPUB and store it locally.
    Always checks remaining quota first and validates the resulting EPUB before saving.
    """
    c = cfg or get_zlibrary_config()
    if not is_zlibrary_configured(c):
        raise ZLibraryNotConfiguredError()

    clean_id = str(zl_id or "").strip()
    clean_hash = str(zl_hash or "").strip()
    if not re.match(r"^[A-Za-z0-9_-]{1,32}$", clean_id) or not re.match(r"^[A-Za-z0-9_-]{1,64}$", clean_hash):
        raise ZLibraryError("Identificador de libro de Z-Library inválido.", status_code=400, code="invalid_book_id")

    # 1. Verify quota before spending a download
    quota_before = get_quota(cfg=c)
    if quota_before.get("remaining") is not None and quota_before["remaining"] <= 0:
        raise ZLibraryQuotaError("Has agotado tu límite diario de descargas en Z-Library.")

    # 2. Request direct download link
    file_resp = _eapi_request(f"/eapi/book/{clean_id}/{clean_hash}/file", method="GET", cfg=c)
    file_obj = file_resp.get("file") if isinstance(file_resp.get("file"), dict) else file_resp

    if file_obj.get("allowDownload") is False:
        desc = file_obj.get("description") or file_resp.get("error") or "Z-Library no permite descargar este archivo ahora."
        low = str(desc).lower()
        if "limit" in low or "daily" in low:
            raise ZLibraryQuotaError(str(desc))
        raise ZLibraryError(str(desc), status_code=502, code="download_not_allowed")

    download_link = str(file_obj.get("downloadLink") or file_resp.get("downloadLink") or "").strip()
    if not download_link:
        raise ZLibraryError("Z-Library no devolvió enlace de descarga para este EPUB.", status_code=502, code="missing_download_link")
    if download_link.startswith("/"):
        download_link = f"{c['domain']}{download_link}"
    _validate_remote_url(download_link)

    # 3. Stream binary into temporary file inside destination dir
    download_dir = c["download_dir"]
    os.makedirs(download_dir, exist_ok=True)

    uid, ukey = _resolve_session(c, force_relogin=False)
    dl_headers = _build_headers(c, uid=uid, ukey=ukey)
    dl_headers.pop("Accept-Encoding", None)  # avoid transparent gzip wrapping binary EPUB

    req = urllib.request.Request(download_link, headers=dl_headers, method="GET")
    fd, tmp_path = tempfile.mkstemp(prefix=".zlib_", suffix=".epub.tmp", dir=download_dir)
    total_bytes = 0
    try:
        try:
            with os.fdopen(fd, "wb") as out_f:
                with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_SECONDS) as resp:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        total_bytes += len(chunk)
                        if total_bytes > MAX_EPUB_BYTES:
                            raise ZLibraryError(
                                "El EPUB excede el límite máximo permitido (150 MB).",
                                status_code=413,
                                code="file_too_large",
                            )
                        out_f.write(chunk)
                    out_f.flush()
        except ZLibraryError:
            raise
        except urllib.error.HTTPError as exc:
            raise ZLibraryError(f"Error al descargar el archivo EPUB (HTTP {exc.code}).", status_code=502, code="download_failed")
        except urllib.error.URLError as exc:
            raise ZLibraryError(f"Error de red al descargar el EPUB ({exc.reason}).", status_code=502, code="network_error")
        except TimeoutError:
            raise ZLibraryError("Tiempo de espera agotado al descargar el EPUB.", status_code=504, code="timeout")

        # 4. Verify downloaded file is a real EPUB
        _validate_epub_file(tmp_path)

        # 5. Move atomically to final filename and record manifest mapping
        title_part = slugify_filename(zl_title or book.get("title") or "libro", max_len=70)
        author_part = slugify_filename(zl_author or book.get("author") or "", max_len=40)
        stem = f"{title_part} - {author_part}" if author_part else title_part
        filename = f"{stem} [zl-{clean_id}].epub"
        final_path = os.path.join(download_dir, filename)
        os.replace(tmp_path, final_path)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    _record_manifest_entry(
        download_dir=download_dir,
        book_id=book.get("id") or "",
        filename=filename,
        zl_id=clean_id,
        zl_hash=clean_hash,
        title=zl_title or book.get("title") or "",
        author=zl_author or book.get("author") or "",
    )

    # Refresh quota best-effort after download
    quota_after = None
    try:
        quota_after = get_quota(cfg=c)
    except Exception:
        if quota_before.get("remaining") is not None:
            quota_after = dict(quota_before)
            quota_after["remaining"] = max(0, quota_before["remaining"] - 1)
            if quota_after.get("used") is not None:
                quota_after["used"] = quota_after["used"] + 1

    return {
        "ok": True,
        "path": final_path,
        "filename": filename,
        "download_dir": download_dir,
        "size_bytes": total_bytes,
        "quota_after": quota_after,
    }
