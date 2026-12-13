import json
from http_fixture import session, setup_owner
from unittest.mock import patch
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "app"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "pipeline"))

import bookdive  # noqa: E402
import build_bookdive_catalog  # noqa: E402
import profile_bookdive_llm  # noqa: E402
import server  # noqa: E402
from users import init_empty_library_db  # noqa: E402


def _sample_library_books():
    return [
        {
            "id": "gr:1",
            "goodreads_id": "1",
            "hc_book_id": 1001,
            "isbn13": "9780765319647",
            "title": "Blindsight",
            "original_title": "Blindsight",
            "author": "Peter Watts",
            "shelf": "read",
            "custom_shelves": ["favoritos"],
            "my_rating": 5,
            "decimal_rating": 5.0,
            "primary_genre": "Ciencia Ficción",
            "genres": ["Ciencia Ficción", "Terror y Horror Cósmico"],
            "is_fiction": 1,
            "hc_moods": ["challenging", "dark", "tense"],
            "synopsis": "Hard science fiction first contact with an alien intelligence in deep space, bleak and philosophical exploration of consciousness.",
            "pages": 384,
            "original_pub_year": 2006,
            "hc_rating": 4.2,
            "hc_ratings_count": 320,
        },
        {
            "id": "gr:2",
            "goodreads_id": "2",
            "hc_book_id": 1002,
            "isbn13": "9780062225672",
            "title": "Guards! Guards!",
            "original_title": "Guards! Guards!",
            "author": "Terry Pratchett",
            "shelf": "to-read",
            "custom_shelves": [],
            "my_rating": 0,
            "decimal_rating": None,
            "primary_genre": "Fantasía",
            "genres": ["Fantasía", "humor", "satire"],
            "is_fiction": 1,
            "hc_moods": ["funny", "lighthearted", "adventurous"],
            "synopsis": "A hilarious comedic fantasy satire about the city watch, dragons, and witty political parody.",
            "pages": 376,
            "original_pub_year": 1989,
            "hc_rating": 4.4,
            "hc_ratings_count": 4800,
        },
        {
            "id": "gr:3",
            "goodreads_id": "3",
            "hc_book_id": 1003,
            "isbn13": "9781846943171",
            "title": "Realismo capitalista",
            "original_title": "Capitalist Realism",
            "author": "Mark Fisher",
            "shelf": "to-read",
            "custom_shelves": [],
            "my_rating": 0,
            "decimal_rating": None,
            "primary_genre": "Política, Economía y Sociedad",
            "genres": ["Política, Economía y Sociedad", "Filosofía"],
            "is_fiction": 0,
            "hc_moods": ["challenging", "informative", "reflective"],
            "synopsis": "Un ensayo crítico sobre capitalismo, política neoliberal, cultura contemporánea y sociedad.",
            "pages": 160,
            "original_pub_year": 2009,
            "hc_rating": 4.1,
            "hc_ratings_count": 210,
        },
        {
            "id": "gr:4",
            "goodreads_id": "4",
            "hc_book_id": 1004,
            "isbn13": "9780374104092",
            "title": "Aniquilación",
            "original_title": "Annihilation",
            "author": "Jeff VanderMeer",
            "shelf": "to-read",
            "custom_shelves": [],
            "my_rating": 0,
            "decimal_rating": None,
            "primary_genre": "Ciencia Ficción",
            "genres": ["Ciencia Ficción", "Terror y Horror Cósmico"],
            "is_fiction": 1,
            "hc_moods": ["mysterious", "dark", "tense"],
            "synopsis": "Una expedición científica se adentra en una zona extraña, inquietante y surrealista llena de horror ecológico y misterio.",
            "pages": 195,
            "original_pub_year": 2014,
            "hc_rating": 3.9,
            "hc_ratings_count": 900,
        },
        {
            "id": "gr:5",
            "goodreads_id": "5",
            "hc_book_id": 1005,
            "isbn13": "9780062073488",
            "title": "Diez negritos",
            "original_title": "And Then There Were None",
            "author": "Agatha Christie",
            "shelf": "to-read",
            "custom_shelves": [],
            "my_rating": 0,
            "decimal_rating": None,
            "primary_genre": "Thriller, Misterio y Policiaca",
            "genres": ["Thriller, Misterio y Policiaca"],
            "is_fiction": 1,
            "hc_moods": ["mysterious", "tense"],
            "synopsis": "Diez desconocidos en una isla aislada sufren una cadena de asesinatos en un thriller de misterio y suspense clásico.",
            "pages": 256,
            "original_pub_year": 1939,
            "hc_rating": 4.3,
            "hc_ratings_count": 6200,
        },
        {
            "id": "gr:6",
            "goodreads_id": "6",
            "hc_book_id": 1006,
            "isbn13": "9788445000663",
            "title": "Los desposeídos",
            "original_title": "The Dispossessed",
            "author": "Ursula K. Le Guin",
            "shelf": "read",
            "custom_shelves": ["favoritos"],
            "my_rating": 5,
            "decimal_rating": 4.8,
            "primary_genre": "Ciencia Ficción",
            "genres": ["Ciencia Ficción", "Filosofía"],
            "is_fiction": 1,
            "hc_moods": ["reflective", "challenging"],
            "synopsis": "Novela de ciencia ficción política y filosófica sobre dos planetas: una utopía anarquista y una sociedad capitalista.",
            "pages": 387,
            "original_pub_year": 1974,
            "hc_rating": 4.35,
            "hc_ratings_count": 1400,
        },
    ]


