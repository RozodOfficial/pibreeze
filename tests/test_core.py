import tempfile
import unittest
from pathlib import Path

from pibreeze import BrowserStore, MAX_HISTORY, normalize_address


class AddressTests(unittest.TestCase):
    def test_searches_plain_words_and_empty_input(self):
        self.assertEqual(normalize_address(""), "https://duckduckgo.com")
        self.assertEqual(
            normalize_address("raspberry pi browser"),
            "https://duckduckgo.com/?q=raspberry+pi+browser",
        )

    def test_adds_https_and_keeps_explicit_schemes(self):
        self.assertEqual(normalize_address("example.com"), "https://example.com")
        self.assertEqual(normalize_address("http://example.com"), "http://example.com")
        self.assertEqual(normalize_address("file:///tmp/page.html"), "file:///tmp/page.html")

    def test_rejects_unsupported_schemes_into_search(self):
        self.assertEqual(
            normalize_address("javascript:alert(1)"),
            "https://duckduckgo.com/?q=javascript%3Aalert%281%29",
        )


class BrowserStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = BrowserStore(Path(self.temp.name) / "browser.db")

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def test_bookmarks_can_be_toggled(self):
        self.assertTrue(self.store.toggle_bookmark("https://example.com", "Example"))
        self.assertEqual(self.store.bookmarks(), [("https://example.com", "Example")])
        self.assertFalse(self.store.toggle_bookmark("https://example.com", "Example"))
        self.assertEqual(self.store.bookmarks(), [])

    def test_history_skips_local_pages_and_stays_bounded(self):
        self.store.add_visit("file:///tmp/private.html", "Local")
        for index in range(MAX_HISTORY + 1):
            self.store.add_visit(f"https://example.com/{index}", str(index))
        visits = self.store.recent_history(MAX_HISTORY + 5)
        self.assertEqual(len(visits), MAX_HISTORY)
        self.assertEqual(visits[0], (f"https://example.com/{MAX_HISTORY}", str(MAX_HISTORY)))


if __name__ == "__main__":
    unittest.main()
