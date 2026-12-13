import bisect
import html as html_lib
import os
import posixpath
import re
import sqlite3
import threading
import time
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from collections import OrderedDict
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

from utils import (
    CONFIG_DIR,
    LECTURAS_DIR,
    author_last_name,
    load_json,
    norm_text,
    norm_title_core,
    resolve_zlibrary_download_dir,
)

ZLIB_MANIFEST_FILENAME = ".zlibrary_manifest.json"

_CATALOG_LOCK = threading.Lock()
_CATALOG_CACHE: Optional[List[Dict]] = None
_CATALOG_SIGNATURE: Optional[Tuple] = None
_CATALOG_LAST_CHECK: float = 0.0
_BOOK_MATCH_CACHE: Dict[str, Optional[Dict]] = {}
_CATALOG_CHECK_INTERVAL_SECONDS = 5.0

_BOOK_TEXT_LOCK = threading.Lock()
_BOOK_TEXT_CACHE: "OrderedDict[str, Dict]" = OrderedDict()
MAX_CACHED_BOOKS = 8


# ==================== 1. LOCAL EBOOK CATALOG (READ-ONLY) ====================

def _read_epub_opf_metadata(epub_path: str) -> Tuple[str, str]:
    """Read (dc:title, dc:creator) from an EPUB/KEPUB OPF package file, if present."""
    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            names = zf.namelist()
            name_map = {n.lower(): n for n in names}
            opf_path = None
            if "meta-inf/container.xml" in name_map:
                try:
                    croot = ET.fromstring(zf.read(name_map["meta-inf/container.xml"]))
                    for elem in croot.iter():
                        if elem.tag.endswith("rootfile") and elem.attrib.get("full-path"):
                            opf_path = elem.attrib["full-path"]
                            break
                except Exception:
                    opf_path = None
            if not opf_path:
                for n in names:
                    if n.lower().endswith(".opf"):
                        opf_path = n
                        break
            if not opf_path:
                return "", ""
            opf_actual = name_map.get(opf_path.lower()) or opf_path
            if opf_actual not in names:
                return "", ""
            root = ET.fromstring(zf.read(opf_actual))
            titles: List[str] = []
            creators: List[str] = []
            for elem in root.iter():
                tag = elem.tag.split("}", 1)[-1].lower()
                text = (elem.text or "").strip()
                if not text:
                    continue
                if tag == "title" and not titles:
                    titles.append(text)
                elif tag == "creator":
                    creators.append(text)
            return (titles[0] if titles else ""), ", ".join(dict.fromkeys(creators))
    except Exception:
        return "", ""


def _extra_ebook_folders(base_dir: str = LECTURAS_DIR) -> List[Tuple[str, str]]:
    """Return deduplicated list of (folder_path, source_label) to scan for local ebooks."""
    raw_folders = [
        (os.path.join(base_dir, "Libros"), "Libros"),
        (os.path.join(base_dir, "Cambridge elementals books"), "Cambridge elementals books"),
        (resolve_zlibrary_download_dir(), "zlibrary_cache"),
    ]
    out: List[Tuple[str, str]] = []
    seen = set()
    for folder, label in raw_folders:
        if not folder:
            continue
        norm_p = os.path.normcase(os.path.abspath(folder))
        if norm_p in seen:
            continue
        seen.add(norm_p)
        out.append((folder, label))
    return out


def has_ebook_sources(base_dir: str = LECTURAS_DIR) -> bool:
    """Fast capability check for the owner, without indexing books at login."""
    return os.path.isfile(os.path.join(base_dir, "Libros_calibre", "metadata.db")) or any(
        os.path.isdir(folder) for folder, _ in _extra_ebook_folders(base_dir)
    )


