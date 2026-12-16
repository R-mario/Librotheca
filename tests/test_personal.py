"""Public HTTP contracts for private accounts, imports, Wrapped and discovery."""
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from http_fixture import ROOT, TestServer, session, setup_owner

sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "pipeline"))

OWNER = {"username": "owner", "password": "owner-test-2026"}
READER = {"username": "reader", "password": "reader-test-2026"}
GOODREADS = """\ufeffBook Id;Title;Author;My Rating;Average Rating;Number of Pages;Date Read;Date Added;Exclusive Shelf;My Review;Private Notes;Bookshelves
101;Dune;Frank Herbert;5;4,2;600;2025/03/15;2024/01/01;read;"(4,5/5)<br>Me gustó &amp; mucho";Una nota solo mía;science-fiction
102;El último faro;Mar Ruiz;0;;;;;to-read;;;
103;Otra historia;Mar Ruiz;0;;NaN;2025/02/30;;read;;;
104;La primera;Mar Ruiz;0;;;2024/01/21;;read;;;
105;El último día;Mar Ruiz;3;;250;2025/03/19;;read;;;
"""
STORYGRAPH = """Title,Authors,Contributors,ISBN/UID,Format,Read Status,Date Added,Last Date Read,Dates Read,Read Count,Moods,Pace,Character- or Plot-Driven?,Star Rating,Review,Content Warnings,Tags,Owned?
Dune,Frank Herbert,,9780441013593,paperback,read,2024/01/01,2025/03/15,"2023/05/01-2023/05/20, 2025/03/01-2025/03/15",2,"adventurous, dark",slow,Plot,4.25,<p>Arena &amp; especia</p>,,favoritos,Yes
Piranesi,"Susanna Clarke, Otro Autor",,9781635575637,digital,did-not-finish,2025/02/01,,,0,mysterious,medium,,,,,,No
Circe,Madeline Miller,,,audio,paused,2025/04/01,,,0,,,,,,,,No
Mañana,Gabrielle Zevin,,,,currently-reading,2025/05/01,,2025/05/02-,0,,fast,,,,,,No
"""


def zipped(name, contents):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, contents)
    return buf.getvalue()


class HttpTest(unittest.TestCase):
    def start(self, **opts):
        self.server = TestServer(**opts)
        self.addCleanup(self.server.close)
        self.base = self.server.base
        self.owner = session()

    def call(self, endpoint, data=None, *, who=None, status=200, method=None, headers=None, raw=False):
        headers = dict(headers or {})
        if isinstance(data, bytes):
            headers["Content-Type"] = "application/octet-stream"
        elif data is not None:
            data = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + "/api/" + endpoint, data, headers, method=method)
        try:
            resp = (who or self.owner).open(request, timeout=30)
        except urllib.error.HTTPError as error:
            resp = error
        with resp:
            body = resp.read()
            self.assertEqual(resp.status, status, (endpoint, body[:300]))
            self.assertIn("no-store", resp.headers.get("Cache-Control", ""))
            return (resp.headers, body) if raw else json.loads(body)


