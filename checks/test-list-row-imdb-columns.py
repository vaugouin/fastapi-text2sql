#!/usr/bin/env python3
"""Offline check: every movie and series list row of the entity endpoints carries its IMDb
identifier, rating and vote count.

    uv run --no-project checks/test-list-row-imdb-columns.py

A web front prints the IMDb rating and links the IMDb page on each row of a list, so a list
SELECT that names the weighted rating without the three IMDb columns is a row the front
cannot draw. Reads main.py as text, no database.
- each one-line list SELECT (movie, series) names ID_IMDB, IMDB_RATING, IMDB_VOTES
- a GROUP BY that lists the row's columns lists the three new ones too (strict SQL mode)
- the movement lists break a DISPLAY_ORDER tie on the date, most recent first
"""
import re
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
checks = 0


def ok(condition, label):
    global checks
    assert condition, label
    checks += 1


for alias, first in (("m", "ID_MOVIE"), ("s", "ID_SERIE")):
    rows = re.findall(rf"SELECT {alias}\.{first}, [^\n]*{alias}\.IMDB_RATING_WEIGHTED,[^\n]*", SRC)
    ok(len(rows) >= 18, f"{first}: list SELECTs found")
    wanted = f"{alias}.ID_IMDB, {alias}.IMDB_RATING, {alias}.IMDB_VOTES,"
    for row in rows:
        ok(wanted in row, f"IMDb columns in: {row.strip()[:80]}")
    for group in re.findall(rf"GROUP BY {alias}\.{first},[^\n]*", SRC):
        ok(wanted in group, f"IMDb columns in: {group.strip()[:80]}")

ok("ORDER BY mm.DISPLAY_ORDER ASC, m.DAT_RELEASE DESC, m.ID_MOVIE ASC" in SRC, "movement movies: date tie-break")
ok("ORDER BY sm.DISPLAY_ORDER ASC, s.DAT_FIRST_AIR DESC, s.ID_SERIE ASC" in SRC, "movement series: date tie-break")

print(f"OK: {checks} checks")