def _catalog_signature(base_dir: str = LECTURAS_DIR) -> Tuple:
    """Lightweight fingerprint of local ebook folders, Calibre DB, manual_matches.json, and Z-Library manifest."""
    sig: List[Tuple] = []
    zlib_dir = resolve_zlibrary_download_dir()
    for label, path in (
        ("cal_db", os.path.join(base_dir, "Libros_calibre", "metadata.db")),
        ("manual_matches", os.path.join(CONFIG_DIR, "manual_matches.json")),
        ("zlib_manifest", os.path.join(zlib_dir, ZLIB_MANIFEST_FILENAME)),
    ):
        try:
            st = os.stat(path)
            sig.append((label, st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((label, 0, 0))

    for folder, _ in _extra_ebook_folders(base_dir):
        if not os.path.isdir(folder):
            continue
        for root, _, files in os.walk(folder):
            ebooks = tuple(
                sorted(
                    f for f in files
                    if os.path.splitext(f)[1].lower() in (".epub", ".kepub", ".pdf")
                )
            )
            sig.append((root, ebooks))
    return tuple(sig)


def _scan_local_ebooks(base_dir: str = LECTURAS_DIR) -> List[Dict]:
    entries: List[Dict] = []
    seen_paths = set()

    # 1. Calibre library metadata.db (best metadata: exact title + author + format)
    cal_dir = os.path.join(base_dir, "Libros_calibre")
    cal_db = os.path.join(cal_dir, "metadata.db")
    if os.path.isfile(cal_db):
        conn = None
        try:
            conn = sqlite3.connect(f"file:{cal_db}?mode=ro", uri=True)
            rows = conn.execute("""
                SELECT b.id, b.title, b.author_sort, b.path, d.format, d.name,
                       (SELECT group_concat(a.name, ', ')
                        FROM books_authors_link l
                        JOIN authors a ON a.id = l.author
                        WHERE l.book = b.id) AS authors
                FROM books b
                JOIN data d ON d.book = b.id
                WHERE UPPER(d.format) IN ('EPUB', 'KEPUB', 'PDF')
            """).fetchall()
            for bid, title, author_sort, rel_dir, fmt, fname, authors in rows:
                fmt_l = (fmt or "").lower()
                rel_dir_clean = (rel_dir or "").replace("\\", "/")
                full = os.path.join(cal_dir, rel_dir_clean, f"{fname}.{fmt_l}")
                if not os.path.isfile(full):
                    # Try case-insensitive match inside book folder
                    folder = os.path.join(cal_dir, rel_dir_clean)
                    if os.path.isdir(folder):
                        for cand in os.listdir(folder):
                            if cand.lower().endswith(f".{fmt_l}"):
                                full = os.path.join(folder, cand)
                                break
                if os.path.isfile(full) and full not in seen_paths:
                    seen_paths.add(full)
                    auth_str = authors or author_sort or ""
                    nt = norm_text(title or "")
                    ct = norm_title_core(title or "")
                    entries.append({
                        "path": full,
                        "filename": os.path.basename(full),
                        "format": fmt_l,
                        "title": title or fname or "",
                        "author": auth_str,
                        "norm_title": nt,
                        "core_title": ct,
                        "norm_titles": [nt] if nt else [],
                        "core_titles": [ct] if ct else [],
                        "norm_author": norm_text(auth_str),
                        "source": "calibre",
                    })
        except Exception:
            pass
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    # 2. Direct folders: Libros/, Cambridge elementals books/, and Z-Library cache dir
    for folder, sub in _extra_ebook_folders(base_dir):
        if not os.path.isdir(folder):
            continue
        for root, _, files in os.walk(folder):
            for f in files:
                ext = os.path.splitext(f)[1].lower().lstrip(".")
                if ext not in ("epub", "kepub", "pdf"):
                    continue
                full = os.path.join(root, f)
                if full in seen_paths:
                    continue
                seen_paths.add(full)
                stem = os.path.splitext(f)[0]
                stem_clean = re.sub(
                    r"\(z-lib\.org\)|\(z-library\)|\[[^\]]+\]|(?:_|\s)+(?:z[_-]?library|1lib)[a-z0-9_.,\s-]*$",
                    " ",
                    stem,
                    flags=re.IGNORECASE,
                )
                stem_clean = stem_clean.replace("_", " ").strip(" ,.-")

                opf_title, opf_author = ("", "")
                if ext in ("epub", "kepub"):
                    opf_title, opf_author = _read_epub_opf_metadata(full)

                title_candidates = [t for t in (opf_title, stem_clean) if t]
                norm_titles = list(dict.fromkeys(norm_text(t) for t in title_candidates if norm_text(t)))
                core_titles = list(dict.fromkeys(norm_title_core(t) for t in title_candidates if norm_title_core(t)))
                author_parts = [p for p in (norm_text(opf_author), norm_text(stem_clean)) if p]

                entries.append({
                    "path": full,
                    "filename": f,
                    "format": ext,
                    "title": opf_title or stem_clean,
                    "author": opf_author,
                    "norm_title": norm_titles[0] if norm_titles else "",
                    "core_title": core_titles[0] if core_titles else "",
                    "norm_titles": norm_titles,
                    "core_titles": core_titles,
                    "norm_author": " ".join(author_parts),
                    "source": sub,
                })

    return entries


def invalidate_catalog_cache(clear_text_path: Optional[str] = None) -> None:
    """Force the local ebook catalog and match cache to re-scan immediately."""
    global _CATALOG_CACHE, _CATALOG_SIGNATURE, _CATALOG_LAST_CHECK
    with _CATALOG_LOCK:
        _CATALOG_CACHE = None
        _CATALOG_SIGNATURE = None
        _CATALOG_LAST_CHECK = 0.0
        _BOOK_MATCH_CACHE.clear()
    if clear_text_path:
        with _BOOK_TEXT_LOCK:
            _BOOK_TEXT_CACHE.pop(clear_text_path, None)


def get_ebook_catalog(force_refresh: bool = False, check_changes: bool = False) -> List[Dict]:
    global _CATALOG_CACHE, _CATALOG_SIGNATURE, _CATALOG_LAST_CHECK
    with _CATALOG_LOCK:
        now = time.monotonic()
        if _CATALOG_CACHE is None or force_refresh:
            _CATALOG_SIGNATURE = _catalog_signature(LECTURAS_DIR)
            _CATALOG_CACHE = _scan_local_ebooks(LECTURAS_DIR)
            _CATALOG_LAST_CHECK = now
            _BOOK_MATCH_CACHE.clear()
            return _CATALOG_CACHE

        if check_changes or (now - _CATALOG_LAST_CHECK >= _CATALOG_CHECK_INTERVAL_SECONDS):
            sig = _catalog_signature(LECTURAS_DIR)
            _CATALOG_LAST_CHECK = now
            if sig != _CATALOG_SIGNATURE:
                _CATALOG_SIGNATURE = sig
                _CATALOG_CACHE = _scan_local_ebooks(LECTURAS_DIR)
                _BOOK_MATCH_CACHE.clear()
        return _CATALOG_CACHE


def _format_priority(fmt: str) -> int:
    return {"epub": 3, "kepub": 2, "pdf": 1}.get((fmt or "").lower(), 0)


def _token_overlap(a: str, b: str) -> float:
    ta = {w for w in a.split() if len(w) >= 3}
    tb = {w for w in b.split() if len(w) >= 3}
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    return inter / min(len(ta), len(tb))


def find_local_ebook_for_book(book: Dict) -> Optional[Dict]:
    """Match a library.db book dict to its best local EPUB/KEPUB/PDF entry."""
    bid = book.get("id") or ""
    with _CATALOG_LOCK:
        had_cached = bid in _BOOK_MATCH_CACHE
        cached_val = _BOOK_MATCH_CACHE.get(bid)

    # Refresh immediately if this book is uncached or previously missed (user may have just added the EPUB)
    catalog = get_ebook_catalog(check_changes=(not had_cached or cached_val is None))

    with _CATALOG_LOCK:
        if bid in _BOOK_MATCH_CACHE:
            return _BOOK_MATCH_CACHE[bid]

    if not catalog:
        return None

    # Direct exact match via Z-Library download manifest (handles title/language variants reliably)
    if bid:
        zlib_dir = resolve_zlibrary_download_dir()
        manifest = load_json(os.path.join(zlib_dir, ZLIB_MANIFEST_FILENAME), {})
        m_entry = manifest.get(bid) if isinstance(manifest, dict) else None
        if isinstance(m_entry, dict) and m_entry.get("filename"):
            target_path = os.path.normcase(os.path.abspath(os.path.join(zlib_dir, m_entry["filename"])))
            for entry in catalog:
                if os.path.normcase(os.path.abspath(entry["path"])) == target_path and os.path.isfile(entry["path"]):
                    with _CATALOG_LOCK:
                        _BOOK_MATCH_CACHE[bid] = entry
                    return entry

    # Build candidate title strings (title, original_title, plus any manual alias)
    titles = [book.get("title") or "", book.get("original_title") or ""]
    manual_cfg = load_json(os.path.join(CONFIG_DIR, "manual_matches.json"), {})
    aliases = manual_cfg.get("title_aliases") or {}
    t_norm_main = norm_text(book.get("title") or "")
    for k, v in aliases.items():
        if norm_text(k) == t_norm_main or norm_text(v) == t_norm_main:
            titles.extend([k, v])

    target_norms = [norm_text(t) for t in titles if t]
    target_cores = [norm_title_core(t) for t in titles if t]
    target_norms = [t for t in dict.fromkeys(target_norms) if t]
    target_cores = [t for t in dict.fromkeys(target_cores) if t]

    a_last = author_last_name(book.get("author") or "")
    a_tokens = [w for w in norm_text(book.get("author") or "").split() if len(w) >= 4]

    best_entry = None
    best_score = 0.0

    for entry in catalog:
        entry_norms = entry.get("norm_titles") or ([entry["norm_title"]] if entry.get("norm_title") else [])
        entry_cores = entry.get("core_titles") or ([entry["core_title"]] if entry.get("core_title") else [])
        ea = entry.get("norm_author") or ""
        if not entry_norms:
            continue

        author_ok = False
        if not a_last:
            author_ok = True
        elif a_last in ea or any(tok in ea for tok in a_tokens):
            author_ok = True
        elif any(a_last in et or any(tok in et for tok in a_tokens) for et in entry_norms):
            author_ok = True

        score = 0.0
        for et in entry_norms:
            for tn in target_norms:
                if tn == et:
                    score = max(score, 100.0)
                elif len(tn) >= 6 and (tn in et or et in tn):
                    score = max(score, 85.0)
            for tc in target_cores:
                if len(tc) >= 6:
                    ov = _token_overlap(tc, et)
                    if ov >= 0.72:
                        score = max(score, 60.0 + ov * 25.0)
        for ec in entry_cores:
            for tc in target_cores:
                if tc and tc == ec:
                    score = max(score, 95.0)
                elif len(tc) >= 6 and ec and (tc in ec or ec in tc):
                    score = max(score, 80.0)

        if score <= 0:
            continue
        if author_ok:
            score += 20.0
        elif score < 95.0:
            # Require author signal unless exact title match
            continue

        # Prefer EPUB > KEPUB > PDF
        score += _format_priority(entry["format"]) * 5.0

        if score > best_score:
            best_score = score
            best_entry = entry

    with _CATALOG_LOCK:
        _BOOK_MATCH_CACHE[bid] = best_entry
    return best_entry


# ==================== 2. EPUB / KEPUB PARSER (STDLIB ONLY) ====================

BLOCK_TAGS = {
    "p", "div", "blockquote", "li", "h1", "h2", "h3", "h4", "h5", "h6",
    "tr", "dt", "dd", "figcaption", "section", "article", "header", "footer", "pre",
}
SKIP_TAGS = {"script", "style", "head", "title", "noscript", "svg"}


class _EpubParagraphParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paragraphs: List[str] = []
        self._buf: List[str] = []
        self._skip_depth = 0
        self._br_count = 0

    def _flush(self):
        if not self._buf:
            return
        text = "".join(self._buf)
        text = re.sub(r"[ \t\r\n\f\v]+", " ", text).strip()
        if text:
            self.paragraphs.append(text)
        self._buf = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "br":
            self._br_count += 1
            if self._br_count >= 2:
                self._flush()
            else:
                self._buf.append(" ")
            return
        self._br_count = 0
        if t in BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t in BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._skip_depth > 0:
            return
        if data.strip():
            self._br_count = 0
        self._buf.append(data)

    def finish(self) -> List[str]:
        self._flush()
        return self.paragraphs


def _get_epub_spine_files(zf: zipfile.ZipFile) -> List[str]:
    names = zf.namelist()
    name_map = {n.lower(): n for n in names}

    opf_path = None
    if "meta-inf/container.xml" in name_map:
        try:
            root = ET.fromstring(zf.read(name_map["meta-inf/container.xml"]))
            for elem in root.iter():
                if elem.tag.endswith("rootfile") and elem.attrib.get("full-path"):
                    opf_path = elem.attrib["full-path"]
                    break
        except Exception:
            opf_path = None

    if not opf_path:
        for n in names:
            if n.lower().endswith(".opf"):
                opf_path = n
                break

    if opf_path:
        opf_actual = name_map.get(opf_path.lower()) or opf_path
        if opf_actual in names:
            try:
                root = ET.fromstring(zf.read(opf_actual))
                opf_dir = posixpath.dirname(opf_actual)
                manifest = {}
                for elem in root.iter():
                    if elem.tag.endswith("item") and elem.attrib.get("id") and elem.attrib.get("href"):
                        href = urllib.parse.unquote(elem.attrib["href"]).split("#", 1)[0]
                        full = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
                        manifest[elem.attrib["id"]] = full
                spine_files = []
                for elem in root.iter():
                    if elem.tag.endswith("itemref") and elem.attrib.get("idref"):
                        target = manifest.get(elem.attrib["idref"])
                        if target:
                            actual = name_map.get(target.lower())
                            if actual and actual not in spine_files:
                                spine_files.append(actual)
                if spine_files:
                    return spine_files
            except Exception:
                pass

    # Fallback: all HTML/XHTML files sorted
    return sorted(
        n for n in names
        if n.lower().endswith((".xhtml", ".html", ".htm")) and not os.path.basename(n).startswith(".")
    )


def _get_epub_toc_spine_ranges(
    zf: zipfile.ZipFile,
    spine_files: List[str],
) -> List[Tuple[int, int, str]]:
    """
    Extract TOC entries mapped to spine index ranges: (start_spine_idx, end_spine_idx_excl, norm_label).
    Supports EPUB 2 NCX (preserving parent/child hierarchy) and EPUB 3 nav documents.
    """
    if not spine_files:
        return []

    names = zf.namelist()
    name_map = {n.lower(): n for n in names}
    spine_idx_map = {member: idx for idx, member in enumerate(spine_files)}
    num_spine = len(spine_files)
    entries: List[Tuple[int, int, str]] = []

    def _resolve_href(base_dir: str, href: str) -> Optional[int]:
        clean = urllib.parse.unquote(href or "").split("#", 1)[0].strip()
        if not clean:
            return None
        full = posixpath.normpath(posixpath.join(base_dir, clean)) if base_dir else posixpath.normpath(clean)
        actual = name_map.get(full.lower())
        if actual and actual in spine_idx_map:
            return spine_idx_map[actual]
        return None

    # 1. Try EPUB 2 NCX
    ncx_files = [n for n in names if n.lower().endswith(".ncx")]
    for ncx in ncx_files:
        try:
            root = ET.fromstring(zf.read(ncx))
            ncx_dir = posixpath.dirname(ncx)

            nav_map = None
            for elem in root.iter():
                if elem.tag.endswith("navMap"):
                    nav_map = elem
                    break
            if nav_map is None:
                continue

            def _walk_navpoints(parent_elem, parent_end: int):
                pts = [ch for ch in parent_elem if ch.tag.endswith("navPoint")]
                resolved: List[Tuple[Optional[int], str, ET.Element]] = []
                for pt in pts:
                    lbl = ""
                    src = ""
                    for ch in pt:
                        if ch.tag.endswith("navLabel"):
                            for t in ch.iter():
                                if t.tag.endswith("text") and t.text:
                                    lbl = t.text.strip()
                                    break
                        elif ch.tag.endswith("content") and ch.attrib.get("src"):
                            src = ch.attrib["src"]
                    s_idx = _resolve_href(ncx_dir, src)
                    resolved.append((s_idx, lbl, pt))

                for i, (s_idx, lbl, pt) in enumerate(resolved):
                    # Next sibling with a valid spine index > s_idx bounds this section
                    next_end = parent_end
                    if s_idx is not None:
                        for j in range(i + 1, len(resolved)):
                            nxt = resolved[j][0]
                            if nxt is not None and nxt > s_idx:
                                next_end = min(parent_end, nxt)
                                break
                        eff_end = max(s_idx + 1, next_end)
                        nl = norm_text(lbl)
                        if nl:
                            entries.append((s_idx, min(num_spine, eff_end), nl))
                        _walk_navpoints(pt, min(num_spine, eff_end))
                    else:
                        _walk_navpoints(pt, parent_end)

            _walk_navpoints(nav_map, num_spine)
            if entries:
                return entries
        except Exception:
            pass

    # 2. Fallback: EPUB 3 nav document (manifest item with properties="nav" or nav/toc xhtml)
    nav_candidates: List[str] = []
    opf_files = [n for n in names if n.lower().endswith(".opf")]
    for opf in opf_files:
        try:
            root = ET.fromstring(zf.read(opf))
            opf_dir = posixpath.dirname(opf)
            for elem in root.iter():
                if elem.tag.endswith("item") and "nav" in (elem.attrib.get("properties") or "").split():
                    href = urllib.parse.unquote(elem.attrib.get("href") or "").split("#", 1)[0]
                    full = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
                    actual = name_map.get(full.lower())
                    if actual and actual not in nav_candidates:
                        nav_candidates.append(actual)
        except Exception:
            pass

    for nav_file in nav_candidates:
        try:
            nav_dir = posixpath.dirname(nav_file)
            root = ET.fromstring(zf.read(nav_file))
            toc_nav = None
            for elem in root.iter():
                if elem.tag.endswith("nav"):
                    ep_type = ""
                    for k, v in elem.attrib.items():
                        if k.endswith("type"):
                            ep_type = v.lower()
                    if "toc" in ep_type or toc_nav is None:
                        toc_nav = elem
                        if "toc" in ep_type:
                            break
            if toc_nav is None:
                continue

            raw_items: List[Tuple[int, str]] = []
            for a in toc_nav.iter():
                if a.tag.endswith("a") and a.attrib.get("href"):
                    s_idx = _resolve_href(nav_dir, a.attrib["href"])
                    lbl = "".join(a.itertext()).strip()
                    nl = norm_text(lbl)
                    if s_idx is not None and nl:
                        raw_items.append((s_idx, nl))

            for i, (s_idx, nl) in enumerate(raw_items):
                next_end = num_spine
                for j in range(i + 1, len(raw_items)):
                    if raw_items[j][0] > s_idx:
                        next_end = raw_items[j][0]
                        break
                entries.append((s_idx, min(num_spine, max(s_idx + 1, next_end)), nl))
            if entries:
                return entries
        except Exception:
            pass

    return entries


def _norm_with_map(raw: str) -> Tuple[str, List[int]]:
    """
    Normalize text to lowercase ASCII alphanumerics + single spaces,
    returning (norm_str, index_map) where index_map[i] is the char index in `raw`.
    """
    out_chars: List[str] = []
    idx_map: List[int] = []
    last_space = True

    for raw_i, ch in enumerate(raw):
        decomp = unicodedata.normalize("NFKD", ch.lower())
        emitted = False
        for dch in decomp:
            if unicodedata.combining(dch):
                continue
            if ("a" <= dch <= "z") or ("0" <= dch <= "9"):
                out_chars.append(dch)
                idx_map.append(raw_i)
                last_space = False
                emitted = True
        if not emitted and not last_space:
            out_chars.append(" ")
            idx_map.append(raw_i)
            last_space = True

    if out_chars and out_chars[-1] == " ":
        out_chars.pop()
        idx_map.pop()

    return "".join(out_chars), idx_map


def _load_epub_index(epub_path: str) -> Dict:
    """Parse an EPUB/KEPUB into paragraphs + flat normalized search text + spine/TOC spans, with LRU caching."""
    with _BOOK_TEXT_LOCK:
        cached = _BOOK_TEXT_CACHE.get(epub_path)
        if cached is not None:
            _BOOK_TEXT_CACHE.move_to_end(epub_path)
            return cached

    paragraphs: List[str] = []
    norm_parts: List[str] = []
    para_spans: List[Tuple[int, int, int]] = []  # (norm_start, norm_end, para_idx)
    spine_spans: List[Tuple[int, int, int]] = []  # (norm_start, norm_end, spine_idx)
    cursor = 0

    with zipfile.ZipFile(epub_path, "r") as zf:
        spine_files = _get_epub_spine_files(zf)
        toc_spine_ranges = _get_epub_toc_spine_ranges(zf, spine_files)

        for spine_idx, member in enumerate(spine_files):
            s_start = cursor
            try:
                raw_bytes = zf.read(member)
                text = raw_bytes.decode("utf-8", errors="replace")
            except Exception:
                spine_spans.append((s_start, cursor, spine_idx))
                continue
            parser = _EpubParagraphParser()
            try:
                parser.feed(text)
                parser.close()
            except Exception:
                pass
            for p in parser.finish():
                p_clean = html_lib.unescape(p).strip()
                if not p_clean:
                    continue
                pidx = len(paragraphs)
                paragraphs.append(p_clean)
                np_str, _ = _norm_with_map(p_clean)
                if not np_str:
                    continue
                if cursor > 0:
                    norm_parts.append(" ")
                    cursor += 1
                start = cursor
                norm_parts.append(np_str)
                cursor += len(np_str)
                para_spans.append((start, cursor, pidx))
            spine_spans.append((s_start, cursor, spine_idx))

    chapter_spans: List[Tuple[int, int, str]] = []
    for s_lo, s_hi, nl in toc_spine_ranges:
        if 0 <= s_lo < len(spine_spans) and s_lo < s_hi <= len(spine_spans):
            c_ns = spine_spans[s_lo][0]
            c_ne = spine_spans[s_hi - 1][1]
            if c_ne > c_ns:
                chapter_spans.append((c_ns, c_ne, nl))

    spine_nonempty = [(s0, s1, sidx) for s0, s1, sidx in spine_spans if s1 > s0]
    indexed = {
        "paragraphs": paragraphs,
        "full_norm": "".join(norm_parts),
        "para_spans": para_spans,
        "para_starts": [sp[0] for sp in para_spans],
        "spine_spans": spine_spans,
        "spine_nonempty": spine_nonempty,
        "spine_nonempty_starts": [sp[0] for sp in spine_nonempty],
        "num_spine": len(spine_spans),
        "chapter_spans": chapter_spans,
    }

    with _BOOK_TEXT_LOCK:
        _BOOK_TEXT_CACHE[epub_path] = indexed
        _BOOK_TEXT_CACHE.move_to_end(epub_path)
        while len(_BOOK_TEXT_CACHE) > MAX_CACHED_BOOKS:
            _BOOK_TEXT_CACHE.popitem(last=False)

    return indexed


# ==================== 3. QUOTE MATCHING & CONTEXT EXTRACTION ====================

def _find_all_occurrences(
    haystack: str,
    needle: str,
    whole_word: bool = False,
    max_hits: Optional[int] = None,
) -> List[int]:
    hits: List[int] = []
    if not needle:
        return hits
    hlen = len(haystack)
    nlen = len(needle)
    start = 0
    while max_hits is None or len(hits) < max_hits:
        pos = haystack.find(needle, start)
        if pos == -1:
            break
        if not whole_word:
            hits.append(pos)
        else:
            end = pos + nlen
            if (pos == 0 or haystack[pos - 1] == " ") and (end == hlen or haystack[end] == " "):
                hits.append(pos)
        start = pos + 1
    return hits


def _pos_to_spine_pct(indexed: Dict, pos: int) -> float:
    """Map a character position in full_norm to Kobo-equivalent spine progress (0..1)."""
    num_spine = indexed.get("num_spine") or 0
    spine_ne = indexed.get("spine_nonempty") or []
    starts = indexed.get("spine_nonempty_starts") or []
    total_len = max(1, len(indexed["full_norm"]))
    if num_spine <= 1 or not spine_ne:
        return max(0.0, min(1.0, pos / total_len))

    i = bisect.bisect_right(starts, pos) - 1
    if i < 0:
        i = 0
    s0, s1, sidx = spine_ne[i]
    frac = max(0.0, min(1.0, (pos - s0) / max(1, s1 - s0)))
    return max(0.0, min(1.0, (sidx + frac) / num_spine))


def _spine_pct_to_char(indexed: Dict, prog: float) -> int:
    """Inverse of _pos_to_spine_pct: map a spine progress (0..1) to an approximate char offset."""
    prog = max(0.0, min(1.0, float(prog)))
    total_len = len(indexed["full_norm"])
    num_spine = indexed.get("num_spine") or 0
    spine_spans = indexed.get("spine_spans") or []
    if num_spine <= 1 or not spine_spans or total_len <= 0:
        return int(prog * total_len)

    f_idx = prog * num_spine
    sidx = min(num_spine - 1, max(0, int(f_idx)))
    frac = max(0.0, min(1.0, f_idx - sidx))
    s0, s1, _ = spine_spans[sidx]
    if s1 > s0:
        return int(s0 + frac * (s1 - s0))
    # Empty spine file (e.g. cover/image): return nearest boundary
    return min(total_len - 1, s0)


def _match_chapter_spans(indexed: Dict, chapter_hint: Optional[str]) -> List[Tuple[int, int]]:
    """Return (norm_start, norm_end) spans in the EPUB matching `chapter_hint`."""
    ch_norm = norm_text(chapter_hint or "")
    if not ch_norm:
        return []
    chapter_spans = indexed.get("chapter_spans") or []
    if not chapter_spans:
        return []
    total_len = max(1, len(indexed["full_norm"]))

    exact: List[Tuple[int, int]] = []
    partial: List[Tuple[int, int]] = []
    for c_ns, c_ne, nl in chapter_spans:
        # Ignore book-wide wrapper TOC entries (>85% of book)
        if (c_ne - c_ns) / total_len > 0.85:
            continue
        if nl == ch_norm:
            exact.append((c_ns, c_ne))
        elif len(nl) >= 4 and len(ch_norm) >= 4:
            shorter, longer = (nl, ch_norm) if len(nl) <= len(ch_norm) else (ch_norm, nl)
            if re.search(r"(?<!\w)" + re.escape(shorter) + r"(?!\w)", longer):
                partial.append((c_ns, c_ne))

    return exact or partial


def _calibrate_from_neighbors(
    indexed: Dict,
    book_progress: Optional[float],
    book_highlights: Optional[List[Dict]],
    highlight_id: Optional[str],
) -> Optional[Tuple[int, Optional[int], Optional[int]]]:
    """
    Use unambiguous neighboring highlights in the same book to calibrate the expected char offset
    and valid [lo, hi] bracket in `full_norm`.
    Returns (target_pos, bracket_lo, bracket_hi) or None.
    """
    if not book_highlights or not highlight_id:
        return None
    full_norm = indexed["full_norm"]
    total_len = len(full_norm)
    if total_len <= 0:
        return None

    cur_idx = -1
    for i, item in enumerate(book_highlights):
        if item.get("id") == highlight_id:
            cur_idx = i
            break
    if cur_idx == -1:
        return None

    def _unique_pos(hl_item: Dict) -> Optional[Tuple[Optional[float], int]]:
        qn, _ = _norm_with_map(hl_item.get("quote") or "")
        if len(qn) < 16:
            return None
        p = full_norm.find(qn)
        if p == -1 or full_norm.find(qn, p + 1) != -1:
            return None
        bp = hl_item.get("book_progress")
        return (float(bp) if bp is not None else None, p)

    prev_anchor = None
    for j in range(cur_idx - 1, max(-1, cur_idx - 12), -1):
        res = _unique_pos(book_highlights[j])
        if res is not None:
            prev_anchor = res
            break

    next_anchor = None
    for j in range(cur_idx + 1, min(len(book_highlights), cur_idx + 12)):
        res = _unique_pos(book_highlights[j])
        if res is not None:
            next_anchor = res
            break

    cur_bp = float(book_progress) if book_progress is not None else None

    if prev_anchor and next_anchor:
        p_bp, p_pos = prev_anchor
        n_bp, n_pos = next_anchor
        if p_pos <= n_pos:
            if cur_bp is not None and p_bp is not None and n_bp is not None and p_bp <= cur_bp <= n_bp:
                if n_bp > p_bp:
                    frac = (cur_bp - p_bp) / (n_bp - p_bp)
                    target = int(p_pos + frac * (n_pos - p_pos))
                else:
                    target = (p_pos + n_pos) // 2
                # Only enforce a hard bracket boundary when progress strictly differs
                b_lo = p_pos if p_bp < cur_bp else None
                b_hi = n_pos if cur_bp < n_bp else None
                return (target, b_lo, b_hi)
            # Even without progress values, monotonic neighbors still bracket the quote
            if cur_bp is None:
                return ((p_pos + n_pos) // 2, p_pos, n_pos)

    if prev_anchor and cur_bp is not None:
        p_bp, p_pos = prev_anchor
        if p_bp is not None and p_bp <= cur_bp and p_bp < 0.999:
            frac = min(1.0, (cur_bp - p_bp) / max(1e-6, 1.0 - p_bp))
            target = int(p_pos + frac * (total_len - p_pos))
            b_lo = p_pos if p_bp < cur_bp else None
            return (target, b_lo, None)

    if next_anchor and cur_bp is not None:
        n_bp, n_pos = next_anchor
        if n_bp is not None and cur_bp <= n_bp and n_bp > 0.001:
            frac = max(0.0, cur_bp / max(1e-6, n_bp))
            target = int(frac * n_pos)
            b_hi = n_pos if cur_bp < n_bp else None
            return (target, None, b_hi)

    return None


def _raw_case_matches(indexed: Dict, pos: int, end_pos: int, quote_core: str) -> bool:
    """Check if the raw EPUB slice at [pos, end_pos) matches `quote_core` case-sensitively."""
    if not quote_core:
        return False
    para_spans = indexed["para_spans"]
    para_starts = indexed["para_starts"]
    if not para_spans:
        return False
    i = bisect.bisect_right(para_starts, pos) - 1
    if i < 0 or i >= len(para_spans):
        return False
    p_ns, p_ne, pidx = para_spans[i]
    if pos < p_ns or end_pos > p_ne:
        return False
    para_text = indexed["paragraphs"][pidx]
    np_str, idx_map = _norm_with_map(para_text)
    if not np_str or not idx_map:
        return False
    rel_s = pos - p_ns
    rel_e = end_pos - p_ns
    if rel_s < 0 or rel_e <= rel_s or rel_e - 1 >= len(idx_map):
        return False
    raw_s = idx_map[rel_s]
    raw_e = idx_map[rel_e - 1] + 1
    while raw_e < len(para_text) and unicodedata.combining(para_text[raw_e]):
        raw_e += 1
    raw_slice = para_text[raw_s:raw_e].strip("«»“”\"'()[].,;:!?—–- \t\n")
    return raw_slice == quote_core


def _progress_distance(
    indexed: Dict,
    pos: int,
    progress_hint: Optional[float],
    source: Optional[str],
    calibration: Optional[Tuple[int, Optional[int], Optional[int]]],
) -> float:
    """Compute normalized distance (0..1+) of `pos` from the expected book location."""
    total_len = max(1, len(indexed["full_norm"]))

    if calibration is not None:
        cal_pos, b_lo, b_hi = calibration
        margin = int(total_len * 0.005)
        d = abs(pos - cal_pos) / total_len
        if b_lo is not None and pos < (b_lo - margin):
            d += 0.15 + (b_lo - pos) / total_len
        elif b_hi is not None and pos > (b_hi + margin):
            d += 0.15 + (pos - b_hi) / total_len
        return d

    if progress_hint is None:
        return 0.0

    prog = max(0.0, min(1.0, float(progress_hint)))
    if source == "kobo" and (indexed.get("num_spine") or 0) > 1:
        return abs(_pos_to_spine_pct(indexed, pos) - prog)
    return abs((pos / total_len) - prog)


def _pick_best_pos(
    indexed: Dict,
    positions: List[int],
    q_len: int,
    quote_raw: str,
    progress_hint: Optional[float],
    source: Optional[str] = None,
    matched_chapters: Optional[List[Tuple[int, int]]] = None,
    calibration: Optional[Tuple[int, Optional[int], Optional[int]]] = None,
) -> int:
    if len(positions) == 1:
        return positions[0]

    has_ch = bool(matched_chapters)
    if progress_hint is None and calibration is None:
        if has_ch:
            in_ch = [p for p in positions if any(c0 <= p < c1 for c0, c1 in matched_chapters)]
            if in_ch:
                return in_ch[0]
        return positions[0]

    # Pre-score by progress distance minus a soft chapter bonus so valid TOC
    # chapters break ties without allowing broken TOCs to override calibration/progress.
    ch_bonus_val = 0.02 if calibration is not None else 0.06
    scored = []
    for p in positions:
        d = _progress_distance(indexed, p, progress_hint, source, calibration)
        if has_ch and any(c0 <= p < c1 for c0, c1 in matched_chapters):
            d -= ch_bonus_val
        scored.append((d, p))
    scored.sort(key=lambda x: (x[0], x[1]))

    # Tie-break close candidates with exact case/diacritics match (e.g. "Amor" vs "amor")
    quote_core = (quote_raw or "").strip("«»“”\"'()[].,;:!?—–- \t\n")
    has_upper = any(ch.isupper() for ch in quote_core)
    best_dist = scored[0][0]
    if quote_core and (has_upper or len(positions) <= 30):
        case_bonus = 0.015 if has_upper else 0.005
        best_cost = float("inf")
        best_pos = scored[0][1]
        for dist, p in scored[:40]:
            if dist - best_dist > case_bonus + 0.005:
                break
            bonus = case_bonus if _raw_case_matches(indexed, p, p + q_len, quote_core) else 0.0
            cost = dist - bonus
            if cost < best_cost:
                best_cost = cost
                best_pos = p
        return best_pos

    return scored[0][1]


def _locate_quote_span(
    indexed: Dict,
    quote: str,
    progress_hint: Optional[float] = None,
    chapter_hint: Optional[str] = None,
    source: Optional[str] = None,
    calibration: Optional[Tuple[int, Optional[int], Optional[int]]] = None,
) -> Optional[Tuple[int, int, str]]:
    """
    Locate (norm_start, norm_end, match_mode) of `quote` inside `indexed["full_norm"]`.
    """
    full_norm = indexed["full_norm"]
    total_len = len(full_norm)
    if not full_norm:
        return None

    q_norm, _ = _norm_with_map(quote or "")
    if len(q_norm) < 2:
        return None

    matched_chapters = _match_chapter_spans(indexed, chapter_hint)

    # Level 1: Exact normalized match (unbounded, preferring whole-word boundaries)
    wb_hits = _find_all_occurrences(full_norm, q_norm, whole_word=True, max_hits=None)
    if wb_hits:
        # For very short 2-3 char quotes, require a positional hint unless unique
        if len(q_norm) < 4 and len(wb_hits) > 1 and progress_hint is None and not matched_chapters and calibration is None:
            return None
        pos = _pick_best_pos(
            indexed, wb_hits, len(q_norm), quote, progress_hint,
            source=source, matched_chapters=matched_chapters, calibration=calibration,
        )
        return pos, pos + len(q_norm), "exact"

    if len(q_norm) < 4:
        return None

    sub_hits = _find_all_occurrences(full_norm, q_norm, whole_word=False, max_hits=None)
    if sub_hits:
        pos = _pick_best_pos(
            indexed, sub_hits, len(q_norm), quote, progress_hint,
            source=source, matched_chapters=matched_chapters, calibration=calibration,
        )
        return pos, pos + len(q_norm), "exact"

    # Level 2: Anchor chunks (prefix, suffix, middle) to survive footnotes/OCR/minor differences
    q_words = q_norm.split()
    if len(q_words) >= 5:
        anchor_sizes = [min(8, max(4, len(q_words) // 3)), 5, 4]
        candidates: List[Tuple[int, int, float]] = []
        q_word_set = set(q_words)

        for sz in anchor_sizes:
            if len(q_words) < sz:
                continue
            anchors = [
                ("prefix", " ".join(q_words[:sz]), 0),
                ("suffix", " ".join(q_words[-sz:]), max(0, len(q_norm) - len(" ".join(q_words[-sz:])))),
            ]
            if len(q_words) >= sz * 2:
                mid_i = (len(q_words) - sz) // 2
                mid_s = " ".join(q_words[mid_i:mid_i + sz])
                anchors.append(("mid", mid_s, max(0, (len(q_norm) - len(mid_s)) // 2)))

            for _, anchor_str, rel_offset in anchors:
                if len(anchor_str) < 12:
                    continue
                for pos in _find_all_occurrences(full_norm, anchor_str, whole_word=False, max_hits=None):
                    est_start = max(0, pos - rel_offset)
                    est_end = min(total_len, est_start + len(q_norm) + 40)
                    window_words = set(full_norm[max(0, est_start - 20):est_end].split())
                    overlap = len(q_word_set & window_words) / max(1, len(q_word_set))
                    if overlap >= 0.55:
                        # Refine exact start/end using prefix and suffix anchors inside window
                        win_slice = full_norm[max(0, est_start - 30):min(total_len, est_end + 40)]
                        win_base = max(0, est_start - 30)
                        pref = " ".join(q_words[:min(4, len(q_words))])
                        suff = " ".join(q_words[-min(4, len(q_words)):])
                        p_idx = win_slice.find(pref)
                        s_idx = win_slice.rfind(suff)
                        real_s = win_base + p_idx if p_idx != -1 else est_start
                        real_e = win_base + s_idx + len(suff) if (s_idx != -1 and (win_base + s_idx + len(suff)) > real_s) else min(total_len, real_s + len(q_norm))
                        dist = _progress_distance(indexed, real_s, progress_hint, source, calibration)
                        ch_bonus = 0.08 if (matched_chapters and any(c0 <= real_s < c1 for c0, c1 in matched_chapters)) else 0.0
                        candidates.append((real_s, real_e, overlap + ch_bonus - dist * 0.25))
            if candidates:
                break

        if candidates:
            candidates.sort(key=lambda x: -x[2])
            s, e, _ = candidates[0]
            return s, e, "anchor"

    # Level 3: Token overlap over paragraphs (preferring window near progress_hint/chapter)
    if len(q_words) >= 4:
        q_set = {w for w in q_words if len(w) >= 3}
        if q_set:
            best_span = None
            best_sc = 0.0
            for ns, ne, _ in indexed["para_spans"]:
                seg = full_norm[ns:ne]
                if len(seg) < 12:
                    continue
                seg_words = set(seg.split())
                ov = len(q_set & seg_words) / len(q_set)
                if ov < 0.62:
                    continue
                dist = _progress_distance(indexed, ns, progress_hint, source, calibration)
                ch_bonus = 0.08 if (matched_chapters and any(c0 <= ns < c1 for c0, c1 in matched_chapters)) else 0.0
                sc = ov + ch_bonus - dist * 0.20
                if sc > best_sc:
                    best_sc = sc
                    best_span = (ns, ne)
            if best_span:
                return best_span[0], best_span[1], "fuzzy"

    # Level 4: Content-word stem overlap (tolerates alternate translations/editions of the same passage)
    q_stems = _content_stems(q_words)
    if len(q_stems) >= 5:
        best_span = None
        best_sc = 0.0
        for ns, ne, _ in indexed["para_spans"]:
            seg = full_norm[ns:ne]
            if len(seg) < 20:
                continue
            seg_words = seg.split()
            if len(seg_words) > max(260, len(q_words) * 8):
                # Avoid matching giant multi-page commentary paragraphs by sheer vocabulary size
                continue
            seg_stems = _content_stems(seg_words)
            if not seg_stems:
                continue
            hits = len(q_stems & seg_stems)
            if hits < 4:
                continue
            recall = hits / len(q_stems)
            if recall < 0.45 and not (hits >= 6 and recall >= 0.38):
                continue
            precision = hits / max(1, len(seg_stems))
            dist = _progress_distance(indexed, ns, progress_hint, source, calibration)
            ch_bonus = 0.06 if (matched_chapters and any(c0 <= ns < c1 for c0, c1 in matched_chapters)) else 0.0
            sc = recall * 0.72 + precision * 0.28 + ch_bonus - dist * 0.12
            if sc > best_sc:
                best_sc = sc
                best_span = (ns, ne)
        if best_span:
            return best_span[0], best_span[1], "fuzzy_translation"

    return None


_FUZZY_STOPWORDS = {
    # Spanish common function words (>=4 chars)
    "para", "como", "pero", "este", "esta", "estos", "estas", "esto", "esos", "esas",
    "aquel", "aquella", "donde", "cuando", "quien", "quienes", "cual", "cuales",
    "todo", "toda", "todos", "todas", "algo", "nada", "muy", "solo", "sobre",
    "entre", "hasta", "desde", "hacia", "contra", "segun", "porque", "aunque",
    "sino", "tambien", "tampoco", "siempre", "nunca", "entonces", "luego", "ahora",
    "antes", "despues", "aqui", "alli", "alla", "mismo", "misma", "otro", "otra",
    "otros", "otras", "alguno", "alguna", "algunos", "algunas", "ninguno", "ninguna",
    "puede", "pueden", "podemos", "podia", "haber", "habia", "sido", "siendo",
    "estan", "estaba", "estaban", "fueron", "fuera", "tener", "tiene", "tienen",
    "tenia", "hacer", "hace", "hacen", "hacia", "decir", "dice", "dicho", "eres",
    "somos", "seria", "sera", "sean", "haya", "hayan", "hemos", "hubo",
    # English common function words (>=4 chars)
    "that", "this", "with", "from", "they", "them", "their", "there", "these", "those",
    "have", "been", "were", "will", "would", "could", "should", "about", "which", "what",
    "when", "where", "while", "after", "before", "into", "onto", "over", "under", "through",
    "just", "only", "also", "very", "more", "most", "some", "such", "than", "then", "each",
    "other", "does", "done", "being", "having", "your", "ours", "himself", "herself", "itself",
}


def _content_stems(words: List[str]) -> set:
    """Extract distinctive content-word stems (len>=4, stopwords removed) to tolerate alternate translations."""
    stems = set()
    for w in words:
        if len(w) < 4 or w in _FUZZY_STOPWORDS:
            continue
        # Light prefix stem (first 6 chars for longer words) to bridge inflection/translation variants
        stems.add(w[:6] if len(w) >= 7 else w)
    return stems


def _split_paragraph_highlight(para_text: str, rel_norm_start: int, rel_norm_end: int) -> Dict:
    """Split raw paragraph into (before, highlight, after) using normalized char offsets."""
    np_str, idx_map = _norm_with_map(para_text)
    if not np_str or not idx_map:
        return {"before": "", "highlight": para_text, "after": ""}

    ns = max(0, min(len(idx_map) - 1, rel_norm_start))
    ne = max(ns, min(len(idx_map) - 1, rel_norm_end - 1))
    raw_s = idx_map[ns]
    raw_e = idx_map[ne] + 1

    # Extend raw_e over trailing combining marks or closing punctuation immediately attached
    while raw_e < len(para_text) and unicodedata.combining(para_text[raw_e]):
        raw_e += 1
    if raw_e < len(para_text) and para_text[raw_e] in '.,;:!?»”"\')':
        raw_e += 1
    if raw_s > 0 and para_text[raw_s - 1] in '«“"\'(¿¡':
        raw_s -= 1

    return {
        "before": para_text[:raw_s],
        "highlight": para_text[raw_s:raw_e],
        "after": para_text[raw_e:],
    }


def get_quote_context(
    book: Dict,
    quote: str,
    book_progress: Optional[float] = None,
    radius: int = 2,
    chapter: Optional[str] = None,
    source: Optional[str] = None,
    book_highlights: Optional[List[Dict]] = None,
    highlight_id: Optional[str] = None,
) -> Dict:
    """
    Find surrounding paragraphs for `quote` inside the book's local EPUB/KEPUB.
    Returns structured dict with `found`, `before`, `matched`, `after`, `position_pct`, `source_file`, etc.
    """
    radius = max(1, min(12, int(radius or 2)))
    ebook = find_local_ebook_for_book(book)
    if not ebook:
        return {
            "found": False,
            "reason": "no_local_ebook",
            "message": "No se encontró un archivo EPUB/KEPUB local para este libro en Lecturas/.",
        }

    if ebook["format"] not in ("epub", "kepub"):
        return {
            "found": False,
            "reason": "unsupported_format",
            "source_file": ebook["filename"],
            "format": ebook["format"],
            "message": f"Solo se encontró copia local en formato {ebook['format'].upper()} ({ebook['filename']}).",
        }

    try:
        indexed = _load_epub_index(ebook["path"])
    except Exception as exc:
        return {
            "found": False,
            "reason": "parse_error",
            "source_file": ebook["filename"],
            "message": f"No se pudo leer el EPUB ({exc}).",
        }

    calibration = _calibrate_from_neighbors(indexed, book_progress, book_highlights, highlight_id)
    loc = _locate_quote_span(
        indexed,
        quote,
        progress_hint=book_progress,
        chapter_hint=chapter,
        source=source,
        calibration=calibration,
    )
    paragraphs = indexed["paragraphs"]
    para_spans = indexed["para_spans"]

    if not loc:
        # Fallback: if we have a book_progress hint (0..1) and paragraphs exist, show approximate position
        if book_progress is not None and para_spans:
            try:
                prog = max(0.0, min(1.0, float(book_progress)))
                total_len = max(1, len(indexed["full_norm"]))
                if calibration is not None:
                    target_char = calibration[0]
                elif source == "kobo" and (indexed.get("num_spine") or 0) > 1:
                    target_char = _spine_pct_to_char(indexed, prog)
                else:
                    target_char = int(prog * total_len)
                # Find paragraph closest to target_char
                closest = min(para_spans, key=lambda sp: abs(((sp[0] + sp[1]) // 2) - target_char))
                c_pidx = closest[2]
                b_start = max(0, c_pidx - radius)
                a_end = min(len(paragraphs), c_pidx + 1 + radius)
                return {
                    "found": True,
                    "approximate": True,
                    "source_file": ebook["filename"],
                    "format": ebook["format"],
                    "match_mode": "approx_progress",
                    "position_pct": round((closest[0] / total_len) * 100.0, 1),
                    "radius": radius,
                    "can_expand": b_start > 0 or a_end < len(paragraphs),
                    "before": paragraphs[b_start:c_pidx],
                    "matched": [{"before": "", "highlight": "", "after": paragraphs[c_pidx]}],
                    "after": paragraphs[c_pidx + 1:a_end],
                    "note": "No se halló coincidencia literal exacta (posible edición distinta o nota sin cita); mostrando pasaje aproximado según el porcentaje.",
                }
            except Exception:
                pass
        return {
            "found": False,
            "reason": "quote_not_found",
            "source_file": ebook["filename"],
            "message": f"No se localizó el pasaje exacto dentro de {ebook['filename']}.",
        }

    match_ns, match_ne, match_mode = loc

    # Identify all paragraphs overlapped by [match_ns, match_ne)
    hit_para_indices: List[Tuple[int, int, int]] = []  # (para_idx, p_ns, p_ne)
    for p_ns, p_ne, pidx in para_spans:
        if p_ne <= match_ns:
            continue
        if p_ns >= match_ne:
            break
        hit_para_indices.append((pidx, p_ns, p_ne))

    if not hit_para_indices:
        return {
            "found": False,
            "reason": "quote_not_found",
            "source_file": ebook["filename"],
            "message": f"No se pudo alinear el párrafo dentro de {ebook['filename']}.",
        }

    first_pidx = hit_para_indices[0][0]
    last_pidx = hit_para_indices[-1][0]

    before_start = max(0, first_pidx - radius)
    after_end = min(len(paragraphs), last_pidx + 1 + radius)

    before_paras = paragraphs[before_start:first_pidx]
    after_paras = paragraphs[last_pidx + 1:after_end]

    matched_paras = []
    for pidx, p_ns, p_ne in hit_para_indices:
        ov_s = max(match_ns, p_ns) - p_ns
        ov_e = min(match_ne, p_ne) - p_ns
        matched_paras.append(_split_paragraph_highlight(paragraphs[pidx], ov_s, ov_e))

    total_len = max(1, len(indexed["full_norm"]))
    pos_pct = round((match_ns / total_len) * 100.0, 1)

    res = {
        "found": True,
        "source_file": ebook["filename"],
        "format": ebook["format"],
        "match_mode": match_mode,
        "position_pct": pos_pct,
        "radius": radius,
        "can_expand": before_start > 0 or after_end < len(paragraphs),
        "before": before_paras,
        "matched": matched_paras,
        "after": after_paras,
    }
    if match_mode == "fuzzy_translation":
        res["note"] = "Coincidencia aproximada (posible traducción o edición distinta del mismo pasaje)."
    return res