class TestAccounts(HttpTest):
    def test_owner_setup_and_private_account_isolation(self):
        self.start(sample=True)
        self.assertTrue(self.call("auth/status")["needs_admin_setup"])
        self.call("library", status=401)
        self.call("auth/setup-admin", OWNER, status=403, headers={"X-Forwarded-For": "192.0.2.1"})
        self.call("auth/setup-admin", OWNER, status=403, headers={"Origin": "https://otro.invalid"})
        self.call("auth/setup-admin", {"username": [], "password": 33}, status=400)
        self.call("auth/setup-admin", dict(OWNER, password="corta"), status=400)
        boot = setup_owner(self.owner, self.base)
        self.assertTrue(boot["user"]["is_primary"])
        self.assertTrue(boot["can_sync"])
        self.assertFalse(boot["user"]["library_public"])
        self.assertFalse(boot["registration_open"])
        self.assertFalse(self.call("auth/status")["pipeline"])
        self.call("pipeline/run", {}, status=422)
        self.assertEqual(self.call("library")["books"][0]["private_notes"], "Nota privada")
        self.call("auth/setup-admin", READER, status=400)
        reader = session()
        self.call("auth/register", READER, who=reader, status=400)
        code = self.call("admin/invitations", {}, status=201)["invitation"]["code"]
        self.assertTrue(self.call("auth/invite?code=" + code, who=reader)["valid"])
        registered = self.call("auth/register", dict(READER, code=code), status=201, who=reader)
        self.assertFalse(registered["can_sync"])
        self.assertFalse(registered["is_admin"])
        self.assertEqual(self.call("library", who=reader)["books"], [])
        self.call("auth/register", dict(READER, code=code, username="extra"), status=400, who=session())
        for path in ("library?u=owner", "books/test:1?u=owner", "progress?u=owner", "highlights?u=owner",
                     "recommendations?u=owner", "pipeline/status", "admin/users"):
            with self.subTest(path=path):
                self.call(path, status=403, who=reader)
        self.call("library?u=reader", status=403)
        self.call("library", status=403, who=reader, headers={"X-Library-User": "owner"})
        data = {"csv_text": GOODREADS}
        for path in ("account/import-goodreads?u=owner", "pipeline/run", "admin/users"):
            self.call(path, data, status=403, who=reader)
        old = {"X-Library-Account": boot["user"]["id"]}
        self.call("account/import-goodreads", data, status=409, who=reader, headers=old)
        self.assertTrue(self.call("library", status=409, who=reader, headers=old)["session_changed"])
        self.call("auth/logout", {}, status=409, who=reader, headers=old)
        self.call("account/import-goodreads", data, who=reader)
        self.assertEqual(self.call("account", who=reader)["stats"]["books"], 5)
        self.assertEqual(self.call("account")["stats"]["books"], 1)
        self.assertFalse((self.server.path / "manual_edits.json").exists())
        self.call("library", who=session(), status=401)

    def test_isolated_covers_notes_and_discovery_for_same_book(self):
        self.start()
        setup_owner(self.owner, self.base)
        reader = session()
        code = self.call("admin/invitations", {}, status=201)["invitation"]["code"]
        uid = self.call("auth/register", dict(READER, code=code), status=201, who=reader)["user"]["id"]
        for who, name, rating, root in (
            (self.owner, "owner", 5, self.server.path),
            (reader, "reader", 1, self.server.path / "users" / uid),
        ):
            csv = f"Book Id,Title,Author,My Rating,Exclusive Shelf,Private Notes\n101,Dune,Frank Herbert,{rating},read,{name}"
            self.call("account/import-goodreads", {"csv_text": csv, "include_private_notes": True}, who=who)
            self.call("account/import-annotations?source=ebook",
                      f"Title,Quote\nDune,{name}".encode(), who=who)
            covers = root / "assets" / "covers"
            covers.mkdir(parents=True, exist_ok=True)
            (covers / "same.jpg").write_bytes(name.encode())
        for who, name in ((self.owner, "owner"), (reader, "reader"), (self.owner, "owner")):
            book = self.call("library", who=who)["books"][0]
            self.assertEqual(book["private_notes"], name)
            self.assertEqual(self.call("highlights", who=who)["total"], 1)
            self.assertEqual(self.call("highlights?q=" + name, who=who)["total"], 1)
            with who.open(self.base + "/assets/covers/same.jpg", timeout=5) as res:
                self.assertEqual(res.read(), name.encode())
                self.assertIn("no-store", res.headers["Cache-Control"])
            titles = {b["title"] for b in self.call("recommendations?scope=general&limit=10", who=who)["items"]}
            self.assertEqual("El mesías de Dune" in titles, name == "owner")

    def test_account_recovery_is_local_and_revokes_sessions(self):
        self.start()
        setup_owner(self.owner, self.base)
        uid = self.call("admin/users", dict(READER, library_public=True), status=201)["user"]["id"]
        reader = session()
        self.assertFalse(self.call("auth/login", READER, who=reader)["user"]["library_public"])
        for edit in ({"library_public": True}, {"password": "other-password"}):
            self.call("admin/users/" + uid, edit, method="PATCH", status=403)
        self.call("account", {"current_password": 123, "new_password": "change-password"},
                  method="PATCH", who=reader, status=400)
        self.call("admin/users/" + uid, {"is_active": "false"}, method="PATCH", status=400)
        self.call("library?u=reader", status=403)
        cmd = [sys.executable, str(ROOT / "app/server.py"), "--reset-password", "reader"]
        subprocess.run(cmd, input="fresh-password\nfresh-password\n", text=True, capture_output=True,
                       env=self.server.env, check=True, timeout=10, start_new_session=True)
        self.call("library", who=reader, status=401)
        self.call("auth/login", READER, who=reader, status=401)
        self.call("auth/login", dict(READER, password="fresh-password"), who=reader)
        self.call("library", who=reader)

    def test_logout_revokes_only_that_session_and_password_change_revokes_others(self):
        self.start()
        setup_owner(self.owner, self.base)
        second = session()
        headers, _ = self.call("auth/login", OWNER, who=second, raw=True)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.call("auth/logout", {}, who=second)
        self.call("library", who=second, status=401)
        self.call("library", who=session(), headers={"Cookie": cookie.split(";")[0]}, status=401)
        self.call("library")
        self.call("auth/login", OWNER, who=second)
        changed = {"current_password": "wrong", "new_password": "different-pass-2000"}
        self.call("account", changed, method="PATCH", status=400)
        self.call("account", dict(changed, current_password=OWNER["password"]), method="PATCH")
        self.call("library")
        self.call("library", who=second, status=401)
        self.call("auth/login", OWNER, status=401, who=second)
        self.call("auth/login", dict(OWNER, password=changed["new_password"]), who=second)

    def test_open_registration_starts_after_owner_setup(self):
        self.start(env={"BIBLIOTECA_OPEN_REGISTRATION": "true"})
        self.call("auth/register", READER, status=400)
        self.assertTrue(setup_owner(self.owner, self.base)["registration_open"])
        user = self.call("auth/register", dict(READER, role="admin", library_public=True), who=session(), status=201)["user"]
        self.assertFalse(user["library_public"])
        self.assertEqual(user["role"], "user")
        self.call("auth/register", READER, who=session(), status=400)

    def test_single_use_invitation_is_atomic(self):
        self.start()
        setup_owner(self.owner, self.base)
        code = self.call("admin/invitations", {}, status=201)["invitation"]["code"]

        def redeem(username):
            try:
                payload = json.dumps(dict(READER, code=code, username=username)).encode()
                req = urllib.request.Request(self.base + "/api/auth/register", payload, {"Content-Type": "application/json"})
                with session().open(req, timeout=15) as result:
                    return result.status
            except urllib.error.HTTPError as exc:
                exc.close()
                return exc.code

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(redeem, ("first", "second"))), [201, 400])
        self.assertEqual(len(self.call("admin/users")["items"]), 2)

    def test_home_progress_undo_and_reading_fields(self):
        self.start(sample=True)
        setup_owner(self.owner, self.base)
        self.call("books/test:1", {"shelf": "currently-reading", "pages": 300}, method="PATCH")
        self.call("books/test:1/highlights", {"quote": "Más adelante", "page_number": 120}, status=201)
        book = self.call("library")["books"][0]
        self.assertEqual((book["reading_page"], book["reading_percent"]), (120, 40))

        entry = self.call("books/test:1/progress", {"page": 150}, status=201)
        self.assertEqual(self.call("library")["books"][0]["reading_page"], 150)
        self.call("progress/" + urllib.parse.quote(entry["id"]), method="DELETE")
        book = self.call("library")["books"][0]
        self.assertEqual((book["reading_page"], book["progress_count"]), (120, 0))
        self.call("progress/" + urllib.parse.quote(entry["id"]), method="DELETE", status=404)

    def test_public_profile_visibility_and_privacy_controls(self):
        self.start(sample=True)
        setup_owner(self.owner, self.base)
        reader = session()
        code = self.call("admin/invitations", {}, status=201)["invitation"]["code"]
        uid = self.call("auth/register", dict(READER, code=code), status=201, who=reader)["user"]["id"]

        # Add a highlight with a secret personal note and a diary entry on owner's book
        self.call("books/test:1", {"shelf": "currently-reading", "pages": 200}, method="PATCH")
        self.call("books/test:1/highlights", {
            "quote": "Frase pública memorable",
            "note": "secretoexclusivo del margen",
        }, status=201)
        self.call("books/test:1/progress", {
            "page": 42,
            "note_text": "Entrada privada del diario",
        }, status=201)
        self.call("books/test:1/progress", {"note_text": "Solo una nota"}, status=201)
        own = self.call("library")["books"][0]
        self.assertEqual(own["diary_percent"], 21)
        self.assertEqual((own["reading_page"], own["reading_percent"]), (42, 21))
        self.assertEqual(own["last_highlight"]["quote"], "Frase pública memorable")
        self.assertTrue(own["reading_since"])

        # Admin cannot change another user's public_prefs
        self.call("admin/users/" + uid, {"public_prefs": {"show_diary": True}}, method="PATCH", status=403)

        # Owner enables public profile with defaults (reviews/highlights/stats ON; notes/diary OFF)
        res = self.call("account", {"library_public": True}, method="PATCH")
        self.assertTrue(res["user"]["library_public"])
        self.assertFalse(res["user"]["public_prefs"]["show_notes"])
        self.assertFalse(res["user"]["public_prefs"]["show_diary"])

        # Reader visits owner's public profile
        lib = self.call("library?u=owner", who=reader)
        self.assertTrue(lib["is_viewing_other"])
        self.assertFalse(lib["can_write_library"])
        book = lib["books"][0]
        self.assertEqual(book["private_notes"], "")
        self.assertEqual(book["progress_count"], 0)
        self.assertIsNone(book["diary_percent"])
        # «Leyendo ahora» no filtra la página del diario privado, pero sí muestra la cita pública
        self.assertNotIn("reading_page", book)
        self.assertEqual(book["last_highlight"]["quote"], "Frase pública memorable")
        self.assertNotIn("note", book["last_highlight"])
        self.assertEqual(book["highlight_count"], 1)
        self.assertTrue(lib["analytics"])

        detail = self.call("books/test:1?u=owner", who=reader)
        self.assertEqual(detail["private_notes"], "")
        self.assertEqual(detail["progress_updates"], [])
        self.assertEqual(len(detail["highlights"]), 1)
        self.assertEqual(detail["highlights"][0]["quote"], "Frase pública memorable")
        self.assertEqual(detail["highlights"][0]["note"], "")

        # Diary endpoint & hidden-note search do not leak private content
        self.assertEqual(self.call("progress?u=owner", who=reader)["items"], [])
        self.assertEqual(self.call("highlights?u=owner&has_note=1", who=reader)["total"], 0)
        self.assertEqual(self.call("highlights?u=owner&q=secretoexclusivo", who=reader)["total"], 0)
        self.assertEqual(self.call("highlights?u=owner&q=memorable", who=reader)["total"], 1)

        # Reader cannot write to owner's library even when public
        self.call("books/test:1/progress?u=owner", {"page": 99}, status=403, who=reader)

        # Owner preview mode sees sanitized visitor view and blocks writes
        prev = self.call("library?u=owner&preview=1")
        self.assertTrue(prev["is_viewing_other"])
        self.assertTrue(prev["is_preview"])
        self.assertEqual(prev["books"][0]["private_notes"], "")
        self.call("books/test:1/progress", {"page": 50}, status=403, headers={"X-Library-Preview": "1"})

        # Owner restricts reviews, highlights, and stats
        self.call("account", {
            "library_public": True,
            "public_prefs": {
                "show_reviews": False,
                "show_highlights": False,
                "show_notes": False,
                "show_diary": False,
                "show_stats": False,
            },
        }, method="PATCH")
        lib2 = self.call("library?u=owner", who=reader)
        self.assertEqual(lib2["books"][0]["my_review"], "")
        self.assertEqual(lib2["books"][0]["highlight_count"], 0)
        self.assertEqual(lib2["analytics"], {})
        self.assertEqual(lib2["reading_goals"], {})
        self.assertEqual(self.call("highlights?u=owner", who=reader)["total"], 0)
        detail2 = self.call("books/test:1?u=owner", who=reader)
        self.assertEqual(detail2["highlights"], [])

        # Guest (no login) can view public profile too
        guest_lib = self.call("library?u=owner", who=session())
        self.assertTrue(guest_lib["is_viewing_other"])
        self.assertEqual(guest_lib["books"][0]["private_notes"], "")


