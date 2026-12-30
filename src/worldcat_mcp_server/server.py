#!/usr/bin/env python3
"""
WorldCat MCP Server for Claude Desktop
Built for Northwestern University Library

Provides Claude Desktop with tools to search WorldCat,
retrieve full bibliographic records with rich metadata
(Library of Congress Subject Headings, LC Classification,
Dewey Decimal, physical descriptions, and more),
and export citations in RIS/BibTeX format.

Uses the WorldCat Discovery API v2 with OAuth 2.0 (wcapi scope).
  https://developer.api.oclc.org/worldcat-search-v2
"""

import os
import re
import unicodedata
from typing import Optional
try:
    # mcp 2.x renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    # mcp 1.x
    from mcp.server.fastmcp import FastMCP
import httpx

# ── Configuration ──────────────────────────────────────────────────────────

WSKEY = os.environ.get("WORLDCAT_API_KEY", "")
WSKEY_SECRET = os.environ.get("WORLDCAT_API_SECRET", "")
TOKEN_URL = "https://oauth.oclc.org/token"
BASE_URL = "https://americas.discovery.api.oclc.org/worldcat/search/v2"

# This server's version, as it reports it to a client. Raise it when the server changes,
# here, in the copy of this file under src/ and in pyproject.toml.
SERVER_VERSION = "1.0.3"


def _create_server() -> FastMCP:
    """The server, reporting its own version.

    Left alone, mcp 2.x reports an empty version and mcp 1.x reports the SDK's.
    """
    try:
        return FastMCP("WorldCat", version=SERVER_VERSION)
    except TypeError:
        # mcp 1.x takes no version
        server = FastMCP("WorldCat")
        server._mcp_server.version = SERVER_VERSION
        return server


mcp = _create_server()


# ── Token management ─────────────────────────────────────────────────────

_access_token: str = ""


async def _get_token() -> str:
    """Obtain an access token via OAuth 2.0 client credentials grant."""
    global _access_token
    if _access_token:
        return _access_token

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            TOKEN_URL,
            data={"grant_type": "client_credentials", "scope": "wcapi"},
            auth=(WSKEY, WSKEY_SECRET),
            headers={"Accept": "application/json"},
        )
        resp.raise_for_status()
        _access_token = resp.json()["access_token"]
        return _access_token


async def _get_json(path: str, params: dict = None) -> dict:
    """Make an authenticated GET request returning JSON."""
    token = await _get_token()
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(
            f"{BASE_URL}{path}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            params=params or {},
        )
        resp.raise_for_status()
        return resp.json()


def _failure(e: Exception) -> str:
    """What to tell the user when a request failed for a reason other than an HTTP error status."""
    if isinstance(e, httpx.TimeoutException):
        # httpx gives a timeout no message of its own
        return "Error: WorldCat did not answer in time. Try again shortly."
    # A dropped connection can come without a message too
    return f"Error: {str(e) or type(e).__name__}"


# ── Response parsing helpers ─────────────────────────────────────────────

def _get_title(rec: dict) -> str:
    """Extract the main title from a bib record."""
    title_obj = rec.get("title", {})
    main_titles = title_obj.get("mainTitles", [])
    if main_titles:
        return main_titles[0].get("text", "Untitled")
    return "Untitled"


def _get_creators(rec: dict) -> list[str]:
    """Extract creator names from a bib record."""
    contrib = rec.get("contributor", {})
    creators = contrib.get("creators", [])
    names = []
    for c in creators:
        first = c.get("firstName", {}).get("text", "")
        second = c.get("secondName", {}).get("text", "")
        if c.get("isPrimary", False) or not names:
            if second and first:
                names.insert(0, f"{second}, {first}")
            elif second:
                names.insert(0, second)
        else:
            if second and first:
                names.append(f"{second}, {first}")
            elif second:
                names.append(second)
    return names


def _get_primary_creator(rec: dict) -> str:
    """Get the primary creator name."""
    creators = _get_creators(rec)
    return creators[0] if creators else ""


def _get_subjects_by_vocab(rec: dict) -> dict[str, list[str]]:
    """Organize subjects by vocabulary/type."""
    subjects = rec.get("subjects", [])
    organized = {}

    for s in subjects:
        name = s.get("subjectName", {}).get("text", "")
        vocab = s.get("vocabulary", "Other")
        sub_type = s.get("subjectType", "")
        if not name:
            continue

        # Group by vocabulary
        key = vocab
        if key not in organized:
            organized[key] = []
        if name not in organized[key]:
            organized[key].append(name)

    return organized


def _get_lcsh_subjects(rec: dict) -> list[str]:
    """Extract only Library of Congress Subject Headings."""
    subjects = rec.get("subjects", [])
    lcsh = []
    for s in subjects:
        vocab = s.get("vocabulary", "")
        if vocab == "Library of Congress Subject Headings":
            name = s.get("subjectName", {}).get("text", "")
            if name and name not in lcsh:
                lcsh.append(name)
    return lcsh


def _get_publisher_info(rec: dict) -> dict:
    """Extract publisher details."""
    publishers = rec.get("publishers", [])
    if not publishers:
        return {}
    pub = publishers[0]
    return {
        "publisher": pub.get("publisherName", {}).get("text", ""),
        "place": pub.get("publicationPlace", ""),
    }