class TestBookDiveCore(unittest.TestCase):
    def test_heuristic_vector_bounds_and_semantics(self):
        books = {b["id"]: b for b in _sample_library_books()}
        vecs = {}
        for bid, b in books.items():
            vec, conf = bookdive.compute_heuristic_vector(b)
            self.assertEqual(len(vec), 12)
            self.assertGreater(conf, 0.25)
            self.assertLessEqual(conf, 1.0)
            for v in vec:
                self.assertGreaterEqual(v, -4.0)
                self.assertLessEqual(v, 4.0)
            vecs[bid] = dict(zip(bookdive.DIM_IDS, vec))

        # Blindsight & Annihilation are dark and speculative
        self.assertGreater(vecs["gr:1"]["speculative"], 1.5)
        self.assertGreater(vecs["gr:1"]["darkness"], 1.0)
        self.assertGreater(vecs["gr:4"]["darkness"], 1.2)
        # Terry Pratchett is humorous and lighthearted
        self.assertGreater(vecs["gr:2"]["humor"], 2.0)
        self.assertLess(vecs["gr:2"]["darkness"], 0.0)
        # Mark Fisher is ideas/essay + social/political
        self.assertGreater(vecs["gr:3"]["ideas"], 2.0)
        self.assertGreater(vecs["gr:3"]["social"], 2.0)
        # Agatha Christie is high suspense & mainstream (negative cult)
        self.assertGreater(vecs["gr:5"]["suspense"], 2.0)
        self.assertLess(vecs["gr:5"]["cult"], 0.0)

    def test_sliders_active_vs_inactive_dimensions_and_histograms(self):
        corpus = bookdive.build_bookdive_corpus(_sample_library_books(), index_db_path=None)

        # Query only for high humor -> Guards! Guards! should win in to-read
        res = bookdive.search_by_sliders(corpus, {"humor": 3.5}, scope="to-read", limit=10)
        self.assertEqual(res["total_in_scope"], 4)
        self.assertEqual(res["active_dimensions"], ["humor"])
        self.assertEqual(res["items"][0]["id"], "gr:2")

        # Verify histograms sum to total_in_scope for every dimension
        for dim_id in bookdive.DIM_IDS:
            h = res["histograms"][dim_id]
            self.assertEqual(len(h["bins"]), bookdive.HISTOGRAM_BINS)
            self.assertEqual(sum(h["bins"]), res["total_in_scope"])

        # Inactive dimensions must NOT affect distance/affinity when mutated
        base_dist = {it["id"]: it["distance"] for it in res["items"]}
        for it in corpus["items"]:
            # Mutate an inactive dimension (darkness) dramatically
            it["vector"][bookdive.DIM_INDEX["darkness"]] = -4.0 if it["id"] == "gr:2" else 4.0
        res2 = bookdive.search_by_sliders(corpus, {"humor": 3.5}, scope="to-read", limit=10)
        after_dist = {it["id"]: it["distance"] for it in res2["items"]}
        self.assertEqual(base_dist, after_dist)

        # Secondary filters (non-fiction only) -> only Mark Fisher in to-read
        res_nf = bookdive.search_by_sliders(corpus, {"social": 3.0}, scope="to-read", fiction="0")
        self.assertEqual(res_nf["total_in_scope"], 1)
        self.assertEqual(res_nf["items"][0]["id"], "gr:3")

    def test_seeds_search_and_exclusions(self):
        corpus = bookdive.build_bookdive_corpus(_sample_library_books(), index_db_path=None)

        # Seed with Blindsight (read) -> searching to-read should rank Annihilation above Pratchett
        res = bookdive.search_by_seeds(corpus, ["gr:1"], scope="to-read", exclude_read=True)
        ids = [it["id"] for it in res["items"]]
        self.assertNotIn("gr:1", ids)
        self.assertNotIn("gr:6", ids)
        self.assertEqual(ids[0], "gr:4")

        # Searching full library with exclude_read=False includes The Dispossessed but still excludes seed gr:1
        res_all = bookdive.search_by_seeds(corpus, ["gr:1"], scope="library", exclude_read=False)
        ids_all = [it["id"] for it in res_all["items"]]
        self.assertNotIn("gr:1", ids_all)
        self.assertIn("gr:6", ids_all)

    def test_neighborhood_graph_and_correlations(self):
        corpus = bookdive.build_bookdive_corpus(_sample_library_books(), index_db_path=None)
        graph = bookdive.compute_neighborhood_graph(corpus, "gr:1", scope="library", neighbors_limit=5)
        self.assertIsNotNone(graph)
        self.assertEqual(graph["focal"]["id"], "gr:1")
        self.assertEqual(len(graph["nodes"]), 6)  # focal + 5 others
        primary_edges = [e for e in graph["edges"] if e["is_primary"]]
        self.assertEqual(len(primary_edges), 5)

        corr = bookdive.compute_correlation_matrix(corpus["items"])
        self.assertEqual(len(corr["matrix"]), 12)
        for i in range(12):
            self.assertEqual(corr["matrix"][i][i], 1.0)
            for j in range(12):
                self.assertEqual(corr["matrix"][i][j], corr["matrix"][j][i])
                self.assertGreaterEqual(corr["matrix"][i][j], -1.0)
                self.assertLessEqual(corr["matrix"][i][j], 1.0)


