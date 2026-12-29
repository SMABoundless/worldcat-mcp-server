"""What the exports make of a record's title, names, place, publisher, date and edition.

WorldCat gives these as the catalogue record holds them, with the marks that
close each part ("New York :", "©2009."). Offline: the values are those of the
sample records in OCLC's own description of the API.
"""

import asyncio
import copy
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402

LCSH = "Library of Congress Subject Headings"


def bib(title, creators, publisher, place, date, edition=None, subjects=()):
    """A WorldCat bib record as the API returns it; creators are (first name, family name) pairs."""
    rec = {
        "identifier": {"oclcNumber": "311684437", "isbns": ["9781594743344"]},
        "title": {"mainTitles": [{"text": title}]},
        "contributor": {
            "creators": [
                {"firstName": {"text": first}, "secondName": {"text": second}, "type": "person"}
                for first, second in creators
            ]
        },
        "publishers": [{"publisherName": {"text": publisher}, "publicationPlace": place}],
        "date": {"publicationDate": date, "createDate": "20080916"},
        "subjects": [{"subjectName": {"text": s}, "vocabulary": LCSH} for s in subjects],
    }
    if edition:
        rec["edition"] = {"statement": edition}
    return rec


# OCLC number 311684437, as OCLC's API description gives it
ZOMBIES = bib(
    "Pride and prejudice and zombies : the classic regency romance--now with ultraviolent zombie mayhem"
    " / by Jane Austen and Seth Grahame-Smith.",
    [("Seth.", "Grahame-Smith"), ("Jane", "Austen")],
    "Quirk Books ; Distributed in North America by Chronicle Books",
    "Philadelphia :, San Francisco :",
    "©2009.",
    subjects=["Zombies Fiction.", "Austen, Jane, 1775-1817 Parodies, imitations, etc.", "Horror tales."],
)

# OCLC number 49569228
KINSLEY = bib(
    "Pride and prejudice / Jane Austen ; edited by James Kinsley ; with a new introduction by Isobel Armstrong"
    " ; notes by Frank W. Bradbrook.",
    [("Jane", "Austen"), ("James.", "Kinsley")],
    "Oxford University Press",
    "Oxford ;",
    "1990.",
)


def ris_lines(text, *tags):
    return [line for line in text.splitlines() if line[:2] in tags]


def bibtex_fields(entry):
    return dict(re.findall(r"(?m)^  (\w+) = \{(.*)\},$", entry))


