import json
from http_fixture import TestServer, session, setup_owner
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "pipeline"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "app"))

import analytics_engine  # noqa: E402
import build_outputs  # noqa: E402
import match_books  # noqa: E402
import quote_context  # noqa: E402
import recommender  # noqa: E402
import utils  # noqa: E402
import zlibrary_client  # noqa: E402


class TestUtilsAndConfig(unittest.TestCase):
    def test_atomic_save_json_concurrent(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "state.json")
            errors = []

            def worker(idx):
                try:
                    for i in range(15):
                        utils.save_json(p, {"worker": idx, "iter": i, "items": list(range(20))})
                        loaded = utils.load_json(p, {})
                        assert "worker" in loaded and isinstance(loaded["items"], list)
                except Exception as e:
                    errors.append(e)

            threads = [threading.Thread(target=worker, args=(k,)) for k in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])

    def test_taxonomy_single_source_of_truth(self):
        genres = utils.get_macro_genres()
        nf = utils.get_nonfiction_genres()
        self.assertIn("Ciencia Ficción", genres)
        self.assertIn("Filosofía", nf)
        self.assertNotIn("Ciencia Ficción", nf)

    def test_parse_human_date(self):
        self.assertEqual(utils.parse_human_date("15 de marzo de 2025"), "2025-03-15")
        self.assertEqual(utils.parse_human_date("March 5, 2024"), "2024-03-05")
        self.assertEqual(utils.parse_human_date("2026-01-09T14:30:00"), "2026-01-09T14:30:00")

    def test_resolve_lecturas_dir_precedence_and_cross_platform(self):
        orig_cfg = utils.CONFIG_DIR
        orig_env = os.environ.get("BIBLIOTECA_LECTURAS_DIR")
        try:
            with tempfile.TemporaryDirectory() as td:
                utils.CONFIG_DIR = td
                os.environ.pop("BIBLIOTECA_LECTURAS_DIR", None)
                # Default falls back to parent of APP_ROOT
                self.assertEqual(utils.resolve_lecturas_dir(), os.path.dirname(utils.APP_ROOT))

                # secrets.json lecturas_dir takes precedence over fallback
                with open(os.path.join(td, "secrets.json"), "w", encoding="utf-8") as f:
                    json.dump({"lecturas_dir": td}, f)
                self.assertEqual(utils.resolve_lecturas_dir(), td)

                # Env var overrides secrets.json
                os.environ["BIBLIOTECA_LECTURAS_DIR"] = os.path.join(td, "custom")
                self.assertEqual(utils.resolve_lecturas_dir(), os.path.join(td, "custom"))

                # Windows drive path translates to /mnt/<drive>/... on WSL/Linux when mounted
                if os.name != "nt" and os.path.isdir("/mnt/c"):
                    self.assertEqual(
                        utils._normalize_cross_platform_path(r"C:\Users\Mario\Lecturas"),
                        "/mnt/c/Users/Mario/Lecturas",
                    )
        finally:
            utils.CONFIG_DIR = orig_cfg
            if orig_env is None:
                os.environ.pop("BIBLIOTECA_LECTURAS_DIR", None)
            else:
                os.environ["BIBLIOTECA_LECTURAS_DIR"] = orig_env


class TestAcceptsGzip(unittest.TestCase):
    def test_q_values(self):
        from server import accepts_gzip
        cases = {
            "": False,
            "gzip": True,
            "GZIP": True,
            "deflate, gzip;q=0.5": True,
            "gzip;q=0": False,
            "gzip; q=0.0, identity": False,
            "gzip;q=0.000": False,
            "*": True,
            "*;q=0": False,
            "gzip;q=0, *": False,
            "br, *;q=0.1": True,
            "x-gzip": True,
            "gzip;q=abc": False,
            "deflate, br": False,
        }
        for header, expected in cases.items():
            with self.subTest(header=header):
                self.assertEqual(accepts_gzip(header), expected)


class TestMatchBooks(unittest.TestCase):
    def test_find_matching_book_priority_and_fuzzy(self):
        books = [
            {
                "id": "gr:1",
                "goodreads_id": "101",
                "title": "El archivo de las tormentas: El camino de los reyes",
                "author": "Brandon Sanderson",
                "isbn": "0765326353",
                "isbn13": "9780765326355",
                "shelf": "read",
                "highlights": [],
            },
            {
                "id": "gr:2",
                "goodreads_id": "202",
                "title": "Dune",
                "author": "Frank Herbert",
                "isbn": "",
                "isbn13": "",
                "shelf": "read",
                "highlights": [],
            },
        ]
        aliases = {"the way of kings": "el camino de los reyes"}
        # Exact Goodreads ID
        self.assertEqual(match_books._find_matching_book("Other", "Other", "", "101", books, aliases)["id"], "gr:1")
        # Exact ISBN13
        self.assertEqual(match_books._find_matching_book("Other", "Other", "9780765326355", None, books, aliases)["id"], "gr:1")
        # Alias + author containment
        self.assertEqual(match_books._find_matching_book("The Way of Kings", "Sanderson, Brandon", "", None, books, aliases)["id"], "gr:1")
        # Non-match
        self.assertIsNone(match_books._find_matching_book("Unrelated Title XYZ", "Unknown Author", "", None, books, aliases))

    def test_merge_highlights_dedup_and_page_estimation(self):
        book = {"id": "gr:1", "pages": 400, "highlights": []}
        hls = [
            {"id": "h1", "source": "kobo", "quote": "Viaje antes que destino.", "book_progress": 0.25, "page_number": None},
            {"id": "h2", "source": "kobo", "quote": "Viaje antes que destino!", "book_progress": 0.25, "page_number": None},
            {"id": "h3", "source": "gpb", "quote": "Vida antes que muerte.", "book_progress": None, "page_number": 200},
        ]
        match_books._merge_highlights(book, hls)
        self.assertEqual(len(book["highlights"]), 2)
        self.assertEqual(book["highlights"][0]["page_number"], 100)
        self.assertEqual(book["highlights"][0]["page_is_estimated"], 1)
        self.assertEqual(book["highlights"][1]["book_progress"], 0.5)


