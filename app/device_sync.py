import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile

from annotation_import import MAX_UPLOAD, build_book_index, import_annotations, resolve_book
from ingest_kobo import read_kobo_db
from library_import import valid_date
from utils import load_json, stable_id, update_json

KOBO_SQLITE = "KoboReader.sqlite"
KINDLE_CLIPPINGS = {"my clippings.txt", "mis recortes.txt"}
MAX_KOBO_DB_BYTES = 128 * 1024 * 1024
MAX_KOBO_WAL_BYTES = 64 * 1024 * 1024
MAX_SCAN_DEPTH = 4
DEFAULT_GR_CUTOFF = "2026-01-05"


def _regular_file(path):
    try:
        return stat.S_ISREG(os.stat(path, follow_symlinks=False).st_mode)
    except OSError:
        return False


def _windows_drive_roots():
    try:
        drives = list(os.listdrives())
    except (AttributeError, OSError):
        drives = [f"{letter}:\\" for letter in "DEFGHIJKLMNOPQRSTUVWXYZ"]
    try:
        import ctypes
        get_type = ctypes.windll.kernel32.GetDriveTypeW
        get_type.argtypes = [ctypes.c_wchar_p]
        get_type.restype = ctypes.c_uint
        return [path for path in drives if get_type(path.rstrip("\\/") + "\\") == 2]
    except (AttributeError, OSError):
        system = (os.environ.get("SystemDrive") or "C:").upper().rstrip("\\/")
        return [path for path in drives if not path.upper().startswith(system)]


def device_roots(roots=None):
    if roots is not None:
        values = list(roots)
    else:
        raw = os.environ.get("BIBLIOTECA_DEVICE_ROOTS", "")
        if raw.strip():
            values = [p.strip() for p in raw.split(os.pathsep) if p.strip()]
        elif os.name == "nt":
            values = _windows_drive_roots()
        else:
            values = ["/media", "/run/media", "/mnt", "/Volumes"]
            runtime = os.environ.get("XDG_RUNTIME_DIR")
            if not runtime and hasattr(os, "getuid"):
                runtime = f"/run/user/{os.getuid()}"
            if runtime:
                values.append(os.path.join(runtime, "gvfs"))
    result = []
    seen = set()
    for value in values:
        if not value:
            continue
        expanded = os.path.expanduser(value)
        key = os.path.normcase(os.path.abspath(expanded))
        if key not in seen:
            seen.add(key)
            result.append(expanded)
    return result


def _find_clippings(directory):
    try:
        with os.scandir(directory) as it:
            for entry in it:
                try:
                    if entry.name.lower() in KINDLE_CLIPPINGS and entry.is_file(follow_symlinks=False):
                        return entry.path
                except OSError:
                    continue
    except OSError:
        return None
    return None


def _kindle_clippings_in(path):
    found = _find_clippings(path)
    if found:
        return found
    return _find_clippings(os.path.join(path, "documents"))


def _kobo_db_in(path):
    kobo_dir = os.path.join(path, ".kobo")
    if os.path.islink(kobo_dir):
        return None
    db_path = os.path.join(kobo_dir, KOBO_SQLITE)
    return db_path if _regular_file(db_path) else None


def detect_devices(roots=None):
    devices = []
    seen_dirs = set()
    seen_devices = set()
    for root in device_roots(roots):
        if not os.path.isdir(root):
            continue
        stack = [(os.path.abspath(root), 0)]
        while stack:
            path, depth = stack.pop()
            try:
                st = os.stat(path)
                key = (st.st_dev, st.st_ino)
            except OSError:
                continue
            if key in seen_dirs:
                continue
            seen_dirs.add(key)

            kobo_db = _kobo_db_in(path)
            if kobo_db:
                device_key = ("kobo", os.path.realpath(kobo_db))
                if device_key not in seen_devices:
                    seen_devices.add(device_key)
                    devices.append({"kind": "kobo", "db_path": kobo_db})
                continue

            clippings = _kindle_clippings_in(path)
            if clippings:
                device_key = ("kindle", os.path.realpath(clippings))
                if device_key not in seen_devices:
                    seen_devices.add(device_key)
                    devices.append({"kind": "kindle", "clippings_path": clippings})
                continue

            if depth >= MAX_SCAN_DEPTH:
                continue
            try:
                with os.scandir(path) as it:
                    for entry in it:
                        try:
                            if entry.name.startswith(".") or entry.name.lower() in ("lost+found", "system volume information"):
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                stack.append((entry.path, depth + 1))
                        except OSError:
                            continue
            except OSError:
                continue
    return devices


