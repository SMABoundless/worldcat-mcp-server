"""The BibTeX export: special characters and citation keys. Offline."""

import asyncio
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402


def record(author="Austen, Jane", date="2009", **more):
    """A parsed record, as _parse_bib_record returns it."""
    data = {"oclc_number": "1", "title": "A title"}
    if author:
        data["main_author"] = author
    if date:
        data["date"] = date
    data.update(more)
    return data


def balance(text):
    """How many braces are left open at the end of a BibTeX text, counted as BibTeX counts them."""
    return text.count("{") - text.count("}")


def fields(entry):
    """The fields of one entry: name -> value as written between the outer braces."""
    return dict(re.findall(r"(?m)^  (\w+) = \{(.*)\},$", entry))


class EscapeTest(unittest.TestCase):
    def test_characters_latex_reads_as_commands_are_escaped(self):
        self.assertEqual(server._bibtex_escape("Wiley & Sons"), r"Wiley \& Sons")
        self.assertEqual(server._bibtex_escape("50% of $5 #1 a_b"), r"50\% of \$5 \#1 a\_b")
        self.assertEqual(
            server._bibtex_escape("a~b^c\\d"), r"a\textasciitilde{}b\textasciicircum{}c\textbackslash{}d"
        )

    def test_paired_braces_are_escaped_as_braces(self):
        self.assertEqual(server._bibtex_escape("a {b} c"), r"a \{b\} c")

    def test_a_brace_without_its_partner_becomes_a_command(self):
        self.assertEqual(server._bibtex_escape("a {b"), r"a \textbraceleft{}b")
        self.assertEqual(server._bibtex_escape("a} b"), r"a\textbraceright{} b")
        # The partner found for a brace is the nearest one, so only the outer one is alone
        self.assertEqual(server._bibtex_escape("{a {b}"), r"\textbraceleft{}a \{b\}")

    def test_plain_text_is_left_alone(self):
        text = "Pride and prejudice : a novel / by Jane Austen ; edited by J. Kinsley. [2nd ed.] ©2009 Müller 李"
        self.assertEqual(server._bibtex_escape(text), text)


class EntryTest(unittest.TestCase):
    def test_every_field_is_escaped(self):
        data = record(
            author="O'Brien & Co, Mary",
            added_authors=["Smith_Jones, Al"],
            title="Science & technology: 50% of #1",
            publisher="Wiley & Sons",
            pub_place="New York & London :",
            edition="2nd ed. & rev.",
            isbn=["978_0"],
            lc_classification="PS3607.R348 P75_2009",
            subjects={"Library of Congress Subject Headings": ["R&D", "Cost $ benefit"]},
            summary="100% new & improved",
        )
        got = fields(server._record_to_bibtex(data))
        self.assertEqual(got["title"], r"Science \& technology: 50\% of \#1")
        self.assertEqual(got["author"], r"O'Brien \& Co, Mary and Smith\_Jones, Al")
        self.assertEqual(got["publisher"], r"Wiley \& Sons")
        # The mark that closes the place in the catalogue record is not exported
        self.assertEqual(got["address"], r"New York \& London")
        self.assertEqual(got["edition"], r"2nd ed. \& rev.")
        self.assertEqual(got["isbn"], r"978\_0")
        self.assertEqual(got["note"], r"LC: PS3607.R348 P75\_2009")
        self.assertEqual(got["keywords"], r"R\&D; Cost \$ benefit")
        self.assertEqual(got["abstract"], r"100\% new \& improved")

    def test_a_lone_brace_in_any_field_leaves_the_entry_closed(self):
        values = {
            "main_author": "Austen, Jane",
            "added_authors": ["Kinsley, James"],
            "title": "A title",
            "publisher": "Quirk Books",
            "pub_place": "Philadelphia :",
            "date": "2009",
            "edition": "2nd ed.",
            "isbn": ["9780306406157"],
            "lc_classification": "PS3607",
            "subjects": {"Library of Congress Subject Headings": ["Zombies"]},
            "summary": "A summary",
        }
        for name in values:
            for brace in "{}":
                data = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v) for k, v in values.items()}
                if isinstance(data[name], list):
                    data[name] = [data[name][0] + brace]
                elif isinstance(data[name], dict):
                    data[name] = {"Library of Congress Subject Headings": ["Zombies" + brace]}
                else:
                    data[name] += brace
                with self.subTest(field=name, brace=brace):
                    self.assertEqual(balance(server._record_to_bibtex(data)), 0)

    def test_a_summary_cut_inside_a_pair_of_braces_leaves_the_entry_closed(self):
        entry = server._record_to_bibtex(record(summary="x" * 495 + "{abcdefgh} the rest"))
        self.assertEqual(balance(entry), 0)
        self.assertIn(r"\textbraceleft{}abcd...", entry)

    def test_a_plain_record_is_written_as_before(self):
        data = record(
            title="Pride and prejudice",
            publisher="Oxford University Press",
            pub_place="Oxford",
            isbn=["9780192833556"],
        )
        self.assertEqual(
            server._record_to_bibtex(data),
            "@book{Austen2009,\n"
            "  title = {Pride and prejudice},\n"
            "  author = {Austen, Jane},\n"
            "  publisher = {Oxford University Press},\n"
            "  address = {Oxford},\n"
            "  year = {2009},\n"
            "  isbn = {9780192833556},\n"
            "}",
        )