class TestAnalyticsEngine(unittest.TestCase):
    def test_series_bilingual_unification_from_config(self):
        books = [
            {"id": "1", "title": "The Way of Kings (The Stormlight Archive, #1)", "author": "Brandon Sanderson", "shelf": "read", "decimal_rating": 5.0},
            {"id": "2", "title": "Palabras radiantes (El archivo de las tormentas, #2)", "author": "Brandon Sanderson", "shelf": "to-read", "decimal_rating": None},
        ]
        series = analytics_engine.compute_series(books)
        self.assertEqual(len(series), 1)
        self.assertEqual(series[0]["name"], "El archivo de las tormentas")
        self.assertEqual(series[0]["read"], 1)
        self.assertEqual(series[0]["total"], 2)
        self.assertEqual(series[0]["next_unread"]["id"], "2")

    def test_series_from_hardcover_single_book(self):
        books = [
            {"id": "1", "title": "Aniquilación", "author": "Jeff VanderMeer", "shelf": "read", "decimal_rating": 3.5,
             "series_name": "Southern Reach", "series_position": 1.0, "series_total": 4,
             "series_catalog": {"1": "Annihilation", "2": "Authority", "3": "Acceptance", "4": "Absolution"}},
            {"id": "2", "title": "The Shining", "author": "Stephen King", "shelf": "to-read",
             "series_name": "The Shining", "series_position": 1.0, "series_total": 2, "series_catalog": {}},
        ]
        series = analytics_engine.compute_series(books)
        self.assertEqual([s["name"] for s in series], ["Southern Reach"])
        s = series[0]
        self.assertEqual((s["read"], s["total"], s["in_library"]), (1, 4, 1))
        self.assertIsNone(s["next_unread"])
        self.assertEqual((s["next_missing"], s["next_missing_title"]), (2, "Authority"))

    def test_series_hardcover_name_unified_with_title_alias(self):
        books = [
            {"id": "1", "title": "El imperio final (Mistborn, #1)", "author": "Brandon Sanderson", "shelf": "read",
             "series_name": "The Mistborn Saga", "series_position": 1.0, "series_total": 3},
            {"id": "2", "title": "El pozo de la ascensión", "author": "Brandon Sanderson", "shelf": "to-read",
             "series_name": "The Mistborn Saga", "series_position": 2.0, "series_total": 3},
        ]
        series = analytics_engine.compute_series(books)
        self.assertEqual(len(series), 1)
        self.assertEqual(series[0]["name"], "Nacidos de la bruma")
        self.assertEqual(series[0]["total"], 3)

    def test_calendar_wrapped_and_gantt(self):
        books = [
            {
                "id": "b1", "title": "Libro A", "author": "Autor A", "shelf": "read",
                "date_started": "2025-02-01", "date_read": "2025-02-10",
                "pages": 320, "decimal_rating": 4.5, "primary_genre": "Ciencia Ficción",
                "highlight_count": 2, "reading_seconds": 36000, "platform": "Kobo", "hc_moods": ["reflective"],
            },
            {
                "id": "b2", "title": "Libro B", "author": "Autor B", "shelf": "read",
                "date_started": "2025-02-05", "date_read": "2025-02-08",
                "pages": 180, "decimal_rating": 3.0, "primary_genre": "Filosofía",
                "highlight_count": 0, "reading_seconds": 0, "platform": "Físico", "hc_moods": [],
            },
        ]
        hls = [
            {"id": "h1", "book_id": "b1", "created_at": "2025-02-02T22:10:00"},
            {"id": "h2", "book_id": "b1", "created_at": "2025-02-03T22:15:00"},
        ]
        progs = [{"id": "p1", "book_id": "b1", "created_at": "2025-02-04T20:00:00"}]

        cal = analytics_engine.compute_activity_calendar(books, hls, progs)
        self.assertIn("2025", cal["by_year"])
        self.assertGreaterEqual(cal["by_year"]["2025"]["longest_streak"], 3)

        timeline = analytics_engine.compute_monthly_timeline(books)
        self.assertEqual(timeline["years"], ["2025"])
        yr25 = timeline["by_year"]["2025"]
        self.assertEqual(yr25["total_books"], 2)
        self.assertEqual(yr25["total_pages"], 500)
        self.assertEqual(yr25["active_months"], 1)
        self.assertEqual(len(yr25["months"]), 12)
        self.assertEqual(yr25["best_month"]["month"], 2)
        feb = yr25["months"][1]
        self.assertEqual(feb["books_count"], 2)
        self.assertEqual([b["id"] for b in feb["books"]], ["b2", "b1"])
        self.assertEqual(feb["avg_rating"], 3.75)

        wrapped = analytics_engine.compute_wrapped(books, hls)
        self.assertEqual(wrapped["by_year"]["2025"]["books_count"], 2)
        self.assertEqual(wrapped["by_year"]["2025"]["longest_book"]["id"], "b1")
        self.assertEqual(wrapped["by_year"]["2025"]["shortest_book"]["id"], "b2")

        gantt = analytics_engine.compute_gantt_reads(books)
        self.assertEqual(len(gantt), 2)
        self.assertEqual(gantt[0]["duration_days"], 10)


class TestBuildOutputsSqlite(unittest.TestCase):
    def test_build_sqlite_with_app_meta_and_last_reviewed(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = os.path.join(td, "test.db")
            books = [
                {
                    "id": "manual:abc",
                    "title": "Libro Prueba",
                    "author": "Autor Prueba",
                    "shelf": "read",
                    "pages": 250,
                    "primary_genre": "Filosofía",
                    "is_fiction": 0,
                    "highlights": [
                        {
                            "id": "hl:1",
                            "source": "manual",
                            "quote": "Pienso, luego existo.",
                            "note": "Nota cartesiana",
                            "color": "yellow",
                            "color_hex": "#fde096",
                            "last_reviewed_at": "2026-01-10T10:00:00",
                        }
                    ],
                    "progress_updates": [],
                }
            ]
            meta = {"goodreads_source": "test.csv", "ratings_stats": {"hc_username": "tester"}}
            build_outputs.build_sqlite(books, db_path=db_path, meta=meta)

            conn = sqlite3.connect(db_path)
            row = conn.execute("SELECT value FROM app_meta WHERE key = 'pipeline_meta'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(json.loads(row[0])["ratings_stats"]["hc_username"], "tester")
            hrow = conn.execute("SELECT last_reviewed_at FROM highlights WHERE id = 'hl:1'").fetchone()
            self.assertEqual(hrow[0], "2026-01-10T10:00:00")
            fts_cnt = conn.execute("SELECT COUNT(*) FROM highlights_fts WHERE highlights_fts MATCH '\"cartesiana\"'").fetchone()[0]
            self.assertEqual(fts_cnt, 1)
            conn.close()

    def test_ensure_db_schema_avoids_wal_and_converts_wal_to_delete(self):
        import server

        with tempfile.TemporaryDirectory() as td:
            db_path = os.path.join(td, "wal_test.db")
            build_outputs.build_sqlite([], db_path=db_path, meta={})
            conn = sqlite3.connect(db_path)
            conn.execute("PRAGMA journal_mode=WAL")
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")

            orig_db_path = server.DB_PATH
            orig_ready = server._db_schema_ready_mtime
            try:
                server.DB_PATH = db_path
                server._db_schema_ready_mtime = {}
                server._ensure_db_schema(conn)
                mode = conn.execute("PRAGMA journal_mode").fetchone()[0].lower()
                self.assertEqual(mode, "delete")
            finally:
                server.DB_PATH = orig_db_path
                server._db_schema_ready_mtime = orig_ready
                conn.close()

            self.assertFalse(os.path.exists(db_path + "-wal"))
            self.assertFalse(os.path.exists(db_path + "-shm"))
            with open(db_path, "rb") as f:
                hdr = f.read(20)
            self.assertEqual((hdr[18], hdr[19]), (1, 1))


class TestNewApiEndpoints(unittest.TestCase):
    def setUp(self):
        server = TestServer()
        self.addCleanup(server.close)
        self.base = server.base
        self.opener = session()
        setup_owner(self.opener, self.base)
        self._req("POST", "/api/account/import-goodreads", {
            "csv_text": "Book Id,Title,Author,Exclusive Shelf\n234225,Dune,Frank Herbert,to-read\n",
        })

    def _req(self, method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        with self.opener.open(req, timeout=15) as r:
            return r.status, r.headers, r.read().decode("utf-8", errors="replace")

    def test_pwa_and_offline_vendor_assets(self):
        st, _, raw = self._req("GET", "/manifest.json")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["name"], "Librotheca")

        st, hdrs, _ = self._req("GET", "/sw.js")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("Service-Worker-Allowed"), "/")

        st, _, _ = self._req("GET", "/static/vendor/chart.umd.min.js")
        self.assertEqual(st, 200)

    def test_full_manual_crud_and_goals_lifecycle(self):
        # 1. /api/library exposes taxonomy and reading_goals
        st, _, raw = self._req("GET", "/api/library")
        self.assertEqual(st, 200)
        lib = json.loads(raw)
        self.assertIn("taxonomy", lib)
        self.assertIn("Ciencia Ficción", lib["taxonomy"]["genres"])
        self.assertIn("reading_goals", lib)

        # 2. Save & clear reading goal
        st, _, raw = self._req("POST", "/api/goals", {"year": "2026", "target": 40})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["reading_goals"]["2026"], 40)
        st, _, raw = self._req("POST", "/api/goals", {"year": "2026", "target": 0})
        self.assertNotIn("2026", json.loads(raw)["reading_goals"])

        # 3. Create manual book
        st, _, raw = self._req("POST", "/api/books", {
            "title": "Libro Temporal UnitTest",
            "author": "Autor Test",
            "shelf": "currently-reading",
            "platform": "Físico",
            "primary_genre": "Filosofía",
            "pages": 300,
        })
        self.assertEqual(st, 201)
        book = json.loads(raw)
        bid = book["id"]
        self.assertTrue(bid.startswith("manual:"))
        self.assertEqual(book["is_fiction"], 0)

        try:
            # 4. Update book (shelf, date_started, custom_shelves, private_notes)
            st, _, raw = self._req("PATCH", f"/api/books/{urllib.parse.quote(bid)}", {
                "shelf": "read",
                "date_started": "2026-01-01",
                "date_read": "2026-01-15",
                "custom_shelves": "ensayo, favoritos",
                "private_notes": "Nota privada secreta",
            })
            self.assertEqual(st, 200)
            upd = json.loads(raw)
            self.assertEqual(upd["shelf"], "read")
            self.assertEqual(upd["custom_shelves"], ["ensayo", "favoritos"])
            self.assertEqual(upd["private_notes"], "Nota privada secreta")

            # 5. Add reading diary progress update
            st, _, raw = self._req("POST", f"/api/books/{urllib.parse.quote(bid)}/progress", {
                "page": 150,
                "note_text": "Mitad del libro, muy interesante",
            })
            self.assertEqual(st, 201)
            prog = json.loads(raw)
            self.assertEqual(prog["percent"], 50)

            # 6. Create manual highlight, edit it, and mark reviewed
            st, _, raw = self._req("POST", f"/api/books/{urllib.parse.quote(bid)}/highlights", {
                "quote": "Cita original de prueba unitaria",
                "note": "Nota inicial",
                "page_number": 75,
                "color": "yellow",
            })
            self.assertEqual(st, 201)
            hl = json.loads(raw)
            hl_id = hl["id"]

            st, _, raw = self._req("PATCH", f"/api/highlights/{urllib.parse.quote(hl_id)}", {
                "quote": "Cita editada con palabra clave xqzk99",
                "note": "Nota actualizada",
                "color": "blue",
            })
            self.assertEqual(st, 200)
            edited = json.loads(raw)
            self.assertEqual(edited["color"], "blue")
            self.assertIn("xqzk99", edited["quote"])

            # Verify FTS5 returns exact 1 hit without duplicates
            st, _, raw = self._req("GET", "/api/highlights?q=xqzk99")
            self.assertEqual(json.loads(raw)["total"], 1)

            # Mark reviewed
            st, _, raw = self._req("PATCH", f"/api/highlights/{urllib.parse.quote(hl_id)}/meta", {"reviewed": True})
            self.assertEqual(st, 200)
            self.assertTrue(bool(json.loads(raw)["last_reviewed_at"]))
        finally:
            # 7. Delete temporary manual book
            st, _, raw = self._req("DELETE", f"/api/books/{urllib.parse.quote(bid)}")
            self.assertEqual(st, 200)

    def test_recommendations_endpoint(self):
        st, _, raw = self._req("GET", "/api/recommendations?mode=balanced&limit=10")
        self.assertEqual(st, 200)
        rec = json.loads(raw)
        self.assertEqual(rec["mode"], "balanced")
        self.assertIn("profile", rec)
        self.assertIn("items", rec)
        self.assertGreaterEqual(rec["total_tbr"], 1)
        if rec["items"]:
            top = rec["items"][0]
            self.assertIn("score", top)
            self.assertIn("breakdown", top)
            self.assertIn("reasons", top)
            # Exclude top item and verify it disappears
            st2, _, raw2 = self._req(
                "GET",
                f"/api/recommendations?mode=balanced&exclude={urllib.parse.quote(top['id'])}",
            )
            self.assertEqual(st2, 200)
            rec2 = json.loads(raw2)
            ids2 = [it["id"] for it in rec2["items"]]
            self.assertNotIn(top["id"], ids2)