class TestPersonalLibrary(HttpTest):
    def setUp(self):
        self.start()
        setup_owner(self.owner, self.base)

    def import_csv(self, text=GOODREADS, **opts):
        return self.call("account/import-goodreads", {"csv_text": text, **opts})

    def test_preview_optional_text_reimport_and_manual_edits(self):
        preview = self.import_csv(preview=True, include_private_notes=True)
        self.assertEqual(preview["total"], 5)
        self.assertEqual(preview["reviews"], 1)
        self.assertEqual(preview["private_notes"], 1)
        self.assertEqual(preview["undated"], 1)
        self.assertEqual(self.call("library")["books"], [])
        self.assertFalse((self.server.path / "manual_edits.json").exists())
        self.import_csv(include_reviews=False)
        book = self.call("books/goodreads:101")
        self.assertFalse(book["my_review"] or book["private_notes"])
        self.assertEqual(book["decimal_rating"], 5)
        self.assertFalse(book["highlights"] or book["progress_updates"])
        res = self.import_csv(include_private_notes=True)
        self.assertEqual((res["imported"], res["updated"]), (0, 5))
        book = self.call("books/goodreads:101")
        self.assertEqual(book["my_review"], "(4,5/5)\nMe gustó & mucho")
        self.assertEqual(book["decimal_rating"], 4.5)
        self.assertEqual(book["private_notes"], "Una nota solo mía")
        self.call("books/goodreads:101", {"my_review": "Mi reseña", "decimal_rating": 4.25}, method="PATCH")
        self.import_csv(include_reviews=False)
        after = self.call("books/goodreads:101")
        self.assertEqual(after["my_review"], "Mi reseña")
        self.assertEqual(after["decimal_rating"], 4.25)
        self.assertEqual(after["private_notes"], "Una nota solo mía")
        self.assertEqual(len(self.call("library")["books"]), 5)

    def test_storygraph_import_detects_format_and_merges_with_goodreads(self):
        self.import_csv()
        preview = self.import_csv(STORYGRAPH, preview=True)
        self.assertEqual((preview["source"], preview["imported"], preview["updated"]), ("storygraph", 3, 1))
        self.assertEqual(preview["shelves"], {"read": 1, "forgotten": 1, "paused": 1, "currently-reading": 1})
        self.import_csv(STORYGRAPH, include_reviews=False)
        dune = self.call("books/goodreads:101")
        self.assertEqual((dune["decimal_rating"], dune["my_rating"]), (4.25, 4))
        self.assertEqual(dune["read_count"], 2)
        self.assertEqual(dune["hc_moods"], ["adventurous", "dark"])
        self.assertIn("storygraph", dune["sources"])
        self.assertIn("ritmo-lento", dune["custom_shelves"])
        self.assertEqual(dune["my_review"], "(4,5/5)\nMe gustó & mucho")  # reviews off: Goodreads text kept
        res = self.import_csv(STORYGRAPH)
        self.assertEqual((res["imported"], res["updated"]), (0, 4))
        books = {b["title"]: b for b in self.call("library")["books"]}
        self.assertEqual(len(books), 8)
        self.assertEqual(self.call("books/goodreads:101")["my_review"], "Arena & especia")
        self.assertEqual(books["Piranesi"]["shelf"], "forgotten")
        self.assertEqual(books["Circe"]["shelf"], "paused")
        self.assertEqual(books["Circe"]["platform"], "Audiolibro")
        piranesi = self.call("books/" + books["Piranesi"]["id"])
        self.assertEqual((piranesi["isbn13"], piranesi["additional_authors"]), ("9781635575637", "Otro Autor"))
        manana = self.call("books/" + books["Mañana"]["id"])
        self.assertEqual((manana["shelf"], manana["date_started"]), ("currently-reading", "2025-05-02"))
        self.assertEqual(self.call("books/goodreads:101")["date_started"], "2025-03-01")
        self.call("account/import-goodreads", {"csv_text": "Title,Pace\nDune,slow\n"}, status=400)

    def test_abandon_pause_and_resume_keep_reading_state(self):
        self.import_csv()
        book = "books/goodreads:105"  # 250 pages
        done = self.call(book, {"shelf": "forgotten", "dnf_page": 100, "dnf_reason": "ritmo"}, method="PATCH")
        self.assertEqual((done["shelf"], done["dnf_page"], done["dnf_percent"], done["dnf_reason"]), ("forgotten", 100, 40.0, "ritmo"))
        self.assertTrue(done["dnf_at"])
        self.call(book, {"dnf_percent": 140}, method="PATCH", status=400)
        self.call(book, {"dnf_reason": "inventado"}, method="PATCH", status=400)
        self.import_csv(include_reviews=False)  # re-import must keep the stopping point
        again = self.call(book)
        self.assertEqual((again["shelf"], again["dnf_percent"]), ("forgotten", 40.0))
        paused = self.call(book, {"shelf": "paused", "paused_page": 125}, method="PATCH")
        self.assertEqual(paused["shelf"], "paused")
        self.assertTrue(paused["paused_at"])
        self.assertEqual(paused["paused_percent"], 50.0)
        self.assertIsNone(paused["dnf_percent"])
        resumed = self.call(book, {"shelf": "currently-reading"}, method="PATCH")
        self.assertIsNone(resumed["paused_at"])
        self.assertIsNone(resumed["paused_percent"])
        self.call(book, {"shelf": "forgotten", "dnf_percent": 60}, method="PATCH")
        self.assertEqual(self.call(book)["dnf_page"], 150)

    def test_primary_web_import_survives_rebuild_with_same_local_export(self):
        import build_outputs

        base = self.server.path
        gr_source = "goodreads_library_export_0525.csv"
        with sqlite3.connect(base / "library.db") as db:
            db.execute("UPDATE app_meta SET value = ? WHERE key = 'pipeline_meta'",
                       (json.dumps({"goodreads_source": gr_source}),))
            db.execute("""INSERT INTO books (id, goodreads_id, title, author, shelf, sources)
                          VALUES ('goodreads:101','101','Dune','Frank Herbert','to-read','["goodreads"]')""")
        csv = "\n".join(GOODREADS.splitlines()[:2])
        self.assertEqual(self.import_csv(csv, include_private_notes=True)["updated"], 1)
        self.import_csv(csv.replace("2025/03/15", "2025/03/16"), include_reviews=False)
        self.call("account/import-annotations?source=ebook", b"Title,Quote\nDune,Desierto")

        def rebuild(source):
            local = dict(id="goodreads:101", title="Dune", author="Frank Herbert", shelf="to-read",
                         goodreads_id="101", highlights=[], progress_updates=[], sources=["goodreads"])
            with patch.object(build_outputs, "MANUAL_EDITS_PATH", str(base / "manual_edits.json")), \
                    patch.object(build_outputs, "HIGHLIGHT_META_PATH", str(base / "highlight_meta.json")):
                return build_outputs.apply_manual_edits([local], gr_source=source)[0]

        rebuilt = rebuild(gr_source)
        self.assertEqual(rebuilt["shelf"], "read")
        self.assertEqual(rebuilt["date_read"], "2025-03-16")
        self.assertEqual(rebuilt["private_notes"], "Una nota solo mía")
        self.assertIn("Me gustó", rebuilt["my_review"])
        self.assertEqual(rebuilt["highlight_count"], 1)
        self.assertEqual(rebuilt["sources"], ["goodreads", "ebook"])
        self.assertEqual(rebuild("goodreads_library_export_0625.csv")["shelf"], "to-read")

    def test_invalid_export_rolls_back_and_missing_ids_are_stable(self):
        small = "Title,Author,My Review\nFicciones,Jorge Luis Borges,\"Primera línea\nSegunda línea\""
        self.assertEqual(self.import_csv(small)["imported"], 1)
        self.assertEqual(self.import_csv(small)["updated"], 1)
        for text in ("", "sin,cabecera", "Title,Author\n,,", small + "\nUno,Autora,Otro,Error", small + '\n"sin cierre'):
            self.call("account/import-goodreads", {"csv_text": text}, status=400)
        self.assertEqual(len(self.call("library")["books"]), 1)

    def test_yearly_totals_sparse_data_and_reviews(self):
        self.assertEqual(self.call("library")["analytics"]["wrapped"]["years"], [])
        self.import_csv(include_private_notes=True)
        wrapped = self.call("library")["analytics"]["wrapped"]
        self.assertEqual(wrapped["years"], ["2025", "2024"])
        self.assertEqual(wrapped["undated"], 1)
        year = wrapped["by_year"]["2025"]
        self.assertEqual((year["books_count"], year["total_pages"], year["prev_year_count"]), (2, 850, 1))
        self.assertEqual(year["avg_rating"], 3.75)
        self.assertEqual(year["months"], [0, 0, 2] + [0] * 9)
        self.assertEqual(year["authors_count"], 2)
        self.assertEqual(year["review_ids"], ["goodreads:101"])
        self.assertEqual(year["longest_book"]["id"], "goodreads:101")
        self.assertNotIn("Una nota solo", json.dumps(wrapped))
        self.assertNotIn("Me gust", json.dumps(wrapped))
        sparse = wrapped["by_year"]["2024"]
        self.assertEqual(sparse["books_count"], 1)
        self.assertFalse(sparse["top_books"] or sparse["review_ids"] or sparse["longest_book"])
        self.assertIsNone(sparse["avg_rating"])

    def test_annotations_preview_matching_duplicates_and_full_text(self):
        self.import_csv()
        path = "account/import-annotations?source=ebook"
        text = ("Título;Autor;Cita;Nota;Página;Fecha\nDune;Frank Herbert;Desierto;Comentario;150;2025-03-10\n"
                "Dune;Otra persona;Equivocado;;12;\nDune;;Desierto;Comentario;150;2025-03-10\n"
                "Otro libro;;Ajeno;;;\n").encode()
        check = self.call(path + "&preview=1", text)
        self.assertEqual((check["imported"], check["duplicates"], check["skipped"]), (1, 1, 2))
        self.assertEqual(self.call("highlights")["total"], 0)
        self.call(path + "&book_id=goodreads:101", text, status=400)
        self.assertEqual(self.call("highlights")["total"], 0)
        self.call(path, text)
        self.assertEqual(self.call(path, text)["duplicates"], 2)
        hl = self.call("highlights?q=desierto")["items"][0]
        self.assertEqual(hl["book_progress"], 0.25)
        self.assertEqual(hl["note"], "Comentario")
        self.assertEqual(self.call("library")["analytics"]["wrapped"]["by_year"]["2025"]["highlights_created"], 1)
        self.call(path + "&book_id=goodreads:102", "nota\nPrimera nota".encode())
        self.assertEqual(self.call("books/goodreads:102")["note_count"], 1)
        self.assertEqual(self.call("books/goodreads:101")["highlight_count"], 1)
        self.assertEqual(len(json.loads((self.server.path / "manual_edits.json").read_text())["manual_highlights"]), 2)

    def test_goodreads_diary_direct_and_nested_archive(self):
        self.import_csv()
        notes = json.dumps([{}, {"notes": [
            {"product": "Dune", "created_at": "2025-03-01 01:02:03 UTC", "note_text": "Hola &amp; mundo",
             "activity_name": "Reading Progress - 40%"},
            {"product": "(not provided)", "activity": "Read status for book Dune", "note_text": "Seguimos"},
            {"product": "Dune", "note_text": "Borrada", "is_deleted": "Yes"},
        ]}]).encode()
        path = "account/import-annotations?source=goodreads"
        self.assertEqual(self.call(path, zipped("nested/notes.zip", zipped("notes.json", notes)))["imported"], 2)
        self.assertEqual(self.call(path, notes)["duplicates"], 2)
        diary = self.call("progress")
        self.assertEqual(diary["total"], 2)
        first = diary["items"][0]
        self.assertEqual((first["note_text"], first["percent"], first["created_at"]),
                         ("Hola & mundo", 40, "2025-03-01T01:02:03"))
        self.assertEqual(self.call("highlights")["total"], 0)
        self.assertEqual(self.call("books/goodreads:101")["progress_count"], 2)

    def test_google_play_kindle_and_kobo_exports(self):
        self.import_csv()
        gpb = """<style>.c1{background-color:#ffff00}</style>
          <table><tr><td></td><td><h1>Dune</h1><p>Frank Herbert</p></td></tr></table>
          <h2>Capítulo 2</h2><table><tr><td><table><tr>
          <td><p><span class="c1">Arena</span></p><p>Qué bonito</p></td>
          <td><p>42</p></td></tr></table></td></tr></table>"""
        kindle = """Dune (Herbert, Frank)
- Tu subrayado en la página 57 | 2025-03-03

Futuro
==========
"""
        db = sqlite3.connect(":memory:")
        try:
            db.executescript("""
                CREATE TABLE content(ContentID, Title, Attribution, ContentType);
                INSERT INTO content VALUES ('libro', 'Dune', 'Frank Herbert', 6);
                CREATE TABLE Bookmark(VolumeID, Text, Annotation, Color, Hidden, BookmarkID);
                INSERT INTO Bookmark VALUES ('libro', 'Agua', 'Nota de Kobo', 0, 0, 'marca');
                INSERT INTO Bookmark VALUES ('libro', 'Oculta', '', 0, 1, 'otra');
            """)
            kobo = db.serialize()
        finally:
            db.close()
        for source, data in [("gpb", zipped("libro.html", gpb)), ("kindle", kindle.encode("utf-16")),
                             ("kobo", zipped(".kobo/KoboReader.sqlite", kobo))]:
            with self.subTest(source=source):
                path = "account/import-annotations?source=" + source
                self.assertEqual(self.call(path, data)["imported"], 1)
                self.assertEqual(self.call(path, data)["duplicates"], 1)
        items = {h["source"]: h for h in self.call("highlights")["items"]}
        self.assertEqual(items["gpb"]["quote"], "Arena")
        self.assertEqual(items["gpb"]["page_number"], 42)
        self.assertEqual(items["gpb"]["note"], "Qué bonito")
        self.assertEqual(items["kindle"]["page_number"], 57)
        self.assertEqual(items["kobo"]["quote"], "Agua")
        self.assertEqual(items["kobo"]["note"], "Nota de Kobo")

    def test_kobo_closed_wal_snapshot_and_incomplete_backup(self):
        self.import_csv()
        path = self.server.path / "KoboReader.sqlite"
        db = sqlite3.connect(path)
        try:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE content(ContentID, Title, Attribution, ContentType);
                INSERT INTO content VALUES ('vol1', 'Dune', 'Frank Herbert', 6);
                CREATE TABLE Bookmark(VolumeID, Text, Annotation);
                INSERT INTO Bookmark VALUES('vol1', 'Los ojos azules', 'Apunte');
            """)
        finally:
            db.close()
        snapshot = path.read_bytes()
        self.assertEqual(snapshot[18:20], b"\x02\x02")
        api = "account/import-annotations?source=kobo"
        incomplete = io.BytesIO()
        with zipfile.ZipFile(incomplete, "w") as archive:
            archive.writestr(path.name, snapshot)
            archive.writestr(path.name + "-wal", b"x" * 100)
        self.call(api, incomplete.getvalue(), status=400)
        self.assertEqual(self.call(api, snapshot)["imported"], 1)
        self.assertEqual(self.call(api, zipped(path.name, snapshot))["duplicates"], 1)
        self.assertEqual(self.call("highlights?q=azules")["total"], 1)

    def test_unrecognized_annotation_uploads_are_safe(self):
        self.import_csv()
        for source, data in [("kobo", b"SQLite format 3\0bad"), ("goodreads", b'{"notes":42}'),
                             ("gpb", b"PKbroken"), ("gpb", zipped("private.txt", "unrelated")),
                             ("kindle", b""), ("ebook", b"wrong\nformat"), ("other", b"malformed")]:
            with self.subTest(source=source):
                self.call("account/import-annotations?source=" + source, data, status=400)
        self.assertEqual(self.call("highlights")["total"], 0)
        self.assertEqual(self.call("progress")["total"], 0)

    def test_discovery_cold_start_own_queue_and_idempotent_save(self):
        self.assertFalse(self.call("recommendations?scope=to-read")["items"])
        general = self.call("recommendations?scope=general&limit=10")
        self.assertGreaterEqual(general["catalog_total"], 28000)
        self.assertEqual(len(general["items"]), 10)
        self.assertGreater(len({b["author"] for b in general["items"]}), 6)
        self.import_csv()
        self.assertEqual([b["id"] for b in self.call("recommendations")["items"]], ["goodreads:102"])
        matches = self.call("recommendations?scope=general&q=dune")
        self.assertNotIn(("Dune", "Frank Herbert"), [(b["title"], b["author"]) for b in matches["items"]])
        self.assertTrue(any(b["title"] == "Dune" and b["graphic_novel"] for b in matches["items"]))
        recs = self.call("recommendations?scope=general&limit=15")
        self.assertTrue(recs["personalized"])
        self.assertNotIn("Dune", [b["title"] for b in recs["items"]])
        self.assertTrue(all(b["is_external"] for b in recs["items"]))
        self.assertTrue(any(b["reasons"] for b in recs["items"]))
        book = recs["items"][0]
        doc = {"catalog_id": book["id"]}
        self.call("bookdive/add-to-tbr", doc, status=201)
        self.assertTrue(self.call("bookdive/add-to-tbr", doc)["already_in_library"])
        self.assertNotIn(book["id"], {b["id"] for b in self.call("recommendations?scope=general")["items"]})
        self.assertEqual(self.call("recommendations?scope=to-read")["total_candidates"], 2)

    def test_import_of_original_title_matches_translated_bookdive_book(self):
        suggestions = self.call("recommendations?scope=general&q=the+hobbit")
        hobbit = next(b for b in suggestions["items"] if b["author"] == "J.R.R. Tolkien" and not b["graphic_novel"])
        saved = self.call("bookdive/add-to-tbr", {"catalog_id": hobbit["id"]}, status=201)["book"]
        result = self.import_csv("Title,Author,Exclusive Shelf,Date Read,Book Id\n"
                                 "The Hobbit,J.R.R. Tolkien,read,2024/11/19,990000099")
        self.assertEqual((result["imported"], result["updated"]), (0, 1))
        after = self.call("library")
        self.assertEqual(len(after["books"]), 1)
        self.assertEqual(after["books"][0]["id"], saved["id"])
        self.assertEqual(after["books"][0]["shelf"], "read")
        self.assertEqual(after["analytics"]["wrapped"]["years"], ["2024"])

    def test_undated_manual_reads_and_validation(self):
        created = self.call("books", {"title": "Sin calendario", "author": "Alex", "shelf": "read"}, status=201)
        self.assertFalse(created["date_read"])
        self.assertEqual(self.call("library")["analytics"]["wrapped"]["undated"], 1)
        book = "books/" + created["id"]
        for invalid in ({"date_read": "2023-02-29"}, {"decimal_rating": "nan"}, {"pages": -23}, {"pages": "abc"}):
            self.call(book, invalid, method="PATCH", status=400)
        self.call(book, {"date_read": "2024-02-29", "decimal_rating": 4.5}, method="PATCH")
        self.assertEqual(self.call("library")["analytics"]["wrapped"]["years"], ["2024"])


class TestDeviceSync(HttpTest):
    def setUp(self):
        self.device_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.device_tmp.cleanup)
        self.start(env={"BIBLIOTECA_DEVICE_ROOTS": self.device_tmp.name})
        setup_owner(self.owner, self.base)
        self.call("account/import-goodreads", {"csv_text": GOODREADS})

    def test_sync_kobo_wal_and_kindle_clippings(self):
        root = Path(self.device_tmp.name)
        kobo_root = root / "KOBOeReader"
        (kobo_root / ".kobo").mkdir(parents=True)
        db_path = kobo_root / ".kobo" / "KoboReader.sqlite"
        db = sqlite3.connect(db_path)
        try:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                PRAGMA wal_autocheckpoint=0;
                CREATE TABLE content(ContentID TEXT, Title TEXT, Attribution TEXT, ContentType INTEGER,
                    ReadStatus INTEGER, ___PercentRead REAL, TimeSpentReading INTEGER, DateLastRead TEXT,
                    WordCount INTEGER, ISBN TEXT, Publisher TEXT, Description TEXT, Language TEXT);
                INSERT INTO content VALUES('cid-dune', 'Dune', 'Frank Herbert', 6, 2, 100.0, 36000,
                    '2026-12-10T21:30:00Z', 100000, '9780441013593', '', '', 'es');
                INSERT INTO content VALUES('cid-faro', 'El último faro', 'Mar Ruiz', 6, 2, 100.0, 1800,
                    '2026-12-12T08:00:00Z', 50000, '', '', '', 'es');
                CREATE TABLE Bookmark(BookmarkID TEXT, VolumeID TEXT, ContentID TEXT, Text TEXT, Annotation TEXT,
                    DateCreated TEXT, DateModified TEXT, ChapterProgress REAL, Color INTEGER, Type TEXT, Hidden INTEGER);
                INSERT INTO Bookmark VALUES('bm-1', 'cid-dune', 'cid-dune', 'Las arenas', 'Nota Kobo',
                    '2026-12-09T10:00:00Z', '2026-12-09T10:00:00Z', 0.5, 1, 'highlight', 0);
                INSERT INTO Bookmark VALUES('bm-hidden', 'cid-dune', 'cid-dune', 'Oculta', '',
                    '2026-12-09T10:00:00Z', '2026-12-09T10:00:00Z', 0.5, 0, 'highlight', 1);
                CREATE TABLE Event(ContentID TEXT, FirstOccurrence TEXT);
                INSERT INTO Event VALUES('cid-dune', '2026-12-01T20:00:00Z');
            """)
            db.commit()
            self.assertTrue(Path(str(db_path) + "-wal").exists())

            docs = root / "Kindle" / "documents"
            docs.mkdir(parents=True)
            (docs / "My Clippings.txt").write_text(
                "Dune (Herbert, Frank)\n- Tu subrayado en la página 57 | 2026-12-01\n\nCita Kindle\n==========\n"
                "Dune (Herbert, Frank)\n- Tu nota en la página 58 | 2026-12-02\n\nApunte Kindle\n==========\n",
                encoding="utf-8",
            )

            first = self.call("account/sync-devices", {})
            by_label = {d["label"]: d for d in first["devices"]}
            self.assertEqual(set(by_label), {"Kobo", "Kindle"})
            self.assertEqual((by_label["Kobo"]["imported"], by_label["Kobo"]["progress"]), (1, 2))
            self.assertEqual((by_label["Kindle"]["imported"], by_label["Kindle"]["progress"]), (2, 0))
            self.assertEqual((first["imported"], first["progress"], first["books"]), (3, 2, 2))
            for device in first["devices"]:
                self.assertNotIn("error", device)
                self.assertNotIn("db_path", device)
                self.assertNotIn("clippings_path", device)

            dune = self.call("books/goodreads:101")
            self.assertEqual((dune["kobo_percent_read"], dune["reading_seconds"]), (100, 36000))
            self.assertEqual(dune["date_started"], "2026-12-01")
            self.assertEqual(dune["pages_per_hour"], 60.0)
            self.assertEqual((dune["highlight_count"], dune["progress_count"]), (3, 1))
            self.assertIn("kobo", dune["sources"])
            quotes = {h["quote"]: h for h in dune["highlights"]}
            self.assertEqual(quotes["Las arenas"]["note"], "Nota Kobo")
            self.assertIn("Cita Kindle", quotes)
            self.assertEqual(quotes["[Apunte personal]"]["note"], "Apunte Kindle")
            progress = dune["progress_updates"][0]
            self.assertEqual((progress["source"], progress["percent"], progress["page"]), ("kobo", 100, 600))
            self.assertEqual(progress["created_at"], "2026-12-10T21:30:00")

            faro = self.call("books/goodreads:102")
            self.assertEqual((faro["shelf"], faro["date_read"], faro["kobo_percent_read"]),
                             ("read", "2026-12-12", 100))
            edits = json.loads((self.server.path / "manual_edits.json").read_text())
            self.assertEqual(len(edits["manual_progress"]), 2)

            second = self.call("account/sync-devices", {})
            self.assertEqual((second["imported"], second["duplicates"], second["progress"]), (0, 3, 0))
            self.assertEqual(json.loads((self.server.path / "manual_edits.json").read_text())["manual_progress"], edits["manual_progress"])
            self.assertEqual(self.call("highlights?q=arenas")["total"], 1)
        finally:
            db.close()

    def test_sync_devices_requires_write_and_same_origin(self):
        self.call("account/sync-devices", {}, headers={"Origin": "https://otro.invalid"}, status=403)
        self.call("account/sync-devices", {}, who=session(), status=403)
        reader = session()
        code = self.call("admin/invitations", {}, status=201)["invitation"]["code"]
        self.call("auth/register", dict(READER, code=code), status=201, who=reader)
        result = self.call("account/sync-devices", {}, who=reader)
        self.assertEqual(result["devices"], [])
        self.assertEqual(self.call("library", who=reader)["books"], [])
        self.assertEqual(len(self.call("library")["books"]), 5)


class TestDeviceSyncEmpty(HttpTest):
    def test_no_devices_and_symlinks_are_ignored(self):
        roots = tempfile.TemporaryDirectory()
        self.addCleanup(roots.cleanup)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        self.start(env={"BIBLIOTECA_DEVICE_ROOTS": roots.name})
        setup_owner(self.owner, self.base)
        self.call("account/import-goodreads", {"csv_text": GOODREADS})
        device = Path(outside.name) / "Kobo"
        (device / ".kobo").mkdir(parents=True)
        (device / ".kobo" / "KoboReader.sqlite").write_bytes(b"SQLite format 3\0" + b"0" * 100)
        Path(roots.name, "Kobo").symlink_to(device, target_is_directory=True)
        result = self.call("account/sync-devices", {})
        self.assertEqual(result["devices"], [])
        self.assertEqual((result["imported"], result["progress"]), (0, 0))
        self.assertIn("No se encontró", result["message"])


if __name__ == "__main__":
    unittest.main()
