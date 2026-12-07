import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "pipeline"))
from utils import LECTURAS_DIR  # noqa: E402
DB_PATH = os.path.join(PROJECT_ROOT, "data", "library.db")
VAULT_BOOKS_DIR = os.path.join(PROJECT_ROOT, "vault", "Libros")
MANUAL_EDITS_PATH = os.path.join(PROJECT_ROOT, "data", "manual_edits.json")
BASELINE_PATH = os.environ.get("BASELINE_SNAPSHOT_PATH", "")


def check_readonly_integrity():
    print("1. Verificando integridad de solo lectura sobre Lecturas/ ...")
    if not BASELINE_PATH or not os.path.exists(BASELINE_PATH):
        print("   OMITIDO: BASELINE_SNAPSHOT_PATH no configurado o no encontrado.")
        return
    baseline = json.load(open(BASELINE_PATH, encoding="utf-8"))
    current = {}
    for root, dirs, files in os.walk(LECTURAS_DIR):
        dirs[:] = [d for d in dirs if d not in ("Biblioteca_App", "d2L")]
        for f in files:
            p = os.path.join(root, f)
            st = os.stat(p)
            current[os.path.relpath(p, LECTURAS_DIR)] = [st.st_size, int(st.st_mtime)]

    missing = set(baseline) - set(current)
    changed = [k for k in baseline if k in current and baseline[k] != current[k]]
    assert not missing, f"Archivos eliminados!: {missing}"
    assert not changed, f"Archivos modificados!: {changed}"
    print(f"   OK: {len(baseline)} archivos originales 100% intactos (0 modificados, 0 borrados).")