class TestRecommenderEngine(unittest.TestCase):
    def _sample_library(self):
        return [
            # Explicit Goodreads favorites
            {
                "id": "r1", "title": "Solaris", "author": "Stanislaw Lem", "shelf": "read",
                "custom_shelves": ["favoritos"], "decimal_rating": 5.0, "primary_genre": "Ciencia Ficción",
                "genres": ["Ciencia Ficción"], "hc_moods": ["mysterious", "reflective", "challenging", "dark"],
                "pages": 220, "language": "es", "is_fiction": 1, "date_read": "2024-06-01", "original_pub_year": 1961,
            },
            {
                "id": "r2", "title": "El jardinero y la muerte", "author": "Georgi Gospodinov", "shelf": "read",
                "custom_shelves": ["favoritos"], "decimal_rating": 5.0, "primary_genre": "Ficción Literaria y Contemporánea",
                "genres": ["Ficción Literaria y Contemporánea"], "hc_moods": ["reflective", "emotional"],
                "pages": 230, "language": "es", "is_fiction": 1, "date_read": "2026-10-20", "original_pub_year": 2024,
            },
            # Old horror reads (creates a drought in Terror)
            {
                "id": "r3", "title": "Horror Old 1", "author": "Autor Horror 1", "shelf": "read",
                "custom_shelves": [], "decimal_rating": 4.5, "primary_genre": "Terror y Horror Cósmico",
                "genres": ["Terror y Horror Cósmico"], "hc_moods": ["dark", "tense"],
                "pages": 320, "language": "es", "is_fiction": 1, "date_read": "2025-01-15", "original_pub_year": 1980,
            },
            {
                "id": "r4", "title": "Horror Old 2", "author": "Autor Horror 2", "shelf": "read",
                "custom_shelves": [], "decimal_rating": 4.2, "primary_genre": "Terror y Horror Cósmico",
                "genres": ["Terror y Horror Cósmico"], "hc_moods": ["dark", "mysterious"],
                "pages": 340, "language": "es", "is_fiction": 1, "date_read": "2025-03-01", "original_pub_year": 1995,
            },
            {
                "id": "r5", "title": "Horror Old 3", "author": "Autor Horror 3", "shelf": "read",
                "custom_shelves": [], "decimal_rating": 4.3, "primary_genre": "Terror y Horror Cósmico",
                "genres": ["Terror y Horror Cósmico"], "hc_moods": ["dark", "challenging"],
                "pages": 360, "language": "es", "is_fiction": 1, "date_read": "2025-04-01", "original_pub_year": 2005,
            },
            # Recent Sci-Fi saturation (4 recent reads)
            {
                "id": "r6", "title": "Hyperion (Hyperion Cantos, #1)", "author": "Dan Simmons", "shelf": "read",
                "custom_shelves": [], "decimal_rating": 4.5, "primary_genre": "Ciencia Ficción",
                "genres": ["Ciencia Ficción"], "hc_moods": ["mysterious", "challenging"],
                "pages": 480, "language": "es", "is_fiction": 1, "date_read": "2026-08-01", "original_pub_year": 1989,
            },
            {
                "id": "r7", "title": "SciFi Recent 2", "author": "Author S2", "shelf": "read",
                "custom_shelves": [], "decimal_rating": 3.5, "primary_genre": "Ciencia Ficción",
                "genres": ["Ciencia Ficción"], "hc_moods": ["tense"],
                "pages": 210, "language": "es", "is_fiction": 1, "date_read": "2026-09-10", "original_pub_year": 2018,
            },
            {
                "id": "r8", "title": "SciFi Recent 3", "author": "Author S3", "shelf": "read",
                "custom_shelves": [], "decimal_rating": 3.5, "primary_genre": "Ciencia Ficción",
                "genres": ["Ciencia Ficción"], "hc_moods": ["adventurous"],
                "pages": 190, "language": "es", "is_fiction": 1, "date_read": "2026-10-05", "original_pub_year": 2020,
            },
            {
                "id": "r9", "title": "SciFi Recent 4", "author": "Author S4", "shelf": "read",
                "custom_shelves": [], "decimal_rating": 3.0, "primary_genre": "Ciencia Ficción",
                "genres": ["Ciencia Ficción"], "hc_moods": ["tense"],
                "pages": 200, "language": "es", "is_fiction": 1, "date_read": "2026-11-10", "original_pub_year": 2021,
            },
            # Low-rated author & DNF author
            {
                "id": "r10", "title": "Flop Book", "author": "Bad Author", "shelf": "read",
                "custom_shelves": [], "decimal_rating": 2.0, "primary_genre": "Fantasía",
                "genres": ["Fantasía"], "hc_moods": ["lighthearted"],
                "pages": 280, "language": "es", "is_fiction": 1, "date_read": "2026-07-01", "original_pub_year": 2020,
            },
            # TBR candidates
            {
                "id": "t_fav_author", "title": "Física de la tristeza", "author": "Georgi Gospodinov", "shelf": "to-read",
                "custom_shelves": [], "primary_genre": "Ficción Literaria y Contemporánea",
                "genres": ["Ficción Literaria y Contemporánea"], "hc_moods": ["reflective", "emotional"],
                "pages": 304, "language": "es", "is_fiction": 1, "date_added": "2025-05-01", "hc_rating": 4.4, "hc_ratings_count": 90,
            },
            {
                "id": "t_drought_horror", "title": "The Shining", "author": "Stephen King", "shelf": "to-read",
                "custom_shelves": [], "primary_genre": "Terror y Horror Cósmico",
                "genres": ["Terror y Horror Cósmico"], "hc_moods": ["dark", "mysterious", "tense", "challenging"],
                "pages": 440, "language": "es", "is_fiction": 1, "date_added": "2023-01-10", "hc_rating": 4.3, "hc_ratings_count": 400,
            },
            {
                "id": "t_series_next", "title": "La caída de Hyperion (Los cantos de Hyperion, #2)", "author": "Dan Simmons", "shelf": "to-read",
                "custom_shelves": [], "primary_genre": "Ciencia Ficción",
                "genres": ["Ciencia Ficción"], "hc_moods": ["mysterious", "challenging", "dark"],
                "pages": 510, "language": "es", "is_fiction": 1, "date_added": "2025-08-01", "hc_rating": 4.35, "hc_ratings_count": 300,
            },
            {
                "id": "t_bad_author", "title": "Another Flop", "author": "Bad Author", "shelf": "to-read",
                "custom_shelves": [], "primary_genre": "Terror y Horror Cósmico",
                "genres": ["Terror y Horror Cósmico"], "hc_moods": ["dark", "mysterious"],
                "pages": 310, "language": "es", "is_fiction": 1, "date_added": "2022-01-01", "hc_rating": 4.5, "hc_ratings_count": 200,
            },
            {
                "id": "t_dup_read", "title": "Solaris", "author": "Stanislaw Lem", "shelf": "to-read",
                "custom_shelves": [], "primary_genre": "Ciencia Ficción",
                "genres": ["Ciencia Ficción"], "hc_moods": ["mysterious", "reflective"],
                "pages": 220, "language": "en", "is_fiction": 1, "date_added": "2025-01-01", "hc_rating": 4.3, "hc_ratings_count": 200,
            },
        ]

    def test_favorites_drought_saturation_dedup_and_antipreference(self):
        from datetime import date
        books = self._sample_library()
        ref = date(2026, 12, 1)

        res = recommender.compute_recommendations(books, mode="balanced", reference_date=ref)
        # Goodreads favoritos shelf detected as source
        self.assertEqual(res["profile"]["favorites_source"], "goodreads_shelf")
        self.assertEqual(res["profile"]["favorites_count"], 2)
        # Duplicate already-read 'Solaris' excluded from TBR candidates
        self.assertEqual(res["excluded_duplicates"], 1)
        ids = [it["id"] for it in res["items"]]
        self.assertNotIn("t_dup_read", ids)
        # Disliked author capped at the bottom despite high external rating & drought genre
        by_id = {it["id"]: it for it in res["items"]}
        self.assertLessEqual(by_id["t_bad_author"]["score"], 42.0)
        self.assertEqual(res["items"][-1]["id"], "t_bad_author")
        # Sci-Fi saturation caution appears on Sci-Fi TBR item, while series continuation is detected
        self.assertTrue(by_id["t_series_next"]["series_info"] is not None)
        self.assertTrue(any("repetido" in c.lower() for c in by_id["t_series_next"]["cautions"]))
        # Change-of-pace mode puts drought Terror book at #1
        res_cp = recommender.compute_recommendations(books, mode="change_pace", reference_date=ref)
        self.assertEqual(res_cp["items"][0]["id"], "t_drought_horror")
        # Favorites DNA mode puts favorite author's unread book at #1
        res_fav = recommender.compute_recommendations(books, mode="favorites", reference_date=ref)
        self.assertEqual(res_fav["items"][0]["id"], "t_fav_author")

    def test_fallback_when_no_favoritos_shelf(self):
        from datetime import date
        books = self._sample_library()
        for b in books:
            b["custom_shelves"] = []
        res = recommender.compute_recommendations(books, mode="balanced", reference_date=date(2026, 12, 1))
        self.assertEqual(res["profile"]["favorites_source"], "top_rated_fallback")
        self.assertGreaterEqual(res["profile"]["favorites_count"], 1)