class KeysTest(unittest.TestCase):
    def test_the_key_is_the_family_name_and_the_year(self):
        self.assertEqual(server._bibtex_keys([record()]), ["Austen2009"])
        self.assertEqual(server._bibtex_keys([record(author="Grahame-Smith, Seth")]), ["GrahameSmith2009"])
        # A creator with one name only
        self.assertEqual(server._bibtex_keys([record(author="Voltaire")]), ["Voltaire2009"])

    def test_only_the_year_of_a_date_goes_in(self):
        # Dates as WorldCat writes them; a comma or a space in a key would break the entry
        for date, key in [
            ("©2009.", "Austen2009"),
            ("[2018]", "Austen2018"),
            ("DL 2013, cop. 2009", "Austen2013"),
            ("2001-2003", "Austen2001"),
            ("[199-?]", "Austennd"),
            ("20080916", "Austennd"),
            ("", "Austennd"),
        ]:
            with self.subTest(date=date):
                self.assertEqual(server._bibtex_keys([record(date=date)]), [key])

    def test_only_plain_letters_and_digits_go_in(self):
        self.assertEqual(server._bibtex_keys([record(author="Müller, Hans")]), ["Muller2009"])
        self.assertEqual(server._bibtex_keys([record(author="Søren{sen}, A")]), ["Sorensen2009"])
        self.assertEqual(server._bibtex_keys([record(author="O'Brien & Co, Mary")]), ["OBrienCo2009"])
        for key in server._bibtex_keys([record(author="李, 明"), record(author=""), record(author=None)]):
            self.assertRegex(key, r"^unknown2009[a-z]*$")

    def test_no_two_keys_are_the_same(self):
        keys = server._bibtex_keys([record() for _ in range(4)])
        self.assertEqual(keys, ["Austen2009", "Austen2009a", "Austen2009b", "Austen2009c"])

    def test_keys_that_differ_only_in_case_count_as_the_same(self):
        keys = server._bibtex_keys([record(author="Lee, A", date="2020"), record(author="LEE, B", date="2020")])
        self.assertEqual(keys, ["Lee2020", "LEE2020a"])

    def test_a_key_made_with_a_letter_is_not_given_twice(self):
        # "Austen2009a" is taken by a suffix before a record arrives whose own key it is
        records = [record(), record(), record(author="Austen2009a, X", date="")]
        keys = server._bibtex_keys(records)
        self.assertEqual(len({k.lower() for k in keys}), 3)

    def test_letters_run_past_z(self):
        self.assertEqual([server._key_suffix(n) for n in (0, 25, 26, 27, 701, 702)], ["a", "z", "aa", "ab", "zz", "aaa"])


class ExportTest(unittest.TestCase):
    def export(self, records):
        saved = server._last_results
        server._last_results = records
        try:
            return asyncio.run(server.worldcat_export_bibtex())
        finally:
            server._last_results = saved

    def test_an_export_gives_each_entry_its_own_key(self):
        text = self.export([
            record(title="Pride and prejudice", date="©2009."),
            record(title="Pride and prejudice and zombies", date="2009"),
            record(author="Kinsley, James.", date="DL 2013, cop. 2009", publisher="Wiley & Sons"),
        ])
        self.assertEqual(re.findall(r"(?m)^@\w+\{(.*),$", text), ["Austen2009", "Austen2009a", "Kinsley2013"])
        self.assertIn(r"publisher = {Wiley \& Sons}", text)
        self.assertEqual(balance(text), 0)
        self.assertTrue(text.startswith("BibTeX Export (3 records):"))

    def test_nothing_to_export(self):
        self.assertEqual(self.export([]), "No results to export. Run worldcat_search first.")


if __name__ == "__main__":
    unittest.main()