def check_database_and_vault():
    print("2. Verificando SQLite, FTS5 y Vault Markdown ...")
    assert os.path.exists(DB_PATH), f"No existe {DB_PATH}"
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    total_books = cur.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    read_books = cur.execute("SELECT COUNT(*) FROM books WHERE shelf='read'").fetchone()[0]
    total_hl = cur.execute("SELECT COUNT(*) FROM highlights").fetchone()[0]
    total_notes = cur.execute("SELECT COUNT(*) FROM highlights WHERE TRIM(COALESCE(note,'')) != ''").fetchone()[0]
    kobo_hl = cur.execute("SELECT COUNT(*) FROM highlights WHERE source='kobo'").fetchone()[0]
    gpb_hl = cur.execute("SELECT COUNT(*) FROM highlights WHERE source='gpb'").fetchone()[0]
    covers = cur.execute("SELECT COUNT(*) FROM books WHERE cover_path IS NOT NULL AND cover_path != ''").fetchone()[0]
    countries = cur.execute("SELECT COUNT(*) FROM books WHERE author_country IS NOT NULL AND author_country != ''").fetchone()[0]
    genres = cur.execute("SELECT COUNT(DISTINCT primary_genre) FROM books").fetchone()[0]
    prog_cnt = cur.execute("SELECT COUNT(*) FROM progress_updates").fetchone()[0]
    hc_cnt = cur.execute("SELECT COUNT(*) FROM books WHERE hc_rating IS NOT NULL").fetchone()[0]
    ol_cnt = cur.execute("SELECT COUNT(*) FROM books WHERE ol_rating IS NOT NULL").fetchone()[0]
    gb_cnt = cur.execute("SELECT COUNT(*) FROM books WHERE gb_rating IS NOT NULL").fetchone()[0]

    # FTS5 sanity check using a sample word from an existing highlight
    sample_row = cur.execute("SELECT quote FROM highlights WHERE LENGTH(TRIM(COALESCE(quote,''))) > 20 LIMIT 1").fetchone()
    sample_word = None
    fts_hits = 0
    if sample_row and sample_row[0]:
        import re
        words = [w for w in re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{5,}", sample_row[0])]
        if words:
            sample_word = words[0].lower()
            fts_hits = cur.execute("SELECT COUNT(*) FROM highlights_fts WHERE highlights_fts MATCH ?", (f'"{sample_word}"*',)).fetchone()[0]
    conn.close()

    md_files = [f for f in os.listdir(VAULT_BOOKS_DIR) if f.endswith(".md")]
    assert total_books >= 1, f"Esperaba >=1 libro, hay {total_books}"
    assert read_books >= 1, f"Esperaba >=1 leído, hay {read_books}"
    assert total_hl >= 1, f"Esperaba >=1 subrayado, hay {total_hl}"
    if sample_word:
        assert fts_hits >= 1, f"FTS5 falló buscando '{sample_word}'"
    assert len(md_files) >= 1, f"Esperaba >=1 nota Markdown, hay {len(md_files)}"

    print(f"   OK: {total_books} libros ({read_books} leídos), {total_hl} subrayados (Kobo={kobo_hl}, GPB={gpb_hl}), {total_notes} notas, {prog_cnt} progress updates GDPR.")
    print(f"   OK: Ratings multi-plataforma -> Hardcover={hc_cnt}, Open Library={ol_cnt}, Google Books={gb_cnt}.")
    print(f"   OK: {covers}/{total_books} portadas locales, {countries}/{total_books} con país de autor, {genres} géneros macro.")
    print(f"   OK: FTS5 verificado ({sample_word}={fts_hits}).")
    print(f"   OK: Vault Markdown con {len(md_files)} fichas en vault/Libros/.")


def check_api_endpoints():
    print("3. Verificando servidor HTTP y endpoints REST ...")
    import tempfile
    port = 8769
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
        json.dump({}, tf)
        temp_sec = tf.name
    env = os.environ.copy()
    env["BIBLIOTECA_SECRETS_PATH"] = temp_sec
    proc = subprocess.Popen(
        [sys.executable, os.path.join(PROJECT_ROOT, "app", "server.py"), "--port", str(port), "--no-browser"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        base = f"http://127.0.0.1:{port}"
        # Wait for startup
        for _ in range(25):
            try:
                with urllib.request.urlopen(base + "/api/library", timeout=2) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.25)

        # GET /
        with urllib.request.urlopen(base + "/") as r:
            assert r.status == 200
            html = r.read().decode("utf-8")
            assert "Librotheca" in html

        # GET /api/library
        lib = json.loads(urllib.request.urlopen(base + "/api/library").read().decode("utf-8"))
        assert len(lib["books"]) >= 1

        # GET /assets/covers/<cover>
        any_cover = next((b["cover_path"] for b in lib["books"] if b.get("cover_path")), None)
        if any_cover:
            cover_url = base + "/" + "/".join(urllib.parse.quote(seg) for seg in any_cover.split("/"))
            with urllib.request.urlopen(cover_url) as r:
                assert r.status == 200 and len(r.read()) > 1000, f"Fallo al servir portada {any_cover}"

        # GET /api/books/<id>
        sample_book = next((b for b in lib["books"] if b["highlight_count"] > 0), lib["books"][0])
        detail = json.loads(urllib.request.urlopen(base + "/api/books/" + urllib.parse.quote(sample_book["id"])).read().decode("utf-8"))
        assert len(detail["highlights"]) == sample_book["highlight_count"]

        # GET /api/highlights
        qres = json.loads(urllib.request.urlopen(base + "/api/highlights?limit=5").read().decode("utf-8"))
        assert qres["total"] >= 1

        # GET /api/progress
        pres = json.loads(urllib.request.urlopen(base + "/api/progress?has_note=1").read().decode("utf-8"))
        assert "total" in pres

        # Verify analytics blocks & endpoints (Wrapped, Calendar, Gantt, Series, Related, Hardcover Diff, Anki)
        assert "series" in lib["analytics"]
        assert "wrapped" in lib["analytics"]
        assert "activity_calendar" in lib["analytics"]
        assert "monthly_timeline" in lib["analytics"]
        assert "gantt_reads" in lib["analytics"]

        hcdiff = json.loads(urllib.request.urlopen(base + "/api/hardcover/diff").read().decode("utf-8"))
        assert "items" in hcdiff

        rev5 = json.loads(urllib.request.urlopen(base + "/api/highlights?review_mode=1").read().decode("utf-8"))
        if rev5["items"]:
            rel = json.loads(urllib.request.urlopen(base + "/api/highlights/" + urllib.parse.quote(rev5["items"][0]["id"]) + "/related").read().decode("utf-8"))
            assert "items" in rel

        anki_tsv = urllib.request.urlopen(base + "/api/highlights?has_note=1&format=anki").read().decode("utf-8")
        if anki_tsv.strip():
            assert "\t" in anki_tsv and "milibroteca" in anki_tsv

        # POST + DELETE manual highlight test (and clean up!)
        payload = json.dumps({
            "quote": "Cita de prueba automatizada temporal",
            "note": "Nota de prueba",
            "page_number": 42,
            "color": "green",
        }).encode("utf-8")
        req = urllib.request.Request(
            base + "/api/books/" + urllib.parse.quote(sample_book["id"]) + "/highlights",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        created = json.loads(urllib.request.urlopen(req).read().decode("utf-8"))
        assert created["source"] == "manual"
        del_req = urllib.request.Request(
            base + "/api/highlights/" + urllib.parse.quote(created["id"]),
            method="DELETE",
        )
        deleted = json.loads(urllib.request.urlopen(del_req).read().decode("utf-8"))
        assert deleted["deleted"] == created["id"]

        print(f"   OK: Todos los endpoints REST (GET /, /api/library, /api/books, /api/highlights, POST/DELETE manual) pasaron.")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        if os.path.exists(temp_sec):
            os.unlink(temp_sec)


if __name__ == "__main__":
    import urllib.parse
    check_readonly_integrity()
    check_database_and_vault()
    check_api_endpoints()
    print("\nTODAS LAS VERIFICACIONES PASARON CON EXITO.")