def _snapshot_kobo(db_path):
    tmpdir = tempfile.mkdtemp(prefix="librotheca-kobo-")
    dst = os.path.join(tmpdir, KOBO_SQLITE)
    try:
        if not _regular_file(db_path):
            raise ValueError("No se pudo leer la base de datos del Kobo.")
        if os.path.getsize(db_path) > MAX_KOBO_DB_BYTES:
            raise ValueError("La base de datos del Kobo es demasiado grande para sincronizarla.")
        shutil.copyfile(db_path, dst)
        for suffix in ("-wal", "-shm"):
            src = db_path + suffix
            if not _regular_file(src):
                continue
            if os.path.getsize(src) > MAX_KOBO_WAL_BYTES:
                raise ValueError("La base de datos del Kobo es demasiado grande para sincronizarla.")
            shutil.copyfile(src, dst + suffix)
        conn = sqlite3.connect(dst, timeout=5.0)
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("PRAGMA journal_mode = DELETE")
        finally:
            conn.close()
        for suffix in ("-wal", "-shm"):
            side = dst + suffix
            if os.path.exists(side):
                try:
                    os.remove(side)
                except OSError:
                    pass
        return dst, tmpdir
    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise


def _goodreads_cutoff(conn):
    row = conn.execute("SELECT value FROM app_meta WHERE key = 'pipeline_meta'").fetchone()
    if not row:
        return ""
    try:
        meta = json.loads(row[0] or "{}")
    except (TypeError, ValueError):
        meta = {}
    source = (meta or {}).get("goodreads_source") or ""
    if not source:
        return ""
    m = re.search(r"(\d{2})(\d{2})\.csv$", os.path.basename(str(source)))
    if not m:
        return DEFAULT_GR_CUTOFF
    return f"{2000 + int(m.group(2)):04d}-{int(m.group(1)):02d}-31"


def _book_overrides(ctx):
    path = ctx.get("manual_edits_path")
    if not path or not os.path.exists(path):
        return {}
    edits = load_json(path, {})
    overrides = edits.get("book_overrides") if isinstance(edits, dict) else {}
    return overrides if isinstance(overrides, dict) else {}


def _persist_manual_progress(ctx, entries):
    path = ctx.get("manual_edits_path")
    if not path or not entries:
        return

    def mutate(edit):
        current = edit.setdefault("manual_progress", [])
        seen = {p.get("id") for p in current if isinstance(p, dict)}
        for entry in entries:
            if entry["id"] not in seen:
                current.append(entry)
                seen.add(entry["id"])

    update_json(path, dict, mutate)


def _apply_kobo_progress(conn, ctx, kb, lookup, books, cutoff, overrides):
    bid = resolve_book(kb, lookup, books)
    if not bid:
        return None, None, False, False, False
    row = conn.execute("""
        SELECT id, pages, shelf, date_read, date_started, kobo_percent_read,
               reading_seconds, pages_per_hour, sources
        FROM books WHERE id = ?
    """, (bid,)).fetchone()
    if not row:
        return None, None, False, False, False

    override = overrides.get(bid) if isinstance(overrides.get(bid), dict) else {}
    pct_num = max(0.0, min(100.0, float(kb.get("percent_read") or 0)))
    pct = max(0, min(100, int(round(pct_num))))
    secs = max(0, int(kb.get("reading_seconds") or 0))
    last_date = valid_date(kb.get("date_last_read"))
    last_ts = kb.get("date_last_read_ts") or last_date
    started = valid_date(kb.get("date_started"))

    changes = {}
    if pct_num > float(row["kobo_percent_read"] or 0):
        changes["kobo_percent_read"] = round(pct_num, 4)
    if secs > int(row["reading_seconds"] or 0):
        changes["reading_seconds"] = secs
    if started and "date_started" not in override and (not row["date_started"] or started < row["date_started"]):
        changes["date_started"] = started

    shelf = row["shelf"]
    date_read = row["date_read"] or ""
    if kb.get("read_status") == 2 and last_date:
        if "shelf" not in override and shelf != "read" and (not cutoff or last_date > cutoff):
            shelf = "read"
            changes["shelf"] = "read"
        if "date_read" not in override and not date_read and shelf == "read":
            date_read = last_date
            changes["date_read"] = date_read

    sources = []
    try:
        sources = json.loads(row["sources"] or "[]")
    except (TypeError, ValueError):
        sources = []
    if "kobo" not in sources:
        changes["sources"] = json.dumps(sorted(set(sources) | {"kobo"}))

    final_pct = float(changes.get("kobo_percent_read", row["kobo_percent_read"] or 0))
    final_secs = int(changes.get("reading_seconds", row["reading_seconds"] or 0))
    if final_secs >= 600 and row["pages"]:
        pph = round((float(row["pages"]) * max(0.1, final_pct / 100.0)) / (final_secs / 3600.0), 1)
        if 5.0 <= pph <= 180.0 and row["pages_per_hour"] != pph:
            changes["pages_per_hour"] = pph

    if changes:
        fields = ", ".join(f"{name} = ?" for name in changes)
        conn.execute(f"UPDATE books SET {fields} WHERE id = ?", (*changes.values(), bid))

    entry = None
    added = False
    if last_ts and (kb.get("read_status") or pct > 0 or secs >= 60):
        page_est = None
        if row["pages"] and pct > 0:
            page_est = max(1, min(int(row["pages"]), int(round(float(row["pages"]) * pct / 100.0))))
        entry = {
            "id": stable_id("kobo_prog", bid, last_ts, str(pct), str(page_est)),
            "book_id": bid,
            "source": "kobo",
            "page": page_est,
            "percent": pct,
            "note_text": "",
            "created_at": last_ts,
        }
        cur = conn.execute(
            "INSERT OR IGNORE INTO progress_updates (id, book_id, source, page, percent, note_text, created_at) VALUES (?,?,?,?,?,?,?)",
            (entry["id"], bid, "kobo", page_est, pct, "", last_ts),
        )
        added = cur.rowcount > 0
        if added:
            conn.execute("""
                UPDATE books SET progress_count = (SELECT COUNT(*) FROM progress_updates WHERE book_id = ?)
                WHERE id = ?
            """, (bid, bid))

    if changes or added:
        conn.commit()
    return bid, entry, added, bool(changes), True


