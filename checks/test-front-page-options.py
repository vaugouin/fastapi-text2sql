#!/usr/bin/env python3
"""Offline check: the two request options a web front needs to draw a whole record page.

    uv run --no-project checks/test-front-page-options.py

Extracts the functions from main.py by name and runs them alone, no database, no server.
- fr_columns=keep leaves the <COL>_FR keys beside the localized base; without it they go
- an HTTP caller may ask up to 5000 rows a page; the MCP helper stays at 200
"""
import contextvars
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
checks = 0


def ok(condition, label):
    global checks
    assert condition, label
    checks += 1


def block(start, end):
    return SRC[SRC.index(start):SRC.index(end, SRC.index(start))]


ns = {"contextvars": contextvars}
exec(block("_KEEP_FR_COLUMNS = ", "\ndef apply_localized_main_image"), ns)
exec(block("COLLECTION_ROWS_PER_PAGE_DEFAULT = ", "\ndef _paginate_collection"), ns)
row = lambda: {"DESCRIPTION": "dolby", "DESCRIPTION_FR": "dolby fr", "NAME": "a", "NAME_FR": ""}

ok(ns["localize_row"](row(), "en") == {"DESCRIPTION": "dolby", "NAME": "a"}, "en: FR keys removed")
ok(ns["localize_row"](row(), "fr") == {"DESCRIPTION": "dolby fr", "NAME": "a"}, "fr: collapsed, empty FR falls back")
ns["_KEEP_FR_COLUMNS"].set(True)
ok(ns["localize_row"](row(), "en") == row(), "keep, en: row untouched")
ok(ns["localize_row"](row(), "fr") == {"DESCRIPTION": "dolby fr", "DESCRIPTION_FR": "dolby fr", "NAME": "a", "NAME_FR": ""}, "keep, fr: base localized, FR kept")
ok('query.get("fr_columns", [""])[-1] == "keep"' in SRC, "option read from the query string on every request")

params = ns["_collection_page_params"]
ok(params(1, 5000)[1] == 5000, "5000 rows accepted")
ok(params(1, 999999)[1] == 5000, "clamped at 5000")
ok(params(3, 200) == (3, 200, 200, 400), "offset of page 3")
ok(params(0, 0)[:2] == (1, 50), "defaults")
ok("min(int(rows_per_page), COLLECTION_ROWS_PER_PAGE_MAX_MCP)" in SRC and ns["COLLECTION_ROWS_PER_PAGE_MAX_MCP"] == 200, "MCP stays at 200")

# --- row_detail=card, sort=popularity, generated card ---------------------------------------
exec(block("_CARD_SOURCES = ", "\nclass TextExpr"), ns)


class FakeCursor:
    """Answers each query from the table its FROM names; records what was asked."""

    def __init__(self, answers, fail=False):
        self.answers, self.fail, self.asked, self.rows = answers, fail, [], []

    def execute(self, sql, params=()):
        if self.fail:
            raise RuntimeError("no such table")
        self.asked.append(" ".join(sql.split()))
        self.rows = next((rows for marker, rows in self.answers if marker in self.asked[-1]), [])

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


cur = FakeCursor([
    ("FROM T_WC_T2S_MOVIE_LANG", [{"ID_MOVIE": 1, "OVERVIEW": "resume"}]),
    ("FROM T_WC_T2S_MOVIE_GENRE", [{"ID_MOVIE": 1, "GENRE_NAME": "Action"}, {"ID_MOVIE": 1, "GENRE_NAME": "Drama"}]),
    ("FROM T_WC_T2S_MOVIE WHERE", [{"ID_MOVIE": 1, "ORIGINAL_TITLE": "o1", "OVERVIEW": "summary"}, {"ID_MOVIE": 2, "ORIGINAL_TITLE": "o2", "OVERVIEW": None}]),
])
data = {"movies": [{"ID_MOVIE": 1}, {"ID_MOVIE": 2}], "persons": [{"ID_PERSON": 9}]}
ns["_attach_card_fields"](cur, data, {"movies": "movie", "persons": "person"}, None)
ok(cur.asked == [] and data["movies"][0] == {"ID_MOVIE": 1}, "without row_detail=card nothing is read or added")
ns["_attach_card_fields"](cur, data, {"movies": "movie", "persons": "person"}, "card")
ok(data["movies"][0] == {"ID_MOVIE": 1, "ORIGINAL_TITLE": "o1", "OVERVIEW": "summary", "OVERVIEW_FR": "resume", "GENRES": "|Action|Drama|"}, "card fields of a row")
ok(data["movies"][1] == {"ID_MOVIE": 2, "ORIGINAL_TITLE": "o2", "OVERVIEW": None, "OVERVIEW_FR": None, "GENRES": ""}, "no French overview, no genre")
ok(data["persons"] == [{"ID_PERSON": 9}] and len(cur.asked) == 3, "person rows untouched, three queries for the list")
ns["_KEEP_FR_COLUMNS"].set(False)
ok(ns["localize_row"](dict(data["movies"][0]), "fr")["OVERVIEW"] == "resume", "French overview collapses into OVERVIEW")

order = ns["_list_order"]
ok(order("popularity", "m", "ID_MOVIE", "x") == "m.POPULARITY DESC, m.ID_MOVIE ASC", "sort=popularity")
ok(order(None, "m", "ID_MOVIE", "x") == "x" and order("anything; DROP", "m", "ID_MOVIE", "x") == "x", "any other value keeps the endpoint's order")

card = ns["_synthetic_image_path"]
ok(card(FakeCursor([("T_WC_T2S_ENTITY_IMAGE", [{"IMAGE_PATH": " synthetic-images/genre/28.png "}])]), "genre", 28) == "synthetic-images/genre/28.png", "chosen card path")
ok(card(FakeCursor([]), "genre", 28) is None and card(FakeCursor([], fail=True), "genre", 28) is None, "no card, or no table: None")

# --- collection or list asked by its source record ------------------------------------------
lookup = ns["_source_record_id"]
found = FakeCursor([("FROM T_WC_T2S_COLLECTION WHERE COLLECTION_SOURCE", [{"ID_T2S_COLLECTION": 41}])])
ok(lookup(found, "T_WC_T2S_COLLECTION", "ID_T2S_COLLECTION", "COLLECTION_SOURCE", " Collection ", 10) == 41, "source id resolved to the read-model id")
ok(lookup(found, "T_WC_T2S_COLLECTION", "ID_T2S_COLLECTION", "COLLECTION_SOURCE", None, 10) == 10 and len(found.asked) == 1, "without record_source the id is unchanged, nothing read")
ok(lookup(FakeCursor([]), "T_WC_T2S_LIST", "ID_T2S_LIST", "LIST_SOURCE", "list", 10) == 0, "source record not copied: 0, which no row carries")
ok(SRC.index('@app.get("/characters/by-name"') > 0 and '"/receptions/{id}"' in SRC, "reception and character routes exist")

print(f"OK: {checks} checks")
