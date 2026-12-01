#!/usr/bin/env python3
"""Offline checks for GET /wikipedia/{qid} (wikipedia_block.py), with a fake cursor.

    uv run --no-project checks/test-wikipedia-block.py

No database: the cursor answers each query from fixtures, keyed on the table the query reads.
- sections in the requested language only, Markdown left as the crawler wrote it (links by
  title, not rewritten), footnotes attached by section, plain text for an unconverted section
- link map: read-model page (person before movie before series), None for a date or a red
  link, nothing for any other title; skipped when no section is Markdown
- page credit, absent for a removed article
- mentions: three kinds per direction, the per-kind limits, the source cap, French titles
- the route in main.py validates the QID and runs off the event loop
"""
import datetime
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import wikipedia_block as wb  # noqa: E402

checks = 0


def ok(condition, label):
    global checks
    assert condition, label
    checks += 1


class FakeCursor:
    def __init__(self, fixtures):
        self.fixtures = fixtures
        self.rows = []
        self.log = []

    def execute(self, sql, params=()):
        flat = " ".join(sql.split())
        self.log.append((flat, tuple(params)))
        self.rows = []
        for key, answer in self.fixtures:
            if key in flat:
                self.rows = list(answer(flat, tuple(params)) if callable(answer) else answer)
                return

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


T1 = datetime.datetime(2026, 11, 1, 10, 0, 0)
T2 = datetime.datetime(2026, 11, 5, 12, 0, 0)
SECTIONS = [
    {"TITLE": "Intro", "CONTENT": "Alien is a film.", "CONTENT_MD": "**Alien** is a film by [Ridley Scott](Ridley_Scott).",
     "DISPLAY_ORDER": 0, "TIM_UPDATED": T1},
    {"TITLE": "Plot", "CONTENT": "The crew wakes.", "CONTENT_MD": None, "DISPLAY_ORDER": 1, "TIM_UPDATED": T2},
    {"TITLE": "References", "CONTENT": "1. x", "CONTENT_MD": "  ", "DISPLAY_ORDER": 2, "TIM_UPDATED": T1},
]
REFERENCES = [
    {"SECTION_DISPLAY_ORDER": 0, "LABEL": "1", "URL": "https://example.org/a", "TITLE": "A", "REFERENCE_TEXT": "A, 1979"},
    {"SECTION_DISPLAY_ORDER": 0, "LABEL": "2", "URL": None, "TITLE": None, "REFERENCE_TEXT": "B"},
    {"SECTION_DISPLAY_ORDER": 1, "LABEL": "3", "URL": None, "TITLE": None, "REFERENCE_TEXT": "never shown: text section"},
]
LINKS = [
    {"TARGET_TITLE": "Ridley Scott", "IS_DATE": 0, "IS_REDLINK": 0, "TARGET_ID_WIKIDATA": "Q100"},
    {"TARGET_TITLE": "Ridley_Scott", "IS_DATE": 0, "IS_REDLINK": 0, "TARGET_ID_WIKIDATA": "Q100"},
    {"TARGET_TITLE": "Blade Runner", "IS_DATE": 0, "IS_REDLINK": 0, "TARGET_ID_WIKIDATA": "Q184843"},
    {"TARGET_TITLE": "25 mai", "IS_DATE": 1, "IS_REDLINK": 0, "TARGET_ID_WIKIDATA": "Q2550"},
    {"TARGET_TITLE": "Lost film", "IS_DATE": 0, "IS_REDLINK": 1, "TARGET_ID_WIKIDATA": None},
    {"TARGET_TITLE": "Science fiction", "IS_DATE": 0, "IS_REDLINK": 0, "TARGET_ID_WIKIDATA": "Q24925"},
    {"TARGET_TITLE": "No item", "IS_DATE": 0, "IS_REDLINK": 0, "TARGET_ID_WIKIDATA": None},
]


def by_qid(table):
    return lambda sql, params: [dict(row) for row in table if row["ID_WIKIDATA"] in params]


def mentions(sql, params):
    if "TARGET_ID_WIKIDATA = %s AND LANG" in sql:   # backward
        return [{"KIND": "movie", "ID": 78, "LABEL": "Blade Runner", "YEAR1": 1982, "YEAR2": None, "TOTAL": 312}]
    return [{"KIND": "person", "ID": 578, "LABEL": " Ridley Scott ", "YEAR1": 1937, "YEAR2": None, "TOTAL": 1},
            {"KIND": "movie", "ID": 78, "LABEL": "Blade Runner", "YEAR1": 1982, "YEAR2": None, "TOTAL": 1}]


fixtures = [
    ("FROM T_WC_WIKIPEDIA_PAGE_LANG_SECTION", SECTIONS),
    ("FROM T_WC_WIKIPEDIA_PAGE_LANG_REFERENCE", REFERENCES),
    ("UNION ALL", mentions),
    ("SELECT DISTINCT TARGET_TITLE", LINKS),
    ("FROM T_WC_T2S_PERSON WHERE ID_WIKIDATA IN", by_qid([{"ID_WIKIDATA": "Q100", "ID": 578}])),
    ("FROM T_WC_T2S_MOVIE WHERE ID_WIKIDATA IN", by_qid([{"ID_WIKIDATA": "Q100", "ID": 1}, {"ID_WIKIDATA": "Q184843", "ID": 78}])),
    ("FROM T_WC_T2S_SERIE WHERE ID_WIKIDATA IN", []),
    ("FROM T_WC_WIKIPEDIA_PAGE_LANG WHERE", [{"WIKIPEDIA_PAGE_TITLE": "Alien (film)", "WIKIPEDIA_PAGE_URL": ""}]),
]
cur = FakeCursor(fixtures)
out = wb.fetch_block(cur, "Q103569", "fr-FR")

