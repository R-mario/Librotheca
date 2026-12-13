"""Regression checks against the actual, offline BookDive catalogue."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "pipeline"))

from bookdive import DIM_IDS, build_bookdive_corpus  # noqa: E402
from catalog import catalog  # noqa: E402
from discovery import recommend_external  # noqa: E402


def corpus(*books):
    return build_bookdive_corpus(list(books), index_db_path=None, include_seed=True)


class TestDiscovery(unittest.TestCase):
    def test_seed_integrity(self):
        items = catalog().items
        keys = {b["key"] for b in items.values()}
        self.assertGreater(len(keys), 28000)
        self.assertEqual(len(keys), len(items))
        self.assertGreater(sum(b.get("language") == "es" for b in items.values()), 17000)
        for cid, book in items.items():
            self.assertTrue(book["title"] and book["author"], cid)
            self.assertEqual(len(book["vector"]), len(DIM_IDS), cid)
            neighbors = book.get("neighbors", ())
            self.assertTrue(keys.issuperset(neighbors), cid)
            self.assertNotIn(book["key"], neighbors, cid)
            self.assertTrue({"my_rating", "my_review", "private_notes", "shelf", "cover_path"}.isdisjoint(book), cid)

    def test_titles_match_across_editions_but_authors_are_distinct(self):
        index = catalog()
        austen = index.match({"title": "Pride and Prejudice", "author": "Jane Austen"})
        self.assertEqual(austen["title"], "Orgullo y prejuicio")
        self.assertIs(index.match({"title": "Orgullo y prejuicio", "author": "Austen, Jane"}), austen)
        self.assertIs(index.match({"isbn13": austen["isbn13"]}), austen)
        frank = index.match({"title": "Dune", "author": "Frank Herbert"})
        brian = index.match({"title": "Dune", "author": "Brian Herbert"})
        self.assertNotEqual(frank["key"], brian["key"])
        self.assertEqual(frank["author"], "Frank Herbert")
        self.assertIsNone(index.match({"title": "Dune", "author": "Otra persona"}))

    def test_all_shelves_and_translations_excluded_in_external_search(self):
        books = [
            {"id": "p1", "author": "Jane Austen", "title": "Pride and Prejudice", "shelf": "to-read"},
            {"id": "p2", "author": "Frank Herbert", "title": "Dune Messiah", "shelf": "currently-reading"},
            {"id": "p3", "author": "J.R.R. Tolkien", "title": "The Fellowship of the Ring", "shelf": "read"},
            {"id": "p4", "author": "Isaac Asimov", "title": "Foundation", "shelf": "forgotten"},
        ]
        pool = corpus(*books)
        for book in books:
            with self.subTest(book=book["title"]):
                work = catalog().match(book)
                self.assertIsNotNone(work)
                self.assertEqual(pool["by_id"][work["catalog_id"]]["id"], book["id"])
                found = recommend_external(pool, query=work["title"])["items"]
                self.assertNotIn(work["catalog_id"], [b["id"] for b in found])

    def test_affinity_next_in_series_and_filters(self):
        book = dict(title="Dune", author="Frank Herbert", id="mine:13", my_rating=5, shelf="read")
        liked = corpus(book)
        ranked = recommend_external(liked, limit=10)["items"]
        self.assertIn("El mesías de Dune", [b["title"] for b in ranked[:5]])
        self.assertNotIn("Hijos de Dune", [b["title"] for b in ranked])
        self.assertGreaterEqual(len({b["author"] for b in ranked}), 7)
        limited = recommend_external(liked, language="es", genre="Ciencia Ficción", max_pages=300, limit=12,
                                     exclude_ids={b["id"] for b in ranked})["items"]
        self.assertEqual(len(limited), 12)
        for item in limited:
            self.assertTrue(0 < item["pages"] <= 300)
            self.assertEqual(item["language"], "es")
            self.assertEqual(item["primary_genre"], "Ciencia Ficción")
            self.assertNotIn(item["id"], {b["id"] for b in ranked})
        avoided = recommend_external(corpus(dict(book, my_rating=1)))["items"]
        self.assertNotIn("Frank Herbert", [b["author"] for b in avoided])
        # Subsequent requests from another reader must not mutate this profile.
        self.assertEqual(recommend_external(liked, limit=10)["items"], ranked)


if __name__ == "__main__":
    unittest.main()
