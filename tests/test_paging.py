"""What the search tools ask the API for. Offline: the WorldCat API is replaced by a stub.

The API counts offsets from 1 (checked live 2026-12-21), although OCLC's spec says 0.
"""

import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402


def bib(oclc, title):
    return {"identifier": {"oclcNumber": oclc}, "title": {"mainTitles": [{"text": title}]}}


class PagingTest(unittest.TestCase):
    def call(self, tool, *args, **kwargs):
        """Run a tool and return (text, the params of each API request)."""
        sent = []

        async def fake_get_json(path, params=None):
            sent.append(dict(params or {}))
            return {"numberOfRecords": 120, "bibRecords": [bib("1", "First"), bib("2", "Second")]}

        real = server._get_json
        server._get_json = fake_get_json
        try:
            return asyncio.run(tool(*args, **kwargs)), sent
        finally:
            server._get_json = real

    def test_the_first_page_starts_at_offset_1(self):
        _, sent = self.call(server.worldcat_search, "jazz")
        self.assertEqual(sent[0]["offset"], 1)

    def test_start_is_sent_as_the_offset(self):
        _, sent = self.call(server.worldcat_search, "jazz", start=11)
        self.assertEqual(sent[0]["offset"], 11)

    def test_results_are_numbered_from_start(self):
        text, _ = self.call(server.worldcat_search, "jazz", start=11)
        self.assertIn("11. First", text)
        self.assertIn("12. Second", text)
        self.assertIn("(from record 11)", text)

    def test_a_start_below_1_is_the_first_page(self):
        text, sent = self.call(server.worldcat_search, "jazz", start=0)
        self.assertEqual(sent[0]["offset"], 1)
        self.assertIn("1. First", text)

    def test_count_is_capped_at_100(self):
        _, sent = self.call(server.worldcat_search, "jazz", count=250)
        self.assertEqual(sent[0]["limit"], 100)

    def test_count_below_1_asks_for_one(self):
        _, sent = self.call(server.worldcat_search, "jazz", count=0)
        self.assertEqual(sent[0]["limit"], 1)

    def test_subject_search_pages_the_same_way(self):
        _, sent = self.call(server.worldcat_search_by_subject, "Jazz", count=150, start=51)
        self.assertEqual((sent[0]["limit"], sent[0]["offset"]), (100, 51))

    def test_editions_count_is_capped_at_100(self):
        _, sent = self.call(server.worldcat_get_editions, "1", count=250)
        self.assertEqual(sent[-1]["limit"], 100)


if __name__ == "__main__":
    unittest.main()