ok(out["id_wikidata"] == "Q103569" and out["ui_language"] == "fr", "envelope, language normalized")
ok([s["format"] for s in out["sections"]] == ["md", "text", "text"], "format per section, blank Markdown is text")
ok(out["sections"][0]["content"] == "**Alien** is a film by [Ridley Scott](Ridley_Scott).", "Markdown links not rewritten")
ok([r["label"] for r in out["sections"][0]["references"]] == ["1", "2"], "footnotes of the section")
ok(out["sections"][1]["references"] == [] and out["sections"][1]["content"] == "The crew wakes.", "text section has no footnote")
ok(out["sections"][2]["title"] == "References", "reference sections are served, hiding is the front's choice")
ok(out["updated_at"] == "2026-11-05 12:00:00", "latest section update")
ok([x["updated_at"] for x in out["sections"]] == ["2026-11-01 10:00:00", "2026-11-05 12:00:00", "2026-11-01 10:00:00"],
   "each section carries its own update, for a front that hides some")
ok(out["links"]["Ridley Scott"] == {"type": "person", "id": 578} and out["links"]["Ridley_Scott"] == {"type": "person", "id": 578},
   "person before movie, every title of the QID")
ok(out["links"]["Blade Runner"] == {"type": "movie", "id": 78}, "movie page")
ok(out["links"]["25 mai"] is None and out["links"]["Lost film"] is None and "25 mai" in out["links"], "date and red link lose their link")
ok("Science fiction" not in out["links"] and "No item" not in out["links"], "other titles go to Wikipedia")
ok(out["page"] == {"lang": "fr", "title": "Alien (film)", "url": ""}, "page credit, URL left to the front")
ok(out["mentions"]["forward"][0] == {"KIND": "person", "ID": 578, "LABEL": "Ridley Scott", "YEAR1": 1937, "YEAR2": None, "TOTAL": 1},
   "mention row, the renderer's columns")
ok(out["mentions"]["backward"][0]["TOTAL"] == 312, "backward total")

section_query = next((sql, params) for sql, params in cur.log if "PAGE_LANG_SECTION" in sql)
ok(section_query[1] == ("Q103569", "fr") and "COALESCE(DELETED, 0) = 0" in section_query[0], "requested language only, no deleted row")
ok(sum(1 for sql, _ in cur.log if "PAGE_LANG_SECTION" in sql) == 1, "no English fallback")
forward = next((sql, params) for sql, params in cur.log if "UNION ALL" in sql and "IS_DATE = 0" in sql)
backward = next((sql, params) for sql, params in cur.log if "UNION ALL" in sql and "IS_DATE = 0" not in sql)
ok(forward[0].count("LIMIT 60") == 3 and forward[0].count("ORDER BY x.SORTKEY") == 3, "forward: 60 per kind, order of appearance")
ok(backward[0].count("LIMIT 40") == 3 and backward[0].count("LIMIT 20000") == 3 and "POPULARITY DESC" in backward[0],
   "backward: 40 per kind, capped source, most popular first")
ok(forward[1] == ("Q103569", "fr") * 0 + ("Q103569", "fr", "Q103569") * 3, "three parameters per kind")
ok("MOVIE_TITLE_FR" in forward[0] and "SERIE_TITLE_FR" in forward[0], "French titles in French")
ok(forward[0].count("COALESCE(p.ADULT,0) = 0") == 1 and forward[0].count("DELETED,0) = 0") == 3, "adult and deleted rows left out")

# English titles, a page of plain text (no link map read), a removed article
plain = FakeCursor([
    ("FROM T_WC_WIKIPEDIA_PAGE_LANG_SECTION", [SECTIONS[1]]),
    ("UNION ALL", []),
    ("FROM T_WC_WIKIPEDIA_PAGE_LANG WHERE", []),
])
out = wb.fetch_block(plain, "Q1", "en")
ok(out["links"] == {} and not any("SELECT DISTINCT TARGET_TITLE" in sql for sql, _ in plain.log), "no link map without Markdown")
ok(not any("PAGE_LANG_REFERENCE" in sql for sql, _ in plain.log), "no footnote read without Markdown")
ok(out["page"] is None, "removed article is not credited")
ok(not any("MOVIE_TITLE_FR" in sql for sql, _ in plain.log), "English titles in English")
page_query = next(sql for sql, _ in plain.log if "FROM T_WC_WIKIPEDIA_PAGE_LANG WHERE" in sql)
ok("PAGE_EXISTS = 1" in page_query, "PAGE_EXISTS filter")

empty = FakeCursor([])
out = wb.fetch_block(empty, "Q2", "en")
ok(out["sections"] == [] and out["updated_at"] == "" and out["mentions"] == {"forward": [], "backward": []}, "entity without article")

# ---------------------------------------------------------------- the route
SRC = (ROOT / "main.py").read_text(encoding="utf-8")
ok("import wikipedia_block" in SRC, "module imported")
route = SRC[SRC.index('@app.get("/wikipedia/{qid}"'):]
route = route[:route.index("\n\n\n")]
ok("is_qid(qid)" in route and "status_code=400" in route, "route validates the QID")
ok("asyncio.to_thread(_wikipedia_block_response" in route and "Depends(get_api_key)" in route, "off the event loop, behind the key")

print(f"OK: {checks} checks")