def _sync_kobo(conn, ctx, device):
    cutoff = _goodreads_cutoff(conn)
    overrides = _book_overrides(ctx)
    snapshot, tmpdir = _snapshot_kobo(device["db_path"])
    try:
        with open(snapshot, "rb") as f:
            raw = f.read(MAX_KOBO_DB_BYTES + 1)
        if len(raw) > MAX_KOBO_DB_BYTES:
            raise ValueError("La base de datos del Kobo es demasiado grande para sincronizarla.")
        kobo_books = read_kobo_db(snapshot)
        try:
            with conn:
                ann = import_annotations(conn, ctx, raw, "kobo", allow_empty=True)
        except ValueError as exc:
            if "tablas de anotaciones de Kobo" not in str(exc):
                raise
            ann = {"imported": 0, "duplicates": 0, "books": 0, "book_ids": [], "unmatched": []}

        lookup, books = build_book_index(conn)
        touched = set(ann.get("book_ids") or [])
        progress_entries = []
        progress_added = 0
        unmatched = list(ann.get("unmatched") or [])
        for kb in kobo_books:
            bid, entry, added, state_changed, matched = _apply_kobo_progress(
                conn, ctx, kb, lookup, books, cutoff, overrides
            )
            if not matched:
                title = (kb.get("title") or "").strip()
                if title and title not in unmatched and len(unmatched) < 5:
                    unmatched.append(title[:120])
                continue
            if entry:
                progress_entries.append(entry)
            if added:
                progress_added += 1
            if added or state_changed:
                touched.add(bid)

        if progress_entries:
            _persist_manual_progress(ctx, progress_entries)
        return {
            "kind": "kobo",
            "label": "Kobo",
            "imported": ann["imported"],
            "duplicates": ann["duplicates"],
            "progress": progress_added,
            "books": len(touched),
            "unmatched": sorted(unmatched)[:5],
            "touched_ids": sorted(touched),
        }
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _sync_kindle(conn, ctx, device):
    path = device["clippings_path"]
    if not _regular_file(path):
        raise ValueError("No se pudo leer el archivo de notas del Kindle.")
    if os.path.getsize(path) > MAX_UPLOAD:
        raise ValueError("El archivo de notas del Kindle supera el límite de 48 MB.")
    with open(path, "rb") as f:
        raw = f.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise ValueError("El archivo de notas del Kindle supera el límite de 48 MB.")
    with conn:
        result = import_annotations(conn, ctx, raw, "kindle", allow_empty=True)
    return {
        "kind": "kindle",
        "label": "Kindle",
        "imported": result["imported"],
        "duplicates": result["duplicates"],
        "progress": 0,
        "books": result["books"],
        "unmatched": result.get("unmatched") or [],
        "touched_ids": result.get("book_ids") or [],
    }


def sync_devices(conn, ctx, roots=None):
    devices = detect_devices(roots)
    if not devices:
        return {
            "devices": [],
            "imported": 0,
            "duplicates": 0,
            "progress": 0,
            "books": 0,
            "touched_ids": [],
            "message": "No se encontró ningún lector conectado por USB.",
        }

    results = []
    touched = set()
    for device in devices:
        kind = device["kind"]
        label = "Kobo" if kind == "kobo" else "Kindle"
        try:
            if kind == "kobo":
                item = _sync_kobo(conn, ctx, device)
            elif kind == "kindle":
                item = _sync_kindle(conn, ctx, device)
            else:
                continue
        except ValueError as exc:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            item = {"kind": kind, "label": label, "error": str(exc), "imported": 0, "duplicates": 0,
                    "progress": 0, "books": 0, "unmatched": [], "touched_ids": []}
        except (OSError, sqlite3.Error):
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            item = {
                "kind": kind,
                "label": label,
                "error": "No se pudo leer el lector. Comprueba que esté desbloqueado y vuelve a intentarlo.",
                "imported": 0,
                "duplicates": 0,
                "progress": 0,
                "books": 0,
                "unmatched": [],
                "touched_ids": [],
            }
        touched.update(item.pop("touched_ids", []))
        results.append(item)

    return {
        "devices": results,
        "imported": sum(item.get("imported", 0) for item in results),
        "duplicates": sum(item.get("duplicates", 0) for item in results),
        "progress": sum(item.get("progress", 0) for item in results),
        "books": len(touched),
        "touched_ids": sorted(touched),
    }
