# WorldCat MCP Server

An MCP (Model Context Protocol) server for searching [WorldCat](https://www.worldcat.org/), the world's largest library catalog — 500M+ records from 100,000+ libraries worldwide.

Built with [FastMCP](https://github.com/modelcontextprotocol/python-sdk) and the WorldCat Discovery API v2.

## Tools

| Tool | Description |
|------|-------------|
| `worldcat_search` | Search by keyword, title, author, subject, ISBN, ISSN, OCLC number, or advanced CQL |
| `worldcat_get_record` | Get full bibliographic record with LCSH, LC/Dewey classification, physical description |
| `worldcat_get_editions` | Find other editions and formats of a work (hardcover, ebook, translations) |
| `worldcat_get_citations` | Get formatted citations in APA, Chicago, Harvard, MLA, and Turabian |
| `worldcat_search_by_subject` | Search specifically by Library of Congress Subject Headings |
| `worldcat_export_ris` | Export results as RIS (for Zotero, EndNote, etc.) |
| `worldcat_export_bibtex` | Export results as BibTeX |

### BibTeX export

- Characters LaTeX reads as commands (`&`, `%`, `_`, `#`, `$` and braces) are escaped, so a publisher such as "Wiley & Sons" no longer stops a LaTeX run.
- Each entry has its own citation key: the first creator's family name and the year, in plain letters and digits (`Austen2009`). WorldCat writes dates such as `©2009.` and `DL 2013, cop. 2009`; only the year goes into the key. Entries that would share a key get `a`, `b`, `c`… after it, because BibTeX keeps only the first of two entries with the same key.

## Rich metadata

Records include:
- Library of Congress Subject Headings (LCSH)
- LC Classification and Dewey Decimal numbers
- Physical descriptions, edition statements
- Publisher, place, and date
- ISBN, ISSN, LCCN, OCLC numbers
- Summaries/abstracts and table of contents
- Online access URLs
- Edition counts across libraries

## Possible duplicate records

When results on the same page share an ISBN but have different OCLC numbers, `worldcat_search`, `worldcat_search_by_subject` and `worldcat_get_editions` flag them. Each such record gets a "Same ISBN as result …" line, and a summary follows the results. ISBN-10 and ISBN-13 forms of one number count as the same ISBN.

A shared ISBN often means one item catalogued twice, such as a brief e-book vendor record beside a full one, so a library's holdings may sit on either record. Publishers sometimes reuse an ISBN, so compare the two full records before treating them as one.

## Setup

### 1. Get WorldCat API credentials

You need a WSKey with `wcapi` scope from the [OCLC Developer Network](https://platform.worldcat.org/wskey/). Institutional access through a library is typically required.

### 2. Install

```bash
pip install worldcat-mcp-server
```

Or install from source:

```bash
cd worldcat-mcp-server
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Add to Claude Desktop

Add this to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "worldcat": {
      "command": "uvx",
      "args": ["worldcat-mcp-server"],
      "env": {
        "WORLDCAT_API_KEY": "your-wskey",
        "WORLDCAT_API_SECRET": "your-wskey-secret"
      }
    }
  }
}
```

If you installed from source, run that copy instead:

```json
{
  "mcpServers": {
    "worldcat": {
      "command": "/path/to/worldcat-mcp-server/venv/bin/python",
      "args": ["/path/to/worldcat-mcp-server/server.py"],
      "env": {
        "WORLDCAT_API_KEY": "your-wskey",
        "WORLDCAT_API_SECRET": "your-wskey-secret"
      }
    }
  }
}
```

Or if using Claude Code CLI:

```bash
claude mcp add worldcat \
  uvx worldcat-mcp-server \
  -e WORLDCAT_API_KEY=your-wskey \
  -e WORLDCAT_API_SECRET=your-wskey-secret
```

## Usage examples

- "Search WorldCat for books on the history of jazz"
- "Find the full record for OCLC number 1234567890"
- "What other editions exist for this book?"
- "Get an APA citation for this WorldCat record"
- "Search by LCSH subject heading 'African Americans -- History'"
- "Are any of these results duplicate records of the same book?"
- "Export these results as RIS for Zotero"

## License

MIT

<!-- mcp-name: io.github.SMABoundless/worldcat -->