class TestZLibraryAndContextRefresh(unittest.TestCase):
    @staticmethod
    def _make_valid_epub_bytes(title: str, author: str, paragraphs: list) -> bytes:
        import io
        import zipfile
        buf = io.BytesIO()
        body = "\n".join(f"<p>{p}</p>" for p in paragraphs)
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("mimetype", "application/epub+zip")
            zf.writestr(
                "META-INF/container.xml",
                '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
            )
            zf.writestr(
                "OEBPS/content.opf",
                f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator></metadata>'
                f'<manifest><item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>'
                f'<spine><itemref idref="ch1"/></spine></package>',
            )
            zf.writestr(
                "OEBPS/ch1.xhtml",
                f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><body>{body}</body></html>',
            )
        return buf.getvalue()

    def test_parse_quota_payload_variants(self):
        q1 = zlibrary_client.parse_quota_payload({"user": {"downloads_today": 3, "downloads_limit": 10}})
        self.assertEqual((q1["used"], q1["limit"], q1["remaining"]), (3, 10, 7))

        q2 = zlibrary_client.parse_quota_payload({"user": {"dailyDownloadsCount": 10, "dailyDownloadLimit": 10}})
        self.assertEqual((q2["used"], q2["limit"], q2["remaining"]), (10, 10, 0))

        q3 = zlibrary_client.parse_quota_payload({"downloadsLeft": 4, "downloadsLimit": 10})
        self.assertEqual((q3["used"], q3["limit"], q3["remaining"]), (6, 10, 4))

    def test_search_filters_non_epub_and_ranks(self):
        from unittest import mock

        book = {"id": "gr:99", "title": "La mano izquierda de la oscuridad", "author": "Ursula K. Le Guin", "language": "es"}
        cfg = {
            "domain": "https://z-lib.gd",
            "remix_userid": "123",
            "remix_userkey": "abc",
            "email": "",
            "password": "",
            "user_agent": "ZLibraryAndroid/1.1.9",
            "download_dir": tempfile.gettempdir(),
        }

        def fake_eapi(endpoint, method="GET", form_fields=None, cfg=None):
            if endpoint == "/eapi/book/search":
                return {
                    "success": 1,
                    "books": [
                        {"id": "1", "hash": "h1", "title": "La mano izquierda de la oscuridad", "author": "Le Guin", "extension": "pdf", "language": "spanish", "filesize": 900000},
                        {"id": "2", "hash": "h2", "title": "The Left Hand of Darkness", "author": "Ursula K. Le Guin", "extension": "epub", "language": "english", "filesize": 450000},
                        {"id": "3", "hash": "h3", "title": "La mano izquierda de la oscuridad", "author": "Ursula K. Le Guin", "extension": "epub", "language": "spanish", "filesize": 520000},
                    ],
                }
            if endpoint == "/eapi/user/profile":
                return {"success": 1, "user": {"downloads_today": 2, "downloads_limit": 10}}
            raise AssertionError(f"Unexpected endpoint {endpoint}")

        with mock.patch.object(zlibrary_client, "_eapi_request", side_effect=fake_eapi):
            res = zlibrary_client.search_epubs_for_book(book, cfg=cfg)
        self.assertEqual(len(res["results"]), 2)  # PDF filtered out
        self.assertEqual(res["results"][0]["id"], "3")  # Spanish exact match ranked #1
        self.assertEqual(res["quota"]["remaining"], 8)

    def test_download_validates_quota_ssrf_epub_and_refreshes_context(self):
        import io
        from unittest import mock

        book = {"id": "gr:zlib_test", "title": "Edición Misteriosa", "author": "Autora Ejemplo"}
        epub_bytes = self._make_valid_epub_bytes(
            "Titulo Distinto En OPF",
            "Autora Ejemplo",
            [
                "Primer párrafo de introducción antes de la cita importante.",
                "La luz es la mano izquierda de la oscuridad y la oscuridad es la mano derecha de la luz.",
                "Tercer párrafo posterior para verificar el contexto completo.",
            ],
        )

        with tempfile.TemporaryDirectory() as td:
            dl_dir = os.path.join(td, "ebooks")
            cfg = {
                "domain": "https://z-lib.gd",
                "remix_userid": "123",
                "remix_userkey": "abc",
                "email": "",
                "password": "",
                "user_agent": "ZLibraryAndroid/1.1.9",
                "download_dir": dl_dir,
            }

            # 1. Quota exhausted -> raises ZLibraryQuotaError without requesting file link
            with mock.patch.object(zlibrary_client, "get_quota", return_value={"configured": True, "limit": 10, "used": 10, "remaining": 0}):
                with self.assertRaises(zlibrary_client.ZLibraryQuotaError):
                    zlibrary_client.download_epub_for_book(book, "42", "hash42", cfg=cfg)

            # 2. Private IP downloadLink -> blocked by SSRF guard
            with mock.patch.object(zlibrary_client, "get_quota", return_value={"configured": True, "limit": 10, "used": 1, "remaining": 9}), \
                 mock.patch.object(zlibrary_client, "_eapi_request", return_value={"success": 1, "file": {"allowDownload": True, "downloadLink": "http://127.0.0.1:8080/evil.epub"}}):
                with self.assertRaises(zlibrary_client.ZLibraryError) as cm:
                    zlibrary_client.download_epub_for_book(book, "42", "hash42", cfg=cfg)
                self.assertEqual(cm.exception.code, "blocked_url")

            # 3. Non-EPUB HTML payload -> rejected cleanly with no leftover files
            class FakeResp(io.BytesIO):
                def __enter__(self): return self
                def __exit__(self, *a): self.close()

            with mock.patch.object(zlibrary_client, "get_quota", return_value={"configured": True, "limit": 10, "used": 1, "remaining": 9}), \
                 mock.patch.object(zlibrary_client, "_eapi_request", return_value={"success": 1, "file": {"allowDownload": True, "downloadLink": "https://cdn.example.org/book.epub"}}), \
                 mock.patch.object(urllib.request, "urlopen", return_value=FakeResp(b"<html>Cloudflare block</html>")):
                with self.assertRaises(zlibrary_client.ZLibraryError) as cm:
                    zlibrary_client.download_epub_for_book(book, "42", "hash42", cfg=cfg)
                self.assertEqual(cm.exception.code, "invalid_epub")
            self.assertEqual([f for f in os.listdir(dl_dir) if not f.startswith(".")], [])

            # 4. Valid EPUB download -> saves + writes manifest -> quote_context finds passage immediately!
            orig_env_dl = os.environ.get("BIBLIOTECA_ZLIB_DOWNLOAD_DIR")
            os.environ["BIBLIOTECA_ZLIB_DOWNLOAD_DIR"] = dl_dir
            try:
                quote_context.invalidate_catalog_cache()
                with mock.patch.object(zlibrary_client, "get_quota", side_effect=[
                    {"configured": True, "limit": 10, "used": 1, "remaining": 9},
                    {"configured": True, "limit": 10, "used": 2, "remaining": 8},
                ]), \
                     mock.patch.object(zlibrary_client, "_eapi_request", return_value={"success": 1, "file": {"allowDownload": True, "downloadLink": "https://cdn.example.org/book.epub"}}), \
                     mock.patch.object(urllib.request, "urlopen", return_value=FakeResp(epub_bytes)):
                    dl = zlibrary_client.download_epub_for_book(book, "42", "hash42", zl_title="Titulo Distinto", zl_author="Autora Ejemplo", cfg=cfg)

                self.assertTrue(dl["ok"])
                self.assertTrue(os.path.isfile(dl["path"]))
                self.assertEqual(dl["quota_after"]["remaining"], 8)

                quote_context.invalidate_catalog_cache(clear_text_path=dl["path"])
                ctx = quote_context.get_quote_context(
                    book,
                    "La luz es la mano izquierda de la oscuridad",
                    radius=1,
                )
                self.assertTrue(ctx["found"], ctx)
                self.assertEqual(ctx["before"], ["Primer párrafo de introducción antes de la cita importante."])
                self.assertEqual(ctx["after"], ["Tercer párrafo posterior para verificar el contexto completo."])
            finally:
                if orig_env_dl is None:
                    os.environ.pop("BIBLIOTECA_ZLIB_DOWNLOAD_DIR", None)
                else:
                    os.environ["BIBLIOTECA_ZLIB_DOWNLOAD_DIR"] = orig_env_dl
                quote_context.invalidate_catalog_cache()


