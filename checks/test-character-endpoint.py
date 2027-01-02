#!/usr/bin/env python3
"""Offline check of GET /characters/{id}: versions, performers, route order, registry, MCP tool.

    uv run --no-project checks/test-character-endpoint.py

The helpers are taken from main.py by name and run on a cursor that answers from fixed rows:
no database, no server.
"""
import ast
import re
import types
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
TREE = ast.parse(SRC)
FUNCS = {n.name: n for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
checks = 0


def ok(condition, label):
    global checks
    assert condition, label
    checks += 1


class Missing(Exception):
    pass


ns = {"vision_cache": types.SimpleNamespace(_is_missing_table_error=lambda e: isinstance(e, Missing))}
for node in TREE.body:
    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in (
            "CHARACTER_VERSION_WORKS",
            "_CHARACTERS_OF_IDS_SQL", "_CHARACTER_IDS_BY_ALIAS_SQL", "_CHARACTER_IDS_BY_CREDIT_SQL", "CHARACTER_CREDIT_MAX"):
        exec(ast.get_source_segment(SRC, node), ns)
for name in ("_rows_or_empty_if_missing", "_fetch_character_versions", "_attach_character_performers", "_fetch_characters_of_name"):
    exec(ast.get_source_segment(SRC, FUNCS[name]), ns)


class Cursor:
    """Answers a query by the first table name found in it; an exception value is raised."""

    def __init__(self, answers):
        self.answers, self.seen = answers, []

    def execute(self, sql, params=()):
        assert sql.count("%s") == len(params), "placeholders and parameters differ"
        self.seen.append(sql)
        self.rows = next(v for k, v in self.answers if k in sql)
        if isinstance(self.rows, Exception):
            raise self.rows

    def fetchall(self):
        return [dict(r) for r in self.rows]


ITEMS = [{"ID_WIKIDATA": "Q1", "ITEM_NAME": "Batman", "IS_MAIN": 1, "WORK_COUNT": 9, "TOP_MOVIES": "3,1,2,0,4,5", "TOP_SERIES": None},
         {"ID_WIKIDATA": "Q2", "ITEM_NAME": "Batman", "IS_MAIN": 0, "WORK_COUNT": 1, "TOP_MOVIES": "99,0", "TOP_SERIES": "50"}]
MOVIES = [{"ID_MOVIE": n, "MOVIE_TITLE": f"Film {n}"} for n in range(8)]
SERIES = [{"ID_SERIE": 50, "SERIE_TITLE": "Show"}]
versions_of = ns["_fetch_character_versions"]


def answers(items=ITEMS, movies=MOVIES):
    return Cursor([("T_WC_T2S_CHARACTER_ITEM", items), ("FROM T_WC_T2S_MOVIE", movies), ("FROM T_WC_T2S_SERIE", SERIES)])


cursor = answers()
got = versions_of(cursor, 7)
ok([v["ID_WIKIDATA"] for v in got] == ["Q1", "Q2"], "versions keep the order of the query")
ok([m["ID_MOVIE"] for m in got[0]["movies"]] == [3, 1, 2, 0, 4], "five works at most, in the stored order")
ok([m["ID_MOVIE"] for m in got[1]["movies"]] == [0], "a work shared by two versions is on both, a work no longer served is left out")
ok(got[0]["movies"][3] is not got[1]["movies"][0], "and is not one object, which the localization would share")
ok(got[0]["series"] == [] and got[1]["series"] == [{"ID_SERIE": 50, "SERIE_TITLE": "Show"}], "series")
ok(not any("TOP_" in k for v in got for k in v), "the stored id lists are not in the answer")
ok(len(cursor.seen) == 3 and not any("WIKIDATA_" in q.replace("ID_WIKIDATA", "") for q in cursor.seen), "three queries, none on a Wikidata table")
none = [dict(i, TOP_MOVIES=None, TOP_SERIES=None) for i in ITEMS]
ok([v["movies"] + v["series"] for v in versions_of(answers(items=none), 7)] == [[], []], "no stored work: versions without works")
ok(versions_of(answers(items=ITEMS[:1]), 7) == [], "a single item is not a version")
ok(versions_of(answers(items=Missing()), 7) == [], "no version table: no versions")
try:
    versions_of(answers(movies=ValueError("denied")), 7)
    ok(False, "another database error must be raised")
except ValueError:
    ok(True, "another database error is raised")

rows = [{"ID_MOVIE": 1}, {"ID_MOVIE": 2}]
cursor = Cursor([("T_WC_T2S_MOVIE_CHARACTER", [
    {"ID_WORK": 1, "ID_PERSON": 9, "PERSON_NAME": "A", "CAST_CHARACTER": "X", "IS_VOICE": 0}])])
ns["_attach_character_performers"](cursor, rows, 7, "ID_MOVIE")
ok(rows[0]["performers"] == [{"ID_PERSON": 9, "PERSON_NAME": "A", "CAST_CHARACTER": "X", "IS_VOICE": 0}], "performers")
ok(rows[1]["performers"] == [], "a work with no known actor carries an empty list")
ns["_attach_character_performers"](cursor, [], 7, "ID_SERIE")
ns["_attach_character_performers"](cursor, None, 7, "ID_SERIE")
ok(len(cursor.seen) == 1, "no query for an empty or absent list")

ok(0 < SRC.index('"/characters/by-name"') < SRC.index('@app.get("/characters/{id}"'), "by-name is matched before the id")
body = ast.get_source_segment(SRC, FUNCS["get_character"])
for name in ("movies", "series", "persons"):
    sql = re.search(rf'"{name}": \("""(.*?)"""', body, re.S).group(1)
    ok("COUNT(*) OVER() AS _TOTAL_COUNT" in sql and "LIMIT" not in sql and ";" not in sql, f"{name}: registry contract")
    ok(re.search(r"\.ID_(MOVIE|SERIE|PERSON) ASC\s*$", sql) is not None, f"{name}: unique tiebreaker")
    ok(f"'{name}'" in ast.get_source_segment(SRC, FUNCS["_mcp_get_character"]), f"{name}: named in the MCP tool")
by_name = ast.get_source_segment(SRC, FUNCS["get_character_by_name"])
ok('_fetch_characters_of_name(cursor, name)' in by_name and '"characters": characters' in by_name,
   "by-name gives the characters that bear the name")
of_name = ns["_fetch_characters_of_name"]
HERO = [{"ID_CHARACTER": 7, "CHARACTER_NAME": "Batman"}]
cursor = Cursor([("CHARACTER_ALIAS", HERO)])
ok(of_name(cursor, "Batman") == HERO and len(cursor.seen) == 1, "a name somebody bears does not read the credits")
ok(of_name(Cursor([("CHARACTER_ALIAS", []), ("PERSON_MOVIE", HERO)]), "Bruce Wayne / Batman") == HERO, "else the links of its credits")
ok(of_name(Cursor([("CHARACTER_ALIAS", []), ("PERSON_MOVIE", HERO * 4)]), "Self") == [], "a credit linked to many is not a name")
ok(of_name(Cursor([("CHARACTER_ALIAS", Missing()), ("PERSON_MOVIE", Missing())]), "X") == [], "no character tables: no characters")
print(f"{checks} checks passed")
