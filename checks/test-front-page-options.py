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

print(f"OK: {checks} checks")