class TestBookDiveCatalogAndLLM(unittest.TestCase):
    def test_catalog_deduplication_and_llm_priority(self):
        with tempfile.TemporaryDirectory() as td:
            idx_db = os.path.join(td, "bookdive_index.db")
            bookdive.init_index_db(idx_db)

            catalog_items = [
                # Duplicate of library book gr:1 by hc_book_id
                {
                    "catalog_id": "cat:hc:1001",
                    "entity_key": "hc:1001",
                    "hc_book_id": 1001,
                    "title": "Blindsight",
                    "author": "Peter Watts",
                    "primary_genre": "Ciencia Ficción",
                    "is_fiction": 1,
                    "popularity_score": 50.0,
                    "source": "hardcover",
                },
                # Duplicate of library book gr:4 by normalized title + author (original_title)
                {
                    "catalog_id": "cat:ol:OL999W",
                    "entity_key": "fp:annihilation|vandermeer",
                    "title": "Annihilation",
                    "author": "Jeff VanderMeer",
                    "primary_genre": "Ciencia Ficción",
                    "is_fiction": 1,
                    "popularity_score": 45.0,
                    "source": "openlibrary",
                },
                # Genuinely external book not in user's library
                {
                    "catalog_id": "cat:hc:9999",
                    "entity_key": "hc:9999",
                    "hc_book_id": 9999,
                    "isbn13": "9780143111597",
                    "title": "Solaris",
                    "author": "Stanislaw Lem",
                    "primary_genre": "Ciencia Ficción",
                    "genres": ["Ciencia Ficción", "Filosofía"],
                    "hc_moods": ["challenging", "mysterious", "reflective"],
                    "is_fiction": 1,
                    "pages": 224,
                    "original_pub_year": 1961,
                    "synopsis": "A psychological first contact sci-fi classic around a sentient oceanic planet.",
                    "hc_rating": 4.2,
                    "hc_ratings_count": 850,
                    "popularity_score": 48.0,
                    "source": "hardcover",
                },
            ]
            stats = build_bookdive_catalog.persist_catalog_and_heuristics(idx_db, catalog_items)
            self.assertEqual(stats["total_catalog_books"], 3)

            # Store an LLM override for Solaris and ensure heuristic recompute preserves it
            conn = sqlite3.connect(idx_db)
            llm_vec = [3.1, -1.8, 1.5, 3.6, 1.8, 1.4, -0.5, 0.7, 2.0, -1.2, -1.5, 2.2]
            bookdive.upsert_book_dimension(
                conn,
                "hc:9999",
                llm_vec,
                source="llm",
                model="openai:gpt-4o-mini",
                version="llm-v1",
                confidence=0.95,
                rationale="Ciencia ficción filosófica e inquietante.",
            )
            conn.commit()
            conn.close()

            stats2 = build_bookdive_catalog.persist_catalog_and_heuristics(
                idx_db, catalog_items, recompute_heuristics=True
            )
            self.assertGreaterEqual(stats2["preserved_llm"], 1)

            corpus = bookdive.build_bookdive_corpus(_sample_library_books(), index_db_path=idx_db)
            # 6 library books + 1 genuinely external book (Solaris); duplicates merged cleanly!
            self.assertEqual(corpus["stats"]["total_indexed"], 7)
            self.assertEqual(corpus["stats"]["external_only_total"], 1)
            self.assertEqual(corpus["stats"]["catalog_matched_library"], 2)
            self.assertEqual(corpus["stats"]["llm_vectors"], 1)

            solaris = corpus["by_id"]["cat:hc:9999"]
            self.assertTrue(solaris["is_external"])
            self.assertEqual(solaris["vector_source"], "llm")
            self.assertEqual(solaris["vector"], llm_vec)

            # Scope filtering: to-read excludes Solaris; catalog(only_external) shows only Solaris
            tbr_pool = bookdive.filter_corpus(corpus, scope="to-read")
            self.assertNotIn("cat:hc:9999", [x["id"] for x in tbr_pool])

            ext_pool = bookdive.filter_corpus(corpus, scope="catalog", catalog_mode="only_external")
            self.assertEqual([x["id"] for x in ext_pool], ["cat:hc:9999"])

            cat_excl_read = bookdive.filter_corpus(corpus, scope="catalog", catalog_mode="exclude_read")
            cat_ids = {x["id"] for x in cat_excl_read}
            self.assertIn("cat:hc:9999", cat_ids)
            self.assertIn("gr:4", cat_ids)
            self.assertNotIn("gr:1", cat_ids)  # already read

    def test_llm_parser_clamps_and_validates(self):
        raw = {
            "results": [
                {
                    "entity_key": "hc:9999",
                    "scores": {d: (9.5 if i == 0 else -9.0 if i == 1 else 1.25) for i, d in enumerate(bookdive.DIM_IDS)},
                    "rationale": "Perfil válido con clamping.",
                },
                {
                    "entity_key": "unknown:key",
                    "scores": {d: 0.0 for d in bookdive.DIM_IDS},
                },
            ]
        }
        parsed = profile_bookdive_llm.parse_llm_results(raw, {"hc:9999": {"title": "Solaris"}})
        self.assertEqual(len(parsed), 1)
        ekey, vec, rat = parsed[0]
        self.assertEqual(ekey, "hc:9999")
        self.assertEqual(vec[0], 4.0)
        self.assertEqual(vec[1], -4.0)
        self.assertEqual(vec[2], 1.25)
        self.assertIn("clamping", rat)