def _get_date(rec: dict) -> str:
    """Extract publication date."""
    date_obj = rec.get("date", {})
    return date_obj.get("publicationDate", "") or date_obj.get("machineReadableDate", "")


def _parse_bib_record(rec: dict) -> dict:
    """Parse a WorldCat bib record into a normalized dictionary."""
    data = {}

    # Identifiers
    ids = rec.get("identifier", {})
    data["oclc_number"] = ids.get("oclcNumber", "")
    if ids.get("lccn"):
        data["lccn"] = ids["lccn"]
    if ids.get("isbns"):
        data["isbn"] = ids["isbns"]
    if ids.get("issns"):
        data["issn"] = ids["issns"]

    # Title
    data["title"] = _get_title(rec)
    title_obj = rec.get("title", {})
    if title_obj.get("uniformTitles"):
        data["uniform_titles"] = title_obj["uniformTitles"]

    # Creators
    creators = _get_creators(rec)
    if creators:
        data["main_author"] = creators[0]
    if len(creators) > 1:
        data["added_authors"] = creators[1:]

    # Statement of responsibility
    contrib = rec.get("contributor", {})
    sor = contrib.get("statementOfResponsibility", {})
    if sor.get("text"):
        data["statement_of_responsibility"] = sor["text"]

    # Classification
    classification = rec.get("classification", {})
    if classification.get("lc"):
        data["lc_classification"] = classification["lc"]
    if classification.get("dewey"):
        data["dewey_classification"] = classification["dewey"]
    if classification.get("nlm"):
        data["nlm_classification"] = classification["nlm"]

    # Subjects
    subjects_by_vocab = _get_subjects_by_vocab(rec)
    if subjects_by_vocab:
        data["subjects"] = subjects_by_vocab

    # Publisher
    pub_info = _get_publisher_info(rec)
    if pub_info.get("publisher"):
        data["publisher"] = pub_info["publisher"]
    if pub_info.get("place"):
        data["pub_place"] = pub_info["place"]

    # Date
    date = _get_date(rec)
    if date:
        data["date"] = date

    # Edition
    edition = rec.get("edition", {})
    if edition.get("statement"):
        data["edition"] = edition["statement"]

    # Language
    lang = rec.get("language", {})
    if lang.get("itemLanguage"):
        data["language"] = lang["itemLanguage"]

    # Format
    fmt = rec.get("format", {})
    if fmt.get("generalFormat"):
        data["general_format"] = fmt["generalFormat"]
    if fmt.get("specificFormat"):
        data["specific_format"] = fmt["specificFormat"]

    # Description
    desc = rec.get("description", {})
    if desc.get("physicalDescription"):
        data["physical_description"] = desc["physicalDescription"]
    if desc.get("genres"):
        data["genres"] = desc["genres"]
    summaries = desc.get("summaries", [])
    if summaries:
        data["summary"] = summaries[0].get("text", "")
    contents = desc.get("contents", [])
    if contents:
        note = contents[0].get("contentNote", {}).get("text", "")
        if note:
            data["contents"] = note

    # Digital access / URLs
    digital = rec.get("digitalAccessAndLocations", [])
    if digital:
        urls = []
        for d in digital:
            uri = d.get("uri", "")
            label = d.get("materialSpecified", "")
            if uri and not any(x in label.lower() for x in ["image", "cover", "thumbnail"]):
                urls.append(f"{label}: {uri}" if label else uri)
        if urls:
            data["urls"] = urls

    # Related editions
    related = rec.get("related", {})
    other_forms = related.get("additionalPhysicalFormEntries", [])
    if other_forms:
        data["other_forms"] = [
            f.get("titles", [""])[0] for f in other_forms if f.get("titles")
        ]

    # Work / edition cluster
    work = rec.get("work", {})
    if work.get("count"):
        data["edition_count"] = work["count"]

    return data


# ── Paging ───────────────────────────────────────────────────────────────

# OCLC's specification says `offset` counts from 0 and `limit` is at most 50.
# A live check on 2026-12-21 found otherwise: offsets count from 1 (0 is read
# as 1; offset 2 starts at the second record) and pages of 200 come back whole.
# So `start` is sent as it is, and pages stay capped at 100 to keep replies small.
MAX_LIMIT = 100


def _page_params(count: int, start: int) -> tuple[int, int]:
    """Turn the tools' count and start (both counting from 1) into the API's limit and offset."""
    limit = min(max(int(count), 1), MAX_LIMIT)
    offset = max(int(start), 1)
    return limit, offset


# ── Duplicate records ────────────────────────────────────────────────────

def _normalize_isbn(raw: str) -> str:
    """Return an ISBN as 13 digits, or "" if it is not one.

    Drops hyphens, spaces and qualifiers such as "(electronic bk.)", and
    turns an ISBN-10 into its ISBN-13, so both forms of one ISBN match.
    """
    text = re.sub(r"[\s-]", "", str(raw).split("(")[0])
    m = re.match(r"(97[89]\d{10}|\d{9}[\dXx])", text)
    if not m:
        return ""
    isbn = m.group(1).upper()
    if len(isbn) == 13:
        return isbn
    digits = "978" + isbn[:9]
    check = (10 - sum((3 if i % 2 else 1) * int(d) for i, d in enumerate(digits)) % 10) % 10
    return digits + str(check)