class TitleTest(unittest.TestCase):
    def test_the_statement_of_responsibility_is_left_out(self):
        for title, wanted in [
            ("Pride and prejudice / Jane Austen.", "Pride and prejudice"),
            ("Pride and prejudice / by Jane Austen.", "Pride and prejudice"),
            ("Pride and prejudice / Jane Austen ; introduction by Anna Quindlen.", "Pride and prejudice"),
            ("Pride and prejudice /", "Pride and prejudice"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(server._export_title(title), wanted)

    def test_a_subtitle_follows_a_colon_with_no_space_before_it(self):
        self.assertEqual(
            server._export_title("Simon's cat : une calamité de chat / Simon Tofield."),
            "Simon's cat: une calamité de chat",
        )
        self.assertEqual(server._export_title("Poems ; and, Letters / John Keats."), "Poems; and, Letters")

    def test_a_title_in_a_second_language_is_kept(self):
        self.assertEqual(
            server._export_title("Le chat = The cat / Colette."),
            "Le chat = The cat",
        )

    def test_the_stop_that_closes_the_title_is_left_out(self):
        self.assertEqual(server._export_title("Pride and prejudice."), "Pride and prejudice")

    def test_a_stop_that_belongs_to_the_last_word_stays(self):
        for title in ["Schools in the U.S.", "Poems, letters, etc.", "And then...", "The works of Frank W."]:
            with self.subTest(title=title):
                self.assertEqual(server._export_title(title), title)

    def test_a_slash_inside_a_word_is_part_of_the_title(self):
        self.assertEqual(server._export_title("Either/or / Søren Kierkegaard."), "Either/or")
        self.assertEqual(server._export_title("TCP/IP illustrated"), "TCP/IP illustrated")

    def test_a_question_mark_and_a_plain_title_are_left_alone(self):
        for title in ["Who goes there?", "Pride and prejudice", "Untitled"]:
            with self.subTest(title=title):
                self.assertEqual(server._export_title(title), title)

    def test_a_title_is_never_emptied(self):
        self.assertEqual(server._export_title(" / Jane Austen."), " / Jane Austen.")


class ImprintTest(unittest.TestCase):
    def test_places_as_worldcat_gives_them(self):
        for place, wanted in [
            ("New York :", "New York"),
            ("Oxford ;", "Oxford"),
            ("Champaign, Ill. :", "Champaign, Ill."),
            ("Minneapolis, MN :", "Minneapolis, MN"),
            ("[Waiheke Island] :", "Waiheke Island"),
            ("Philadelphia :, San Francisco :", "Philadelphia; San Francisco"),
            ("London ; New York :", "London; New York"),
            ("New York :, New York :", "New York"),
            ("Oxford", "Oxford"),
        ]:
            with self.subTest(place=place):
                self.assertEqual(server._export_imprint(place), wanted)

    def test_publishers_as_worldcat_gives_them(self):
        for publisher, wanted in [
            ("Modern Library,", "Modern Library"),
            ("Oxford University Press", "Oxford University Press"),
            ("Saddleback Educational Pub.", "Saddleback Educational Pub."),
            ("Knopf : Distributed by Random House", "Knopf; Distributed by Random House"),
            (
                "Quirk Books ; Distributed in North America by Chronicle Books",
                "Quirk Books; Distributed in North America by Chronicle Books",
            ),
            (
                "First Avenue Editions, a division of Lerner Publishing Group",
                "First Avenue Editions, a division of Lerner Publishing Group",
            ),
            ("[Fleuve noir]", "Fleuve noir"),
        ]:
            with self.subTest(publisher=publisher):
                self.assertEqual(server._export_imprint(publisher), wanted)

    def test_a_note_that_the_place_or_publisher_is_not_known_is_left_out(self):
        for text in ["[S.l.] :", "[s.n.],", "[Place of publication not identified] :", "[publisher not identified],"]:
            with self.subTest(text=text):
                self.assertEqual(server._export_imprint(text), "")
        self.assertEqual(server._export_imprint("[S.l.] :, Paris :"), "Paris")


class YearTest(unittest.TestCase):
    def test_the_year_of_a_date_as_worldcat_gives_it(self):
        for date, wanted in [
            ("©2009.", "2009"),
            ("1990.", "1990"),
            ("[2014]", "2014"),
            ("c1995.", "1995"),
            ("DL 2013, cop. 2009", "2013"),
            ("[2010], ©2009.", "2010"),
            ("2001-2003.", "2001"),
            ("1990-[1995]", "1990"),
            ("2009", "2009"),
        ]:
            with self.subTest(date=date):
                self.assertEqual(server._export_date(date), wanted)

    def test_the_cataloguers_reading_of_a_date_is_taken(self):
        for date, wanted in [
            ("1990 [i.e. 1991]", "1991"),
            ("5730 [1969 or 1970]", "1969"),
            ("1431 [2010]", "2010"),
            ("Shōwa 60 [1985]", "1985"),
        ]:
            with self.subTest(date=date):
                self.assertEqual(server._export_date(date), wanted)

    def test_a_date_with_no_year_is_kept_without_its_closing_stop(self):
        self.assertEqual(server._export_date("[199-?]"), "[199-?]")
        self.assertEqual(server._export_date("[19--]."), "[19--]")

    def test_a_note_that_the_date_is_not_known_is_left_out(self):
        for date in ["[n.d.]", "n.d.", "[date of publication not identified]"]:
            with self.subTest(date=date):
                self.assertEqual(server._export_date(date), "")

    def test_the_key_and_the_year_field_agree(self):
        for date in ["©2009.", "1990 [i.e. 1991]", "5730 [1969 or 1970]", "DL 2013, cop. 2009"]:
            with self.subTest(date=date):
                data = {"oclc_number": "1", "title": "A title", "main_author": "Austen, Jane", "date": date}
                entry = server._record_to_bibtex(data)
                self.assertEqual(entry.splitlines()[0], "@book{Austen" + bibtex_fields(entry)["year"] + ",")


class NameTest(unittest.TestCase):
    def test_the_stop_that_closes_a_name_is_left_out(self):
        self.assertEqual(server._export_name("Kinsley, James."), "Kinsley, James")
        self.assertEqual(server._export_name("Austen, Jane,"), "Austen, Jane")

    def test_an_initial_and_an_abbreviation_keep_their_stop(self):
        for name in ["Bradbrook, Frank W.", "King, Martin Luther, Jr.", "Austen, Jane"]:
            with self.subTest(name=name):
                self.assertEqual(server._export_name(name), name)


class EditionTest(unittest.TestCase):
    def test_edition_statements(self):
        for edition, wanted in [
            ("First edition.", "First edition"),
            ("2nd ed.", "2nd ed."),
            ("Rev. ed. /", "Rev. ed."),
            ("[Nouvelle édition]", "Nouvelle édition"),
            ("3. Aufl.", "3. Aufl."),
        ]:
            with self.subTest(edition=edition):
                self.assertEqual(server._export_edition(edition), wanted)


class RecordTest(unittest.TestCase):
    def test_ris_of_a_record_as_the_api_returns_it(self):
        ris = server._record_to_ris(server._parse_bib_record(ZOMBIES))
        self.assertEqual(
            ris_lines(ris, "TI", "AU", "PB", "CY", "PY", "KW"),
            [
                "TI  - Pride and prejudice and zombies: the classic regency romance--now with ultraviolent zombie mayhem",
                "AU  - Grahame-Smith, Seth",
                "AU  - Austen, Jane",
                "PB  - Quirk Books; Distributed in North America by Chronicle Books",
                "CY  - Philadelphia; San Francisco",
                "PY  - 2009",
                "KW  - Zombies Fiction",
                "KW  - Austen, Jane, 1775-1817 Parodies, imitations, etc.",
                "KW  - Horror tales",
            ],
        )

    def test_bibtex_of_a_record_as_the_api_returns_it(self):
        entry = server._record_to_bibtex(server._parse_bib_record(KINSLEY))
        got = bibtex_fields(entry)
        self.assertEqual(entry.splitlines()[0], "@book{Austen1990,")
        self.assertEqual(got["title"], "Pride and prejudice")
        self.assertEqual(got["author"], "Austen, Jane and Kinsley, James")
        self.assertEqual(got["publisher"], "Oxford University Press")
        self.assertEqual(got["address"], "Oxford")
        self.assertEqual(got["year"], "1990")

    def test_a_field_with_nothing_left_is_not_written(self):
        rec = bib("A title /", [("Jane", "Austen")], "[s.n.],", "[S.l.] :", "[n.d.]")
        data = server._parse_bib_record(rec)
        self.assertEqual(ris_lines(server._record_to_ris(data), "PB", "CY", "PY"), [])
        got = bibtex_fields(server._record_to_bibtex(data))
        for name in ("publisher", "address", "year"):
            self.assertNotIn(name, got)
        self.assertEqual(server._bibtex_keys([data]), ["Austennd"])

    def test_the_record_itself_is_left_as_catalogued(self):
        data = server._parse_bib_record(ZOMBIES)
        before = copy.deepcopy(data)
        server._record_to_ris(data)
        server._record_to_bibtex(data)
        self.assertEqual(data, before)
        self.assertEqual(data["date"], "©2009.")
        # The search results and the full record still show what the catalogue holds
        self.assertIn("/ by Jane Austen and Seth Grahame-Smith.", server._format_full(data))

    def test_cleaning_twice_changes_nothing(self):
        for rec in (ZOMBIES, KINSLEY):
            once = server._for_export(server._parse_bib_record(rec))
            self.assertEqual(server._for_export(once), once)


class CitationsTest(unittest.TestCase):
    def cite(self, rec):
        async def reply(path, params=None):
            return {"bibRecords": [rec]}

        with mock.patch.object(server, "_get_json", reply):
            return asyncio.run(server.worldcat_get_citations("311684437"))

    def test_citations_use_the_cleaned_fields(self):
        text = self.cite(KINSLEY)
        self.assertIn("Austen, J. (1990). *Pride and prejudice*. Oxford University Press.", text)
        self.assertIn("Austen, Jane. *Pride and prejudice*. Oxford: Oxford University Press, 1990.", text)
        for mark in ("1990..", "Oxford ;", "/ Jane Austen"):
            self.assertNotIn(mark, text)

    def test_a_record_without_a_date_is_cited_as_undated(self):
        text = self.cite(bib("A title /", [("Jane", "Austen")], "Knopf,", "New York :", "[n.d.]"))
        self.assertIn("Austen, J. (n.d.). *A title*. Knopf.", text)


if __name__ == "__main__":
    unittest.main()