class TestBookDiveApiEndpoints(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        isolated = patch.dict(os.environ, {"BIBLIOTECA_DATA_DIR": self.td.name})
        isolated.start()
        self.addCleanup(isolated.stop)
        self.lib_db = os.path.join(self.td.name, "library.db")
        self.idx_db = os.path.join(self.td.name, "bookdive_index.db")
        self.manual_edits = os.path.join(self.td.name, "manual_edits.json")

        init_empty_library_db(self.lib_db)
        conn = sqlite3.connect(self.lib_db)
        for b in _sample_library_books():
            conn.execute("""
                INSERT INTO books (
                    id, goodreads_id, title, original_title, author, shelf, custom_shelves,
                    my_rating, decimal_rating, pages, original_pub_year, synopsis,
                    primary_genre, genres, is_fiction, hc_book_id, hc_rating, hc_ratings_count, hc_moods, sources
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                b["id"], b["goodreads_id"], b["title"], b["original_title"], b["author"],
                b["shelf"], json.dumps(b["custom_shelves"]), b["my_rating"], b["decimal_rating"],
                b["pages"], b["original_pub_year"], b["synopsis"], b["primary_genre"],
                json.dumps(b["genres"]), b["is_fiction"], b["hc_book_id"], b["hc_rating"],
                b["hc_ratings_count"], json.dumps(b["hc_moods"]), json.dumps(["goodreads"]),
            ))
        conn.commit()
        conn.close()

        build_bookdive_catalog.persist_catalog_and_heuristics(self.idx_db, [{
            "catalog_id": "cat:hc:8888",
            "entity_key": "hc:8888",
            "hc_book_id": 8888,
            "isbn13": "9780575081406",
            "title": "Roadside Picnic",
            "author": "Arkady Strugatsky",
            "primary_genre": "Ciencia Ficción",
            "genres": ["Ciencia Ficción", "Terror y Horror Cósmico"],
            "hc_moods": ["mysterious", "dark", "reflective"],
            "is_fiction": 1,
            "pages": 224,
            "original_pub_year": 1972,
            "synopsis": "Stalkers enter a mysterious alien Zone full of uncanny artifacts and danger.",
            "hc_rating": 4.25,
            "hc_ratings_count": 780,
            "popularity_score": 44.0,
            "source": "hardcover",
        }])

        self._orig_db = server.DB_PATH
        self._orig_edits = server.MANUAL_EDITS_PATH
        self._orig_bd = server.BOOKDIVE_INDEX_DB_PATH
        self._orig_env_bd = os.environ.get("BIBLIOTECA_BOOKDIVE_DB")
        self._orig_auth = server.AUTH
        self._orig_user_store = server.USER_STORE

        server.DB_PATH = self.lib_db
        server.MANUAL_EDITS_PATH = self.manual_edits
        server.BOOKDIVE_INDEX_DB_PATH = self.idx_db
        os.environ["BIBLIOTECA_BOOKDIVE_DB"] = self.idx_db
        server.AUTH = server.AuthManager()
        server.AUTH.configure(strict_read_only=False)
        server.USER_STORE = server.UserStore(
            os.path.join(self.td.name, "users.db"),
            self.td.name,
            os.path.join(self.td.name, "users"),
        )
        server.AUTH.bind_user_store(server.USER_STORE)
        server._invalidate_caches()

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        sock.close()

        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", self.port), server.LibraryHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"
        self.opener = session()
        setup_owner(self.opener, self.base)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        server.DB_PATH = self._orig_db
        server.MANUAL_EDITS_PATH = self._orig_edits
        server.BOOKDIVE_INDEX_DB_PATH = self._orig_bd
        server.AUTH = self._orig_auth
        server.USER_STORE = self._orig_user_store
        if self._orig_env_bd is None:
            os.environ.pop("BIBLIOTECA_BOOKDIVE_DB", None)
        else:
            os.environ["BIBLIOTECA_BOOKDIVE_DB"] = self._orig_env_bd
        server._invalidate_caches()
        self.td.cleanup()

    def _get(self, path):
        with self.opener.open(self.base + path, timeout=5) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    def _post(self, path, payload):
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Origin": self.base},
            method="POST",
        )
        try:
            with self.opener.open(req, timeout=5) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = json.loads(e.read().decode("utf-8"))
            e.close()
            return e.code, body

    def test_bookdive_endpoints_and_add_to_tbr_and_readonly(self):
        st, meta = self._get("/api/bookdive/meta?scope=catalog")
        self.assertEqual(st, 200)
        self.assertEqual(len(meta["dimensions"]), 12)
        self.assertEqual(meta["stats"]["external_only_total"], 1)
        self.assertEqual(len(meta["correlations"]["matrix"]), 12)

        st, sl = self._get("/api/bookdive/sliders?scope=catalog&catalog_mode=only_external&d_darkness=2.5&d_speculative=3.0")
        self.assertEqual(st, 200)
        self.assertEqual(len(sl["items"]), 1)
        self.assertEqual(sl["items"][0]["id"], "cat:hc:8888")

        st, seeds = self._get("/api/bookdive/seeds?seed_ids=gr:1&scope=catalog&catalog_mode=only_external")
        self.assertEqual(st, 200)
        self.assertEqual(seeds["items"][0]["id"], "cat:hc:8888")

        st, nb = self._get("/api/bookdive/neighbors?book_id=gr:4&scope=catalog&limit=6")
        self.assertEqual(st, 200)
        self.assertEqual(nb["focal"]["id"], "gr:4")
        self.assertIn("cat:hc:8888", [n["id"] for n in nb["nodes"]])

        # Add external book to TBR
        st, added = self._post("/api/bookdive/add-to-tbr", {"catalog_id": "cat:hc:8888"})
        self.assertEqual(st, 201)
        self.assertTrue(added["added"])
        self.assertEqual(added["book"]["shelf"], "to-read")

        # Now it is deduplicated into the user's library (external_only_total drops to 0)
        st, meta2 = self._get("/api/bookdive/meta?scope=to-read")
        self.assertEqual(st, 200)
        self.assertEqual(meta2["stats"]["external_only_total"], 0)
        self.assertEqual(meta2["stats"]["tbr_total"], 5)

        # Read-only mode permits GET but blocks POST add-to-tbr with 403
        server.AUTH.configure(strict_read_only=True)
        st, _ = self._get("/api/bookdive/meta?scope=to-read")
        self.assertEqual(st, 200)
        st, _ = self._post("/api/bookdive/add-to-tbr", {"catalog_id": "cat:hc:8888"})
        self.assertEqual(st, 403)


if __name__ == "__main__":
    unittest.main()