class TestGoodreadsFetch(unittest.TestCase):
    def test_clean_html_text_and_urls(self):
        import goodreads_fetch

        cleaned = goodreads_fetch.clean_html_text("<p>Primer párrafo &amp; algo.</p><p>Línea 1<br/>Línea 2</p>")
        self.assertEqual(cleaned, "Primer párrafo & algo.\n\nLínea 1\nLínea 2")

        self.assertEqual(
            goodreads_fetch.goodreads_reviews_url({"goodreads_id": "22032324", "title": "Aniquilación", "author": "Jeff Vandermeer"}),
            "https://www.goodreads.com/book/show/22032324#CommunityReviews",
        )
        fallback = goodreads_fetch.goodreads_reviews_url({"goodreads_id": None, "title": "Libro Nuevo (Saga, #1)", "author": "Autora"})
        self.assertTrue(fallback.startswith("https://www.goodreads.com/search?q="))
        self.assertIn("Libro+Nuevo", fallback)
        self.assertNotIn("Saga", fallback)

    def test_parse_goodreads_next_data(self):
        import goodreads_fetch

        sample_next = {
            "props": {
                "pageProps": {
                    "apolloState": {
                        "Book:other": {
                            "webUrl": "https://www.goodreads.com/book/show/999-other",
                            "description": "English edition description.",
                        },
                        "Book:target": {
                            "webUrl": "https://www.goodreads.com/book/show/22032324-aniquilacion",
                            "description": "<p>En un futuro no determinado, el Área X.</p><p>Segundo párrafo.</p>",
                        },
                        "User:1": {"name": "Ana Lectora"},
                        "User:2": {"name": "Carlos Crítico"},
                        "Review:1": {
                            "id": "r1",
                            "creator": {"__ref": "User:1"},
                            "rating": 5,
                            "createdAt": 1700000000000,
                            "likeCount": 42,
                            "spoilerStatus": False,
                            "text": "<b>Brillante</b> atmósfera inquietante de principio a fin.",
                        },
                        "Review:2": {
                            "id": "r2",
                            "creator": {"__ref": "User:2"},
                            "rating": 3,
                            "createdAt": 1705000000000,
                            "likeCount": 120,
                            "spoilerStatus": True,
                            "text": "Contiene detalles del final del Área X.<br>Interesante propuesta.",
                        },
                    }
                }
            }
        }
        html_doc = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(sample_next)}</script></head></html>'
        parsed = goodreads_fetch.parse_goodreads_next_data(html_doc, goodreads_id="22032324")
        self.assertEqual(parsed["synopsis"], "En un futuro no determinado, el Área X.\n\nSegundo párrafo.")
        self.assertEqual(parsed["web_url"], "https://www.goodreads.com/book/show/22032324-aniquilacion")
        self.assertEqual(len(parsed["reviews"]), 2)
        # Sorted by likes descending
        self.assertEqual(parsed["reviews"][0]["author"], "Carlos Crítico")
        self.assertTrue(parsed["reviews"][0]["spoiler"])
        self.assertEqual(parsed["reviews"][0]["likes"], 120)
        self.assertEqual(parsed["reviews"][1]["author"], "Ana Lectora")
        self.assertEqual(parsed["reviews"][1]["rating"], 5)
        self.assertFalse(parsed["reviews"][1]["spoiler"])

    def test_parse_goodreads_rating_from_work_and_jsonld(self):
        import goodreads_fetch

        sample_next = {
            "props": {
                "pageProps": {
                    "apolloState": {
                        "Work:other": {"stats": {"averageRating": 2.5, "ratingsCount": 10}},
                        "Book:other": {
                            "legacyId": "999",
                            "webUrl": "https://www.goodreads.com/book/show/999-other",
                            "work": {"__ref": "Work:other"},
                        },
                        "Work:target": {"stats": {"averageRating": 4.186, "ratingsCount": 21957}},
                        "Book:target": {
                            "legacyId": "22032324",
                            "webUrl": "https://www.goodreads.com/book/show/22032324-aniquilacion",
                            "work": {"__ref": "Work:target"},
                        },
                    }
                }
            }
        }
        html_doc = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(sample_next)}</script></head></html>'
        parsed = goodreads_fetch.parse_goodreads_next_data(html_doc, goodreads_id="22032324")
        self.assertEqual(parsed["average_rating"], 4.19)
        self.assertEqual(parsed["ratings_count"], 21957)

        # Fallback to JSON-LD when __NEXT_DATA__ lacks Work stats
        ld_html = (
            '<html><head><script type="application/ld+json">'
            '{"@type":"Book","aggregateRating":{"ratingValue":3.85,"ratingCount":1234}}'
            '</script></head></html>'
        )
        parsed_ld = goodreads_fetch.parse_goodreads_next_data(ld_html, goodreads_id="22032324")
        self.assertEqual(parsed_ld["average_rating"], 3.85)
        self.assertEqual(parsed_ld["ratings_count"], 1234)

    def test_ingest_goodreads_fallback_average_rating_from_older_csv(self):
        import ingest_goodreads

        with tempfile.TemporaryDirectory() as td:
            old_csv = os.path.join(td, "goodreads_library_export_0126.csv")
            with open(old_csv, "w", encoding="utf-8", newline="") as f:
                f.write(
                    "Book Id,Title,Author,My Rating,Average Rating,Exclusive Shelf\n"
                    "101,Libro Viejo,Autor A,4,4.25,read\n"
                )
            new_csv = os.path.join(td, "goodreads_library_export_1126.csv")
            with open(new_csv, "w", encoding="utf-8", newline="") as f:
                f.write(
                    "Book Id,Title,Author,My Rating,Exclusive Shelf\n"
                    "101,Libro Viejo,Autor A,4,read\n"
                    "202,Libro Nuevo,Autor B,5,read\n"
                )

            books, used_path = ingest_goodreads.ingest_goodreads(td)
            self.assertEqual(os.path.basename(used_path), "goodreads_library_export_1126.csv")
            by_id = {b["goodreads_id"]: b for b in books}
            self.assertEqual(by_id["101"]["average_rating"], 4.25)
            self.assertEqual(by_id["101"]["rating_delta"], -0.25)
            self.assertIsNone(by_id["202"]["average_rating"])