def _find_shared_isbns(records: list[dict]) -> list[dict]:
    """Group records that share an ISBN but have different OCLC numbers.

    Records joined by any shared ISBN fall in one group. Returns one entry per
    group: {"positions": [...], "isbns": [...]}, positions being indexes into
    `records`, in order.
    """
    by_isbn: dict[str, list[int]] = {}
    for pos, data in enumerate(records):
        for isbn in {_normalize_isbn(x) for x in data.get("isbn", [])} - {""}:
            by_isbn.setdefault(isbn, []).append(pos)

    parent = list(range(len(records)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    shared: dict[str, list[int]] = {}
    for isbn, positions in by_isbn.items():
        oclcs = {records[p].get("oclc_number") or f"#{p}" for p in positions}
        if len(oclcs) < 2:
            continue  # the same record listed twice is not a duplicate
        shared[isbn] = positions
        for p in positions[1:]:
            parent[root(p)] = root(positions[0])

    groups: dict[int, dict] = {}
    for isbn in sorted(shared):
        g = groups.setdefault(root(shared[isbn][0]), {"positions": set(), "isbns": []})
        g["positions"].update(shared[isbn])
        g["isbns"].append(isbn)
    result = [{"positions": sorted(g["positions"]), "isbns": g["isbns"]} for g in groups.values()]
    return sorted(result, key=lambda g: g["positions"][0])


def _label(number: int, data: dict) -> str:
    oclc = data.get("oclc_number")
    return f"{number} (OCLC {oclc})" if oclc else str(number)


def _duplicate_notes(records: list[dict], first: int) -> tuple[dict[int, str], str]:
    """Notes for results that share an ISBN, numbered from `first`.

    Returns a line for each such record, by position, and a summary to put
    after the results ("" when there is none).
    """
    groups = _find_shared_isbns(records)
    if not groups:
        return {}, ""
    notes: dict[int, str] = {}
    summary = [
        "Possible duplicate records: these results share an ISBN but have different OCLC numbers.",
    ]
    for g in groups:
        for p in g["positions"]:
            others = ", ".join(_label(first + q, records[q]) for q in g["positions"] if q != p)
            notes[p] = f"Same ISBN as result {others}" if len(g["positions"]) == 2 else f"Same ISBN as results {others}"
        word = "ISBN" if len(g["isbns"]) == 1 else "ISBNs"
        members = ", ".join(_label(first + q, records[q]) for q in g["positions"])
        summary.append(f"  - {word} {', '.join(g['isbns'])}: results {members}")
    summary.append(
        "A shared ISBN often means one item catalogued twice, such as a brief e-book vendor "
        "record beside a full one, so a library's holdings may sit on either record. "
        "Publishers sometimes reuse an ISBN, so compare the records with worldcat_get_record "
        "before treating them as one. Only the results on this page are compared."
    )
    return notes, "\n".join(summary)


# ── Formatting helpers ───────────────────────────────────────────────────

def _format_brief(i: int, data: dict, note: str = "") -> str:
    """Format a record as brief search result text, with an optional note."""
    title = data.get("title", "Untitled")
    author = data.get("main_author", "")
    date = data.get("date", "")
    publisher = data.get("publisher", "")
    pub_place = data.get("pub_place", "")
    lc = data.get("lc_classification", "")
    dewey = data.get("dewey_classification", "")
    isbns = data.get("isbn", [])
    oclc = data.get("oclc_number", "")
    fmt = data.get("specific_format") or data.get("general_format", "")
    lang = data.get("language", "")

    # Get LCSH subjects
    lcsh = data.get("subjects", {}).get("Library of Congress Subject Headings", [])

    line = f"{i}. {title}"
    if author:
        line += f"\n   Author: {author}"
    pub_parts = []
    if pub_place:
        pub_parts.append(pub_place)
    if publisher:
        pub_parts.append(publisher)
    if date:
        pub_parts.append(date)
    if pub_parts:
        line += f"\n   Published: {', '.join(pub_parts)}"
    if fmt:
        line += f"\n   Format: {fmt}"
    if lang:
        line += f"\n   Language: {lang}"
    if lc:
        line += f"\n   LC Classification: {lc}"
    if dewey:
        line += f"\n   Dewey: {dewey}"
    if isbns:
        line += f"\n   ISBN: {'; '.join(isbns[:3])}"
    if lcsh:
        line += f"\n   LCSH: {'; '.join(lcsh[:5])}"
    if oclc:
        line += f"\n   OCLC: {oclc}"
    if note:
        line += f"\n   {note}"
    return line


def _format_results(parsed: list[dict], first: int) -> str:
    """Brief records numbered from `first`, flagging any that share an ISBN."""
    notes, summary = _duplicate_notes(parsed, first)
    body = "\n\n".join(
        _format_brief(first + p, d, notes.get(p, "")) for p, d in enumerate(parsed)
    )
    return body + ("\n\n" + "=" * 60 + "\n" + summary if summary else "")


def _format_full(data: dict) -> str:
    """Format a record with maximum metadata detail."""
    lines = []

    if data.get("title"):
        lines.append(f"Title: {data['title']}")
    if data.get("uniform_titles"):
        lines.append(f"Uniform Title: {'; '.join(data['uniform_titles'])}")
    if data.get("main_author"):
        lines.append(f"Author: {data['main_author']}")
    if data.get("added_authors"):
        lines.append(f"Contributors: {'; '.join(data['added_authors'])}")
    if data.get("statement_of_responsibility"):
        lines.append(f"Responsibility: {data['statement_of_responsibility']}")
    if data.get("edition"):
        lines.append(f"Edition: {data['edition']}")

    pub_parts = []
    if data.get("pub_place"):
        pub_parts.append(data["pub_place"])
    if data.get("publisher"):
        pub_parts.append(data["publisher"])
    if data.get("date"):
        pub_parts.append(data["date"])
    if pub_parts:
        lines.append(f"Publication: {', '.join(pub_parts)}")

    if data.get("physical_description"):
        lines.append(f"Physical Description: {data['physical_description']}")
    fmt = data.get("specific_format") or data.get("general_format")
    if fmt:
        lines.append(f"Format: {fmt}")
    if data.get("language"):
        lines.append(f"Language: {data['language']}")

    lines.append("")

    # Classification & Identifiers
    if data.get("lc_classification"):
        lines.append(f"LC Classification: {data['lc_classification']}")
    if data.get("nlm_classification"):
        lines.append(f"NLM Classification: {data['nlm_classification']}")
    if data.get("dewey_classification"):
        lines.append(f"Dewey Decimal: {data['dewey_classification']}")
    if data.get("lccn"):
        lines.append(f"LCCN: {data['lccn']}")
    if data.get("isbn"):
        lines.append(f"ISBN: {'; '.join(data['isbn'])}")
    if data.get("issn"):
        lines.append(f"ISSN: {'; '.join(data['issn'])}")
    if data.get("oclc_number"):
        lines.append(f"OCLC Number: {data['oclc_number']}")

    lines.append("")

    # Subject Headings by vocabulary
    subjects = data.get("subjects", {})
    if subjects:
        lines.append("SUBJECT HEADINGS:")
        for vocab, terms in subjects.items():
            lines.append(f"  {vocab}:")
            for term in terms:
                lines.append(f"    - {term}")

    if data.get("genres"):
        lines.append(f"\nGenre/Form: {'; '.join(data['genres'])}")

    if data.get("summary"):
        lines.append(f"\nSummary:\n{data['summary']}")

    if data.get("contents"):
        contents = data["contents"]
        if len(contents) > 800:
            contents = contents[:800] + "..."
        lines.append(f"\nContents:\n{contents}")

    if data.get("other_forms"):
        lines.append("\nOther Forms:")
        for f in data["other_forms"]:
            lines.append(f"  - {f}")

    if data.get("urls"):
        lines.append("\nOnline Access:")
        for url in data["urls"][:5]:
            lines.append(f"  - {url}")

    if data.get("edition_count"):
        lines.append(f"\nEditions: {data['edition_count']} versions in WorldCat")

    return "\n".join(lines)


# ── Citation export helpers ──────────────────────────────────────────────

# WorldCat gives each field as the catalogue record holds it, with the marks
# that set one part of a description off from the next (ISBD punctuation):
# "Pride and prejudice / Jane Austen.", "New York :", "©2009.". A reference
# manager wants the title, the place and the year on their own, so the exports
# and the formatted citations take the marks off. The search results and the
# full record still show the record as it is catalogued.

LCSH = "Library of Congress Subject Headings"

# Words whose full stop is their own, so it stays when it ends a field
_ABBREVIATIONS = frozenset(
    "jr sr esq ed eds edn rev enl corr augm aufl ausg éd etc al inc co corp ltd bros pub publ dept univ"
    " assn assoc vol vols no nos pt pts p pp ill illus cm ca st mt ft dr mr mrs ms prof hon gen col capt"
    " lt sgt wm chas geo thos jos jas benj robt edw saml".split()
)

# What a cataloguer writes where the item names no place, publisher or date
_NOT_GIVEN = frozenset({
    "s.l", "s.n", "n.p", "n.d",
    "place of publication not identified",
    "publisher not identified",
    "date of publication not identified",
})

# The marks that close one part of a description
_CLOSING_MARKS = " \t:;,/="

_YEAR = r"(?<!\d)\d{4}(?!\d)"


def _drop_final_stop(text: str) -> str:
    """Text without the full stop that closes a catalogue field.

    The stop stays where it belongs to the last word: an initial ("Frank W."),
    an abbreviation ("2nd ed.", "U.S.") or an ellipsis.
    """
    text = text.rstrip()
    if not text.endswith(".") or text.endswith(".."):
        return text
    words = text[:-1].split()
    last = words[-1].lstrip("([\"'") if words else ""
    if len(last) <= 1 or "." in last or last.casefold() in _ABBREVIATIONS:
        return text
    return text[:-1].rstrip()


def _unbracket(text: str) -> str:
    """Text without the square brackets a cataloguer puts round what the item itself does not say."""
    text = text.strip()
    if text.startswith("[") and text.endswith("]") and "[" not in text[1:] and "]" not in text[:-1]:
        return text[1:-1].strip()
    return text


def _is_not_given(text: str) -> bool:
    """Whether a text only says that the place, publisher or date is not known: "[S.l.]"."""
    return _unbracket(text).rstrip(".").casefold() in _NOT_GIVEN


def _export_title(title: str) -> str:
    """A title without the statement of responsibility that follows " / ", or the space before a colon."""
    main = re.split(r"\s+/(?:\s+|$)", title, maxsplit=1)[0]
    main = re.sub(r"\s+([:;,])(?=\s|$)", r"\1", main)
    return _drop_final_stop(main.rstrip(_CLOSING_MARKS)) or title


def _export_name(name: str) -> str:
    """A name without the stop or comma that closed it: "Kinsley, James." becomes "Kinsley, James"."""
    return _drop_final_stop(name.rstrip(_CLOSING_MARKS))


def _export_imprint(text: str) -> str:
    """A place or a publisher without its closing marks.

    "New York :" becomes "New York", and "Philadelphia :, San Francisco :"
    becomes "Philadelphia; San Francisco". A part that only says the place or
    publisher is not known is left out.
    """
    parts = []
    for part in re.split(r"\s+[:;](?:\s*,)?(?:\s+|$)", text):
        part = _unbracket(part.rstrip(_CLOSING_MARKS))
        if part and not _is_not_given(part) and part not in parts:
            parts.append(part)
    return "; ".join(parts)


def _year(date: str) -> str:
    """The year of publication in a date as WorldCat writes it, or "" where it has none.

    The first four digits that stand together: 2009 in "©2009.", 2013 in
    "DL 2013, cop. 2009". A year in square brackets straight after them is the
    cataloguer's reading of a date the item gives wrongly or in another
    calendar, and is the one taken: "1990 [i.e. 1991]", "5730 [1969 or 1970]".
    """
    read = re.search(rf"{_YEAR}\s*\[(?:i\.\s*e\.,?\s*)?({_YEAR})", date)
    if read:
        return read.group(1)
    first = re.search(_YEAR, date)
    return first.group(0) if first else ""


def _export_date(date: str) -> str:
    """The year of a date; where it has none ("[199-?]"), the date without its closing stop."""
    year = _year(date)
    if year:
        return year
    text = _drop_final_stop(date.rstrip(_CLOSING_MARKS))
    return "" if _is_not_given(text) else text


def _export_edition(edition: str) -> str:
    """An edition statement without its closing marks: "First edition." becomes "First edition"."""
    return _drop_final_stop(_unbracket(edition.rstrip(_CLOSING_MARKS)))


def _for_export(data: dict) -> dict:
    """A parsed record with the cataloguing marks taken off the fields a citation uses.

    The record passed in is left as it is. Cleaning a cleaned record changes nothing.
    """
    out = dict(data)
    for field, clean in (
        ("title", _export_title),
        ("main_author", _export_name),
        ("publisher", _export_imprint),
        ("pub_place", _export_imprint),
        ("date", _export_date),
        ("edition", _export_edition),
    ):
        if data.get(field):
            out[field] = clean(str(data[field]))
    if data.get("added_authors"):
        names = [_export_name(str(a)) for a in data["added_authors"]]
        out["added_authors"] = [n for n in names if n]
    subjects = data.get("subjects") or {}
    if subjects.get(LCSH):
        out["subjects"] = {**subjects, LCSH: [_drop_final_stop(str(term)) for term in subjects[LCSH]]}
    return out


def _record_to_ris(data: dict) -> str:
    """Convert a parsed record to RIS format."""
    data = _for_export(data)
    has_issn = bool(data.get("issn"))
    ris_type = "JOUR" if has_issn else "BOOK"

    lines = [f"TY  - {ris_type}"]
    if data.get("title"):
        lines.append(f"TI  - {data['title']}")
    if data.get("main_author"):
        lines.append(f"AU  - {data['main_author']}")
    for a in data.get("added_authors", []):
        lines.append(f"AU  - {a}")
    if data.get("publisher"):
        lines.append(f"PB  - {data['publisher']}")
    if data.get("pub_place"):
        lines.append(f"CY  - {data['pub_place']}")
    if data.get("date"):
        lines.append(f"PY  - {data['date']}")
    if data.get("edition"):
        lines.append(f"ET  - {data['edition']}")
    for isbn in data.get("isbn", [])[:1]:
        lines.append(f"SN  - {isbn}")
    for issn in data.get("issn", [])[:1]:
        lines.append(f"SN  - {issn}")
    if data.get("lc_classification"):
        lines.append(f"CN  - {data['lc_classification']}")
    if data.get("dewey_classification"):
        lines.append(f"CN  - DDC: {data['dewey_classification']}")
    # Include LCSH as keywords
    lcsh = data.get("subjects", {}).get(LCSH, [])
    for term in lcsh:
        lines.append(f"KW  - {term}")
    if data.get("summary"):
        lines.append(f"AB  - {data['summary']}")
    if data.get("oclc_number"):
        lines.append(f"AN  - OCLC:{data['oclc_number']}")
    if data.get("language"):
        lines.append(f"LA  - {data['language']}")
    for url in data.get("urls", [])[:1]:
        # Strip label prefix if present
        u = url.split(": ", 1)[-1] if ": " in url else url
        lines.append(f"UR  - {u}")
    lines.append("ER  - ")
    return "\n".join(lines)


# What LaTeX reads as a command or a marker, and what to write in its place
_BIBTEX_ESCAPES = {
    "\\": "\\textbackslash{}",
    "{": "\\{",
    "}": "\\}",
    "&": "\\&",
    "%": "\\%",
    "$": "\\$",
    "#": "\\#",
    "_": "\\_",
    "~": "\\textasciitilde{}",
    "^": "\\textasciicircum{}",
}

_LONE_BRACES = {"{": r"\textbraceleft{}", "}": r"\textbraceright{}"}


def _lone_braces(text: str) -> set:
    r"""The positions of the braces in a text that have no partner.

    BibTeX counts braces even after a backslash, so "\{" on its own would leave
    the field open and "\}" would close it early: either way the rest of the
    file is misread.
    """
    lone, opened = set(), []
    for i, c in enumerate(text):
        if c == "{":
            opened.append(i)
        elif c == "}":
            if opened:
                opened.pop()
            else:
                lone.add(i)
    lone.update(opened)
    return lone


def _bibtex_escape(text: str) -> str:
    r"""Text made safe for a BibTeX field.

    Paired braces become \{ and \}; a brace with no partner becomes a command.
    """
    lone = _lone_braces(text)
    return "".join(_LONE_BRACES[c] if i in lone else _BIBTEX_ESCAPES.get(c, c) for i, c in enumerate(text))


# Letters that do not decompose into a plain letter and an accent
_ASCII_LETTERS = str.maketrans({
    "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ø": "o", "Ø": "O",
    "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th", "ı": "i",
})


def _ascii_letters(text: str) -> str:
    """The plain letters and digits of a text, for a citation key."""
    decomposed = unicodedata.normalize("NFKD", text.translate(_ASCII_LETTERS))
    return re.sub(r"[^A-Za-z0-9]", "", decomposed)


def _key_suffix(n: int) -> str:
    """a, b, … z, aa, ab, …"""
    s = ""
    while n >= 0:
        s = chr(97 + n % 26) + s
        n = n // 26 - 1
    return s


def _bibtex_keys(records: list[dict]) -> list[str]:
    """A citation key for each record: first creator's family name and year, "Austen2009".

    Only plain letters and digits go in, because a comma, a brace or a space in
    a key breaks the entry it heads, and WorldCat writes dates such as "©2009."
    and "DL 2013, cop. 2009". The year is the one the entry's year field gets
    (see _year); a record without one gets "nd", and one without a creator
    "unknown". No two keys are the same whatever their case (BibTeX does not
    tell "Lee2020" from "lee2020", and drops the second of a pair): one that
    is taken gets a, b, c… after it.
    """
    used: set[str] = set()
    keys = []
    for data in records:
        author = data.get("main_author") or ""
        family = author.split(",")[0] if "," in author else (author.split() or [""])[0]
        base = (_ascii_letters(family)[:40] or "unknown") + (_year(str(data.get("date") or "")) or "nd")
        key, n = base, 0
        while key.lower() in used:
            key = base + _key_suffix(n)
            n += 1
        used.add(key.lower())
        keys.append(key)
    return keys


def _record_to_bibtex(data: dict, key: Optional[str] = None) -> str:
    """Convert a parsed record to BibTeX format.

    `key` is the entry's citation key; left out, it is the record's own (see
    _bibtex_keys). A file of several records passes each one's key, so that no
    two entries share one.
    """
    if key is None:
        key = _bibtex_keys([data])[0]
    data = _for_export(data)
    bib_type = "article" if data.get("issn") else "book"

    fields: list[tuple[str, str]] = []
    if data.get("title"):
        fields.append(("title", data["title"]))
    authors = []
    if data.get("main_author"):
        authors.append(data["main_author"])
    authors.extend(data.get("added_authors", []))
    if authors:
        fields.append(("author", " and ".join(authors)))
    if data.get("publisher"):
        fields.append(("publisher", data["publisher"]))
    if data.get("pub_place"):
        fields.append(("address", data["pub_place"]))
    if data.get("date"):
        fields.append(("year", data["date"]))
    if data.get("edition"):
        fields.append(("edition", data["edition"]))
    for isbn in data.get("isbn", [])[:1]:
        fields.append(("isbn", isbn))
    for issn in data.get("issn", [])[:1]:
        fields.append(("issn", issn))
    if data.get("lc_classification"):
        fields.append(("note", f"LC: {data['lc_classification']}"))
    lcsh = data.get("subjects", {}).get(LCSH, [])
    if lcsh:
        fields.append(("keywords", "; ".join(lcsh)))
    if data.get("summary"):
        ab = data["summary"]
        if len(ab) > 500:
            ab = ab[:500] + "..."
        fields.append(("abstract", ab))

    lines = [f"@{bib_type}{{{key},"]
    for name, value in fields:
        lines.append(f"  {name} = {{{_bibtex_escape(str(value))}}},")
    lines.append("}")
    return "\n".join(lines)


# ── Store last search results for export ─────────────────────────────────

_last_results: list[dict] = []


# ── Tools ────────────────────────────────────────────────────────────────

@mcp.tool()
async def worldcat_search(
    query: str,
    search_type: str = "keyword",
    count: int = 10,
    start: int = 1,
    frbrGrouping: str = "on",
) -> str:
    """
    Search WorldCat for books, journals, articles, and other library materials worldwide.

    Returns brief records with title, author, publication info, LC Classification,
    Dewey Decimal, ISBN, LCSH subject headings, and OCLC number. Results that share
    an ISBN but have different OCLC numbers are flagged as possible duplicate records.

    Args:
        query: Search terms. For keyword/title/author/subject searches, provide
               natural language terms. For ISBN/ISSN/OCLC searches, provide the
               identifier. For advanced, provide a raw CQL query.
        search_type: One of: keyword, title, author, subject, isbn, issn, oclc, advanced
                     - keyword: searches all fields (srw.kw)
                     - title: searches title field (srw.ti)
                     - author: searches author field (srw.au)
                     - subject: searches LCSH subject headings (srw.su)
                     - isbn: searches by ISBN (srw.bn)
                     - issn: searches by ISSN (srw.in)
                     - oclc: searches by OCLC number (srw.no)
                     - advanced: pass a raw CQL query (e.g. 'srw.ti="climate change" AND srw.su="policy"')
        count: Number of results to return (max 100, default 10)
        start: Position of the first result to return, counting from 1 (default 1)
        frbrGrouping: "on" to group editions together, "off" for individual records (default "on")
    """
    global _last_results

    type_map = {
        "keyword": lambda q: q,
        "title":   lambda q: f"ti:{q}",
        "author":  lambda q: f"au:{q}",
        "subject": lambda q: f"su:{q}",
        "isbn":    lambda q: f"bn:{q}",
        "issn":    lambda q: f"in:{q}",
        "oclc":    lambda q: f"no:{q}",
        "advanced": lambda q: q,
    }
    builder = type_map.get(search_type, type_map["keyword"])
    api_query = builder(query)
    limit, offset = _page_params(count, start)
    start = offset

    params = {
        "q": api_query,
        "limit": limit,
        "offset": offset,
        "groupRelatedEditions": "true" if frbrGrouping == "on" else "false",
    }

    try:
        data = await _get_json("/bibs", params)

        total = data.get("numberOfRecords", 0)
        records = data.get("bibRecords", [])

        if not records:
            _last_results = []
            return f"No results found for: {query}"

        parsed = [_parse_bib_record(r) for r in records]
        _last_results = parsed

        header = f"WorldCat Search: {total} total results, showing {len(parsed)} (from record {start})\n"
        header += f"Query: {api_query}\n"
        header += "=" * 60 + "\n\n"
        return header + _format_results(parsed, start)

    except httpx.HTTPStatusError as e:
        return f"WorldCat API error: {e.response.status_code} -- {e.response.text[:500]}"
    except Exception as e:
        return _failure(e)


@mcp.tool()
async def worldcat_get_record(oclc_number: str) -> str:
    """
    Retrieve a full bibliographic record from WorldCat by OCLC number.

    Returns comprehensive metadata including:
    - Title, author, contributors
    - Publication information (publisher, place, date)
    - Physical description (pages, dimensions)
    - Library of Congress Classification
    - NLM Classification (medical works)
    - Dewey Decimal Classification
    - LCCN, ISBN, ISSN, and other identifiers
    - Library of Congress Subject Headings (LCSH) - topical, geographic, personal, corporate
    - Genre/Form terms
    - Chronological subject terms
    - Uncontrolled keywords
    - Series information
    - Notes, bibliography, contents
    - Summary/abstract
    - Content/Media/Carrier types (RDA)
    - Online access URLs

    Args:
        oclc_number: The OCLC control number (e.g. "1234567890")
    """
    try:
        oclc_clean = oclc_number.strip()
        data = await _get_json("/bibs", {"q": f"no:{oclc_clean}", "limit": 1})

        records = data.get("bibRecords", [])
        if not records:
            return f"No record found for OCLC number: {oclc_number}"

        parsed = _parse_bib_record(records[0])
        return _format_full(parsed)

    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            return f"No record found for OCLC number: {oclc_number}"
        return f"WorldCat API error: {e.response.status_code} -- {e.response.text[:500]}"
    except Exception as e:
        return _failure(e)


@mcp.tool()
async def worldcat_get_editions(oclc_number: str, count: int = 10) -> str:
    """
    Get other editions and formats of a work from WorldCat.

    Useful for finding different editions (hardcover, paperback, ebook, audiobook),
    translations, or reprints of the same work. Editions that share an ISBN but have
    different OCLC numbers are flagged as possible duplicate records.

    Args:
        oclc_number: The OCLC control number of the work
        count: Maximum number of editions to return (max 100, default 10)
    """
    try:
        oclc_clean = oclc_number.strip()
        # Search with grouping off to find individual editions
        data = await _get_json("/bibs", {
            "q": f"no:{oclc_clean}",
            "limit": 1,
        })

        records = data.get("bibRecords", [])
        if not records:
            return f"No record found for OCLC number: {oclc_number}"

        rec = records[0]
        title = _get_title(rec)
        author = _get_primary_creator(rec)

        # Search for the same title+author with grouping off
        search_q = f'ti:"{title}"'
        if author:
            last = author.split(",")[0].strip()
            search_q += f" AND au:{last}"

        edition_data = await _get_json("/bibs", {
            "q": search_q,
            "limit": _page_params(count, 1)[0],
            "groupRelatedEditions": "false",
        })

        edition_records = edition_data.get("bibRecords", [])
        if not edition_records:
            return f"No other editions found for OCLC number: {oclc_number}"

        parsed = [_parse_bib_record(r) for r in edition_records]
        total = edition_data.get("numberOfRecords", len(parsed))

        header = f"Editions for OCLC {oclc_number}: {total} total, showing {len(parsed)}\n"
        header += "=" * 60 + "\n\n"
        return header + _format_results(parsed, 1)

    except httpx.HTTPStatusError as e:
        return f"WorldCat API error: {e.response.status_code} -- {e.response.text[:500]}"
    except Exception as e:
        return _failure(e)


@mcp.tool()
async def worldcat_get_citations(oclc_number: str, format: str = "all") -> str:
    """
    Get formatted citations for a WorldCat record in standard citation styles.

    Returns citations in APA, Chicago, Harvard, MLA, and Turabian formats.
    The title, place, publisher and year are given without the catalogue's
    punctuation: "©2009." is 2009, and the title stops before "/ by Jane Austen.".

    Args:
        oclc_number: The OCLC control number
        format: Citation style - "apa", "chicago", "harvard", "mla", "turabian", or "all" (default)
    """
    try:
        oclc_clean = oclc_number.strip()
        data = await _get_json("/bibs", {"q": f"no:{oclc_clean}", "limit": 1})

        records = data.get("bibRecords", [])
        if not records:
            return f"No record found for OCLC number: {oclc_number}"

        # Without the catalogue's marks: "©2009." is 2009, and "New York :" is New York
        parsed = _for_export(_parse_bib_record(records[0]))
        title = parsed.get("title", "Untitled")
        author = parsed.get("main_author", "")
        publisher = parsed.get("publisher", "")
        pub_place = parsed.get("pub_place", "")
        year = parsed.get("date") or "n.d."

        author_last = author.split(",")[0].strip() if "," in author else author
        author_first = author.split(",")[1].strip() if "," in author else ""
        author_apa = f"{author_last}, {author_first[0]}." if author_first else author_last
        author_mla = f"{author_last}, {author_first}" if author_first else author_last
        author_chicago = author_mla

        styles = ["apa", "chicago", "harvard", "mla", "turabian"] if format == "all" else [format]
        results = []

        for style in styles:
            if style == "apa":
                cite = f"{author_apa} ({year}). *{title}*. {publisher}."
            elif style == "chicago":
                cite = f"{author_chicago}. *{title}*. {pub_place}: {publisher}, {year}."
            elif style == "harvard":
                cite = f"{author_last}, {author_first[0] + '.' if author_first else ''} ({year}) *{title}*. {pub_place}: {publisher}."
            elif style == "mla":
                cite = f"{author_mla}. *{title}*. {publisher}, {year}."
            elif style == "turabian":
                cite = f"{author_chicago}. *{title}*. {pub_place}: {publisher}, {year}."
            else:
                continue
            results.append(f"{style.upper()}:\n{cite}")

        header = f"Citations for OCLC {oclc_number}\n"
        header += "=" * 60 + "\n\n"
        return header + "\n\n".join(results)

    except httpx.HTTPStatusError as e:
        return f"WorldCat API error: {e.response.status_code} -- {e.response.text[:500]}"
    except Exception as e:
        return _failure(e)


@mcp.tool()
async def worldcat_search_by_subject(
    subject: str,
    count: int = 10,
    start: int = 1,
) -> str:
    """
    Search WorldCat specifically by Library of Congress Subject Headings (LCSH).

    Use standard LCSH form with subdivisions separated by "--".
    Examples:
        - "Climate change"
        - "African Americans -- History"
        - "Machine learning"
        - "United States -- Foreign relations -- China"

    Args:
        subject: LCSH subject heading or topical term
        count: Number of results (max 100, default 10)
        start: Position of the first result, counting from 1 (default 1)
    """
    return await worldcat_search(
        query=subject,
        search_type="subject",
        count=count,
        start=start,
    )


@mcp.tool()
async def worldcat_export_ris() -> str:
    """
    Export the most recent worldcat_search results as RIS format.
    Save output as a .ris file and import into Zotero: File -> Import.

    Fields are written without the catalogue's punctuation: the year alone
    ("©2009." is 2009), the title without the "/ by Jane Austen." that follows
    it, and places, publishers, names and subject headings without the marks
    that close them ("New York :" is New York).
    """
    if not _last_results:
        return "No results to export. Run worldcat_search first."
    records = [_record_to_ris(data) for data in _last_results]
    count = len(records)
    return f"RIS Export ({count} records) -- Save as .ris and import into Zotero:\n\n" + "\n\n".join(records)


@mcp.tool()
async def worldcat_export_bibtex() -> str:
    """
    Export the most recent worldcat_search results as BibTeX format.

    Fields are written without the catalogue's punctuation: the year alone
    ("©2009." is 2009), the title without the "/ by Jane Austen." that follows
    it, and places, publishers, names and subject headings without the marks
    that close them ("New York :" is New York).
    Characters LaTeX reads as commands (&, %, _, #, $ and braces) are escaped.
    Each entry has its own citation key: the first creator's family name and
    the year ("Austen2009"), with a, b, c… added where two would be the same.
    """
    if not _last_results:
        return "No results to export. Run worldcat_search first."
    # Each entry gets its own key: two with the same key and BibTeX keeps only the first
    keys = _bibtex_keys(_last_results)
    records = [_record_to_bibtex(data, key) for data, key in zip(_last_results, keys)]
    count = len(records)
    return f"BibTeX Export ({count} records):\n\n" + "\n\n".join(records)


# ── Run ──────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run()
