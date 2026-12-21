"""Flagging results that share an ISBN. Offline: the WorldCat API is replaced by canned replies."""

import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402


def bib(oclc, title, isbns=()):
    """A minimal WorldCat bib record as the API returns it."""
    return {
        "identifier": {"oclcNumber": oclc, "isbns": list(isbns)},
        "title": {"mainTitles": [{"text": title}]},
    }


def parsed(oclc, isbns=()):
    return server._parse_bib_record(bib(oclc, "A title", isbns))


class NormalizeIsbnTest(unittest.TestCase):
    def test_isbn_13_is_kept(self):
        self.assertEqual(server._normalize_isbn("9781806662265"), "9781806662265")

    def test_hyphens_spaces_and_qualifiers_are_dropped(self):
        self.assertEqual(server._normalize_isbn("978-1-80666-226-5 (electronic bk.)"), "9781806662265")

    def test_isbn_10_becomes_its_isbn_13(self):
        self.assertEqual(server._normalize_isbn("0306406152"), "9780306406157")
        self.assertEqual(server._normalize_isbn("080442957X"), "9780804429573")

    def test_other_text_is_not_an_isbn(self):
        self.assertEqual(server._normalize_isbn("pbk."), "")
        self.assertEqual(server._normalize_isbn("12345"), "")


class FindSharedIsbnsTest(unittest.TestCase):
    def test_two_records_with_one_isbn_are_flagged(self):
        records = [parsed("1", ["9781806662265"]), parsed("2", ["111"]), parsed("3", ["978-1-80666-226-5"])]
        self.assertEqual(server._find_shared_isbns(records), [{"positions": [0, 2], "isbns": ["9781806662265"]}])

    def test_isbn_10_and_13_forms_match(self):
        records = [parsed("1", ["0306406152"]), parsed("2", ["9780306406157"])]
        self.assertEqual(server._find_shared_isbns(records)[0]["positions"], [0, 1])

    def test_records_joined_through_different_isbns_form_one_group(self):
        records = [
            parsed("1", ["9780306406157"]),
            parsed("2", ["9780306406157", "9781806662265"]),
            parsed("3", ["9781806662265"]),
        ]
        groups = server._find_shared_isbns(records)
        self.assertEqual(groups, [{"positions": [0, 1, 2], "isbns": ["9780306406157", "9781806662265"]}])

    def test_the_same_oclc_number_twice_is_not_a_duplicate(self):
        records = [parsed("1", ["9780306406157"]), parsed("1", ["9780306406157"])]
        self.assertEqual(server._find_shared_isbns(records), [])

    def test_records_without_isbns_are_never_flagged(self):
        self.assertEqual(server._find_shared_isbns([parsed("1"), parsed("2")]), [])


class SearchOutputTest(unittest.TestCase):
    def run_search(self, records, **kwargs):
        async def fake_get_json(path, params=None):
            return {"numberOfRecords": 879, "bibRecords": records}

        real = server._get_json
        server._get_json = fake_get_json
        try:
            return asyncio.run(server.worldcat_search("Model Context Protocol", **kwargs))
        finally:
            server._get_json = real

    def test_shared_isbns_are_noted_on_each_record_and_summarised(self):
        text = self.run_search([
            bib("1570338032", "Agents with MCP", ["9781806662265"]),
            bib("1612539989", "Another book", ["9798868820000"]),
            bib("1574809809", "Agents with MCP", ["9781806662265"]),
        ])
        self.assertIn("Same ISBN as result 3 (OCLC 1574809809)", text)
        self.assertIn("Same ISBN as result 1 (OCLC 1570338032)", text)
        self.assertIn("Possible duplicate records", text)
        self.assertIn("ISBN 9781806662265: results 1 (OCLC 1570338032), 3 (OCLC 1574809809)", text)
        self.assertEqual(text.count("Same ISBN as"), 2)

    def test_result_numbers_follow_the_start_position(self):
        text = self.run_search(
            [bib("1", "A", ["9780306406157"]), bib("2", "B", ["0306406152"])], start=11
        )
        self.assertIn("11. A", text)
        self.assertIn("Same ISBN as result 12 (OCLC 2)", text)

    def test_no_flag_when_nothing_is_shared(self):
        text = self.run_search([bib("1", "A", ["9780306406157"]), bib("2", "B", ["9781806662265"])])
        self.assertNotIn("Same ISBN", text)
        self.assertNotIn("Possible duplicate", text)

    def test_export_is_unchanged_by_the_flag(self):
        self.run_search([bib("1", "A", ["9780306406157"]), bib("2", "A", ["9780306406157"])])
        ris = asyncio.run(server.worldcat_export_ris())
        self.assertEqual(ris.count("TY  - BOOK"), 2)
        self.assertNotIn("Same ISBN", ris)


if __name__ == "__main__":
    unittest.main()