class TestGoodreadsReconciliation(unittest.TestCase):
    def _sample_gr_book(self, **overrides):
        base = {
            "id": "goodreads:9001",
            "goodreads_id": "9001",
            "title": "Dune",
            "author": "Frank Herbert",
            "isbn": "0441172717",
            "isbn13": "9780441172719",
            "shelf": "read",
            "custom_shelves": ["sci-fi"],
            "my_rating": 4,
            "decimal_rating": 4.0,
            "average_rating": 4.25,
            "rating_delta": -0.25,
            "pages": 688,
            "date_read": "2026-12-01",
            "date_added": "2026-11-01",
            "date_started": "",
            "my_review": "Reseña oficial en Goodreads",
            "private_notes": "",
            "synopsis": "",
            "primary_genre": None,
            "genres": [],
            "is_fiction": 1,
            "cover_path": None,
            "sources": ["goodreads"],
            "highlights": [],
            "progress_updates": [],
        }
        base.update(overrides)
        return base

    def test_manual_book_merged_into_goodreads_without_duplicates(self):
        import build_outputs
        from utils import save_json

        with tempfile.TemporaryDirectory() as td:
            man_path = os.path.join(td, "manual_edits.json")
            hl_meta_path = os.path.join(td, "highlight_meta.json")
            save_json(man_path, {
                "manual_books": [{
                    "id": "manual:abc123",
                    "title": "Dune",
                    "author": "Frank Herbert",
                    "shelf": "currently-reading",
                    "private_notes": "Nota privada escrita en la web",
                    "primary_genre": "Ciencia Ficción",
                    "date_started": "2026-11-15",
                    "sources": ["manual"],
                }],
                "book_overrides": {
                    "manual:abc123": {
                        "shelf": "currently-reading",
                        "synopsis": "Sinopsis añadida en web",
                    }
                },
                "book_overrides_meta": {
                    "manual:abc123": {
                        "shelf": {"updated_at": "2026-11-20T10:00:00", "base_value": "to-read", "gr_source": "goodreads_library_export_1126.csv"},
                    }
                },
                "manual_highlights": [{
                    "id": "man_hl:1",
                    "book_id": "manual:abc123",
                    "quote": "El miedo mata la mente.",
                    "note": "Clásico",
                    "page_number": 120,
                    "created_at": "2026-11-18T12:00:00",
                }],
                "manual_progress": [{
                    "id": "man_prog:1",
                    "book_id": "manual:abc123",
                    "source": "manual",
                    "page": 138,
                    "percent": 20,
                    "note_text": "Voy por el 20% y me engancha",
                    "created_at": "2026-11-18T12:05:00",
                }],
            })
            save_json(hl_meta_path, {"favorites": {}, "tags": {}, "last_reviewed": {}})

            old_man, old_hl = build_outputs.MANUAL_EDITS_PATH, build_outputs.HIGHLIGHT_META_PATH
            try:
                build_outputs.MANUAL_EDITS_PATH = man_path
                build_outputs.HIGHLIGHT_META_PATH = hl_meta_path
                report = {}
                books = build_outputs.apply_manual_edits(
                    [self._sample_gr_book()],
                    gr_source="goodreads_library_export_1226.csv",
                    report_out=report,
                )
            finally:
                build_outputs.MANUAL_EDITS_PATH = old_man
                build_outputs.HIGHLIGHT_META_PATH = old_hl

            # Must not duplicate Dune
            self.assertEqual(len(books), 1)
            b = books[0]
            self.assertEqual(b["id"], "goodreads:9001")
            # Goodreads prevails on shelf & date_read
            self.assertEqual(b["shelf"], "read")
            self.assertEqual(b["date_read"], "2026-12-01")
            # Web complementary data, highlight, and 20% progress diary are preserved
            self.assertEqual(b["private_notes"], "Nota privada escrita en la web")
            self.assertEqual(b["primary_genre"], "Ciencia Ficción")
            self.assertEqual(b["synopsis"], "Sinopsis añadida en web")
            self.assertEqual(b["date_started"], "2026-11-15")
            self.assertEqual(len(b["highlights"]), 1)
            self.assertEqual(b["highlights"][0]["book_id"], "goodreads:9001")
            self.assertEqual(len(b["progress_updates"]), 1)
            self.assertEqual(b["progress_updates"][0]["percent"], 20)
            self.assertEqual(b["progress_updates"][0]["book_id"], "goodreads:9001")
            self.assertEqual(len(report["manual_books_merged"]), 1)
            self.assertTrue(any(c["field"] == "shelf" for c in report["gr_prevailed"]))

    def test_goodreads_prevails_on_newer_csv_and_respects_same_csv_and_half_star(self):
        import build_outputs
        from utils import save_json

        with tempfile.TemporaryDirectory() as td:
            man_path = os.path.join(td, "manual_edits.json")
            hl_meta_path = os.path.join(td, "highlight_meta.json")
            save_json(man_path, {
                "book_overrides": {
                    "goodreads:9001": {
                        "shelf": "currently-reading",
                        "decimal_rating": 4.5,
                        "my_review": "Borrador web",
                        "private_notes": "Mis notas privadas",
                    }
                },
                "book_overrides_meta": {
                    "goodreads:9001": {
                        "shelf": {"updated_at": "2026-11-20T10:00:00", "base_value": "to-read", "gr_source": "goodreads_library_export_1126.csv"},
                        "decimal_rating": {"updated_at": "2026-11-20T10:00:00", "base_value": 4.0, "gr_source": "goodreads_library_export_1126.csv"},
                        "my_review": {"updated_at": "2026-11-20T10:00:00", "base_value": "", "gr_source": "goodreads_library_export_1126.csv"},
                        "private_notes": {"updated_at": "2026-11-20T10:00:00", "base_value": "", "gr_source": "goodreads_library_export_1126.csv"},
                    }
                },
                "manual_highlights": [],
                "manual_books": [],
                "manual_progress": [],
            })
            save_json(hl_meta_path, {"favorites": {}, "tags": {}, "last_reviewed": {}})

            old_man, old_hl = build_outputs.MANUAL_EDITS_PATH, build_outputs.HIGHLIGHT_META_PATH
            try:
                build_outputs.MANUAL_EDITS_PATH = man_path
                build_outputs.HIGHLIGHT_META_PATH = hl_meta_path

                # 1. Rebuild against SAME CSV -> temporary web edits still apply
                same_books = build_outputs.apply_manual_edits(
                    [self._sample_gr_book(shelf="to-read")],
                    gr_source="goodreads_library_export_1126.csv",
                )
                self.assertEqual(same_books[0]["shelf"], "currently-reading")
                self.assertEqual(same_books[0]["my_review"], "Borrador web")

                # 2. Newer Goodreads CSV arrives (shelf=read, 4★) -> GR prevails on shelf/review, keeps 4.5 refinement
                rep_new = {}
                new_books = build_outputs.apply_manual_edits(
                    [self._sample_gr_book(shelf="read", my_rating=4, decimal_rating=4.0)],
                    gr_source="goodreads_library_export_1226.csv",
                    report_out=rep_new,
                )
                self.assertEqual(new_books[0]["shelf"], "read")
                self.assertEqual(new_books[0]["my_review"], "Reseña oficial en Goodreads")
                self.assertEqual(new_books[0]["decimal_rating"], 4.5)
                self.assertEqual(new_books[0]["private_notes"], "Mis notas privadas")
                self.assertEqual({c["field"] for c in rep_new["gr_prevailed"]}, {"shelf", "my_review"})

                # 3. Newer Goodreads CSV changes star rating to 3★ -> GR prevails over 4.5 web rating too
                rep_star = {}
                changed_star = build_outputs.apply_manual_edits(
                    [self._sample_gr_book(shelf="read", my_rating=3, decimal_rating=3.0)],
                    gr_source="goodreads_library_export_1226.csv",
                    report_out=rep_star,
                )
                self.assertEqual(changed_star[0]["decimal_rating"], 3.0)
                self.assertIn("decimal_rating", {c["field"] for c in rep_star["gr_prevailed"]})
            finally:
                build_outputs.MANUAL_EDITS_PATH = old_man
                build_outputs.HIGHLIGHT_META_PATH = old_hl

    def test_gpb_active_post_cutoff_and_to_read_mismatch_and_id_alias_migration(self):
        import build_outputs
        from match_books import match_and_merge
        from utils import save_json, stable_id

        gr_books = [
            self._sample_gr_book(
                id="goodreads:555",
                goodreads_id="555",
                title="Philosophical Investigations",
                author="Ludwig Wittgenstein",
                shelf="to-read",
                date_read="",
                my_rating=0,
                decimal_rating=None,
            ),
        ]
        gpb_books = [
            # Matched to Goodreads to-read book
            {
                "title": "Philosophical Investigations",
                "author": "Ludwig Wittgenstein",
                "highlights": [
                    {"id": "gpb_h1", "source": "gpb", "quote": "Meaning is use", "note": "Clave", "page_number": 42, "created_at": "2026-12-03T10:00:00"}
                ],
            },
            # Brand-new active GPB book after cutoff (NOT in Goodreads yet) -> currently-reading
            {
                "title": "Libro Activo en Play Libros",
                "author": "Autor Actual",
                "highlights": [
                    {"id": "gpb_h2", "source": "gpb", "quote": "Primer subrayado", "note": "", "page_number": 15, "created_at": "2026-12-05T18:00:00"}
                ],
            },
            # Historical GPB book before cutoff -> remains read
            {
                "title": "Libro Antiguo de Play Libros",
                "author": "Autor Viejo",
                "highlights": [
                    {"id": "gpb_h3", "source": "gpb", "quote": "Cita de 2018", "note": "", "page_number": 200, "created_at": "2018-05-10T10:00:00"}
                ],
            },
        ]

        books, report = match_and_merge(gr_books, [], gpb_books, [], gr_export_cutoff="2026-11-30")
        by_title = {b["title"]: b for b in books}

        # 1. Goodreads to-read book stays to-read, keeps GPB highlight, flags mismatch
        self.assertEqual(by_title["Philosophical Investigations"]["shelf"], "to-read")
        self.assertEqual(len(by_title["Philosophical Investigations"]["highlights"]), 1)
        self.assertEqual(len(report["gpb_shelf_mismatches"]), 1)
        self.assertEqual(report["gpb_shelf_mismatches"][0]["book_id"], "goodreads:555")

        # 2. Active post-cutoff GPB-only book is currently-reading (not read!)
        self.assertEqual(by_title["Libro Activo en Play Libros"]["shelf"], "currently-reading")
        self.assertEqual(by_title["Libro Activo en Play Libros"]["date_read"], "")
        self.assertEqual(by_title["Libro Activo en Play Libros"]["read_count"], 0)

        # 3. Historical pre-cutoff GPB-only book stays read
        self.assertEqual(by_title["Libro Antiguo de Play Libros"]["shelf"], "read")
        self.assertEqual(by_title["Libro Antiguo de Play Libros"]["date_read"], "2018-05-10")

        # 4. ID alias migrates an old gpb:* override to goodreads:555
        old_gpb_id = stable_id("gpb", "Philosophical Investigations", "Ludwig Wittgenstein")
        self.assertEqual(report["id_aliases"].get(old_gpb_id), "goodreads:555")

        with tempfile.TemporaryDirectory() as td:
            man_path = os.path.join(td, "manual_edits.json")
            hl_meta_path = os.path.join(td, "highlight_meta.json")
            save_json(man_path, {
                "book_overrides": {
                    old_gpb_id: {"primary_genre": "Filosofía", "private_notes": "Apunte heredado de GPB"},
                },
                "manual_highlights": [],
                "manual_books": [],
                "manual_progress": [],
            })
            save_json(hl_meta_path, {"favorites": {}, "tags": {}, "last_reviewed": {}})

            old_man, old_hl = build_outputs.MANUAL_EDITS_PATH, build_outputs.HIGHLIGHT_META_PATH
            try:
                build_outputs.MANUAL_EDITS_PATH = man_path
                build_outputs.HIGHLIGHT_META_PATH = hl_meta_path
                rec = {}
                reconciled = build_outputs.apply_manual_edits(
                    books,
                    gr_source="goodreads_library_export_1226.csv",
                    id_aliases=report["id_aliases"],
                    report_out=rec,
                )
            finally:
                build_outputs.MANUAL_EDITS_PATH = old_man
                build_outputs.HIGHLIGHT_META_PATH = old_hl

            gr_book = next(b for b in reconciled if b["id"] == "goodreads:555")
            self.assertEqual(gr_book["primary_genre"], "Filosofía")
            self.assertEqual(gr_book["private_notes"], "Apunte heredado de GPB")
            self.assertEqual(len(rec["id_aliases_applied"]), 1)


class TestBugFixesAndOptimizations(unittest.TestCase):
    def test_series_ignores_huge_numbers_and_calendar_allows_pre_2020(self):
        from analytics_engine import compute_activity_calendar, compute_series, compute_wrapped
        books = [
            {"id": "b1", "title": "Obra A (Edición 2021)", "author": "Autor", "shelf": "read", "date_read": "2018-04-12"},
            {"id": "b2", "title": "Obra B (Edición 99999999)", "author": "Autor", "shelf": "read", "date_read": "20180415"},
        ]
        # Must not hang/OOM or invent a 99,999,999-volume series
        self.assertEqual(compute_series(books), [])
        cal = compute_activity_calendar(books, [], [])
        self.assertIn("2018", cal["years"])
        self.assertEqual(cal["by_year"]["2018"]["total_finished"], 2)
        wr = compute_wrapped(books, [])
        self.assertIn("2018", wr["years"])
        self.assertEqual(wr["by_year"]["2018"]["months"][3], 2)

    def test_discovery_continuation_handles_novellas(self):
        import discovery
        corpus = {
            "items": [
                {"id": "b1", "in_library": True, "is_external": False, "shelf": "read", "my_rating": 5, "is_favorite": True,
                 "title": "Libro 1", "author": "Autor", "primary_genre": "Fantasía", "series_name": "Saga X", "series_position": 1},
                {"id": "b15", "in_library": True, "is_external": False, "shelf": "read", "my_rating": 4, "is_favorite": False,
                 "title": "Novella 1.5", "author": "Autor", "primary_genre": "Fantasía", "series_name": "Saga X", "series_position": 1.5},
            ],
            "library_items": None,
        }
        signals = discovery.profile_for(corpus)
        cand_next = {"title": "Libro 2", "author": "Autor", "series_name": "Saga X", "series_position": 2}
        prev, gap = discovery._continuation(cand_next, signals)
        self.assertIsNotNone(prev)
        self.assertFalse(gap)

    def test_update_json_concurrent_no_lost_updates(self):
        from utils import load_json, update_json
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "atomic.json")
            errors = []

            def worker(idx):
                try:
                    update_json(p, lambda: {"items": []}, lambda d: d["items"].append(idx))
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(25)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            data = load_json(p, {})
            self.assertEqual(sorted(data["items"]), list(range(25)))

    def test_http_gzip_static_404_patch_sync_and_anki_escape(self):
        import gzip as gzip_mod
        import re as re_mod
        from http_fixture import TestServer, session, setup_owner

        with TestServer() as srv:
            op = session()
            setup_owner(op, srv.base)

            # 1. Missing static file returns 404 (not 403), traversal still returns 403
            for url, expected in [
                (srv.base + "/static/does-not-exist-xyz.js", 404),
                (srv.base + "/static/..%2fserver.py", 403),
            ]:
                try:
                    op.open(url, timeout=10)
                    self.fail(f"Expected HTTP {expected} for {url}")
                except urllib.error.HTTPError as err:
                    self.assertEqual(err.code, expected)

            # 2. Malformed JSON returns 400 cleanly instead of 500
            bad_req = urllib.request.Request(
                srv.base + "/api/goals",
                data=b"{not-json",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                op.open(bad_req, timeout=10)
                self.fail("Expected 400 on malformed JSON")
            except urllib.error.HTTPError as err:
                self.assertEqual(err.code, 400)

            # 3. Create manual book + highlight with HTML tags -> verify PATCH syncs my_rating/genres & Anki escapes HTML
            create_req = urllib.request.Request(
                srv.base + "/api/books",
                data=json.dumps({
                    "title": "Libro <Test>",
                    "author": "Autor & Co",
                    "shelf": "read",
                    "decimal_rating": 4.5,
                    "primary_genre": "Ciencia Ficción",
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with op.open(create_req, timeout=10) as r:
                created = json.loads(r.read().decode("utf-8"))
            bid = created["id"]
            self.assertEqual(created["my_rating"], 4)

            # Clear decimal_rating & change primary_genre -> my_rating becomes 0 and genres updates
            patch_req = urllib.request.Request(
                srv.base + f"/api/books/{urllib.parse.quote(bid)}",
                data=json.dumps({"decimal_rating": None, "primary_genre": "Filosofía"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="PATCH",
            )
            with op.open(patch_req, timeout=10) as r:
                patched = json.loads(r.read().decode("utf-8"))
            self.assertIsNone(patched["decimal_rating"])
            self.assertEqual(patched["my_rating"], 0)
            self.assertEqual(patched["genres"][0], "Filosofía")

            # Add highlight containing HTML and check Anki TSV escapes it
            hl_req = urllib.request.Request(
                srv.base + f"/api/books/{urllib.parse.quote(bid)}/highlights",
                data=json.dumps({"quote": "<script>alert(1)</script>", "note": "<b>nota</b>"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with op.open(hl_req, timeout=10) as r:
                self.assertEqual(r.status, 201)
            with op.open(srv.base + "/api/highlights?format=anki", timeout=10) as r:
                tsv = r.read().decode("utf-8")
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", tsv)
            self.assertNotIn("<script>", tsv)

            # 4. Gzip compression works when Accept-Encoding: gzip is requested
            gz_req = urllib.request.Request(
                srv.base + "/api/library",
                headers={"Accept-Encoding": "gzip"},
            )
            with op.open(gz_req, timeout=10) as r:
                self.assertEqual(r.headers.get("Content-Encoding"), "gzip")
                payload = json.loads(gzip_mod.decompress(r.read()).decode("utf-8"))
                self.assertEqual(len(payload["books"]), 1)
                csp = r.headers.get("Content-Security-Policy") or ""
                self.assertIn("default-src 'self'", csp)
                self.assertIn("frame-ancestors 'none'", csp)

            # 4b. gzip;q=0 means "no gzip"
            no_gz_req = urllib.request.Request(
                srv.base + "/api/library",
                headers={"Accept-Encoding": "gzip;q=0, identity"},
            )
            with op.open(no_gz_req, timeout=10) as r:
                self.assertIsNone(r.headers.get("Content-Encoding"))
                json.loads(r.read().decode("utf-8"))

            # 5. Versioned static URL serves immutable Cache-Control
            with op.open(srv.base + "/", timeout=10) as r:
                html_txt = r.read().decode("utf-8")
            m_css = re_mod.search(r'href="(/static/styles\.css\?v=[^"]+)"', html_txt)
            self.assertIsNotNone(m_css)
            with op.open(srv.base + m_css.group(1), timeout=10) as r:
                self.assertIn("immutable", r.headers.get("Cache-Control", ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
