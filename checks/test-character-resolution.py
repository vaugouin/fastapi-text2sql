#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline battery for the resolution of a character name (FASTAPI-TEXT2SQL-444).

    uv run --no-project --with-requirements requirements.txt checks/test-character-resolution.py

No API, no database, no model: a cursor that answers from a small alias table held here.
It pins what `entity.plan_entity_resolutions` does with a `{{Character_nameN}}` under the
strategy declared in data/entity_resolution.json:

- a name of the alias table resolves to the ENGLISH name of its character, whatever the
  language of the alias ("Dark Vador" becomes 'Darth Vader'), in every branch of the SQL;
- an alias that is not resolvable is not in the lexicon at all (RESOLVE_NAME_NORM is NULL);
- the article is not part of the name ("le comte Dracula" is "comte Dracula");
- a misspelling is corrected only when the value matches no cast credit as typed: "Sherlok
  Holmes" becomes 'Sherlock Holmes', "Anna" is never turned into "Hanna";
- a name with no character entity is substituted as typed and flagged generic, never a raw
  fallback, so the SQL reads the cast credits spelled so;
- the SQL guard admits the three link tables and the derived-table shape of the prompt, and
  still refuses the alias table, which no generated query may read.
"""
import json
import os
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)
os.chdir(RACINE)

import entity  # noqa: E402
import generated_sql_guard  # noqa: E402
import rapidfuzz_query  # noqa: E402

with open(os.path.join(RACINE, "data", "entity_resolution.json"), encoding="utf-8") as f:
    CONFIG = json.load(f)
CHARACTER = next(e for e in CONFIG if e.get("placeholder_prefix") == "Character_name")

# ID_ROW, ALIAS_NAME, ID_CHARACTER, CHARACTER_WORK_COUNT, IS_RESOLVABLE
ALIAS_ROWS = [
    (1, "Darth Vader", 10, 40, 1),
    (2, "Dark Vador", 10, 40, 1),
    (3, "Sherlock Holmes", 20, 300, 1),
    (4, "Count Dracula", 30, 200, 1),
    (5, "comte Dracula", 30, 200, 1),
    (6, "Dracula", 30, 200, 1),
    (7, "Drake", 30, 200, 0),          # an alias of Dracula that many other roles bear
    (8, "The Joker", 40, 90, 1),
    (9, "Joker", 40, 90, 1),
    (10, "Hanna", 50, 3, 1),
    (11, "Q", 60, 25, 1),
    (12, "Q", 61, 9, 1),               # a second character named Q, with fewer works
]
CHARACTERS = {10: "Darth Vader", 20: "Sherlock Holmes", 30: "Dracula", 40: "The Joker", 50: "Hanna", 60: "Q", 61: "Q"}
# Cast credits as typed, by key (lowercase, letters and digits only): what today's SQL matches.
CREDIT_KEYS = {"anna", "drake", "joker", "philippe", "sherlockholmes"}


def _row(r):
    norm = rapidfuzz_query.normalize_name(r[1]) if r[4] else None
    return {"ID_ROW": r[0], "ALIAS_NAME": r[1], "RESOLVE_NAME_NORM": norm,
            "RESOLVE_NAME_KEY": norm.replace(" ", "") if norm else None,
            "ID_CHARACTER": r[2], "CHARACTER_WORK_COUNT": r[3]}


ROWS = [_row(r) for r in ALIAS_ROWS]


class Cursor:
    """Answers the queries of the RapidFuzz strategy from ROWS, CHARACTERS and CREDIT_KEYS."""

    def __init__(self, log):
        self.log = log
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args=None):
        self.log.append((sql, args))
        args = list(args or [])
        live = [r for r in ROWS if r["RESOLVE_NAME_NORM"]]
        if sql.startswith("SHOW INDEX"):
            self.rows = []
        elif "SELECT 1 AS FOUND" in sql:
            self.rows = [{"FOUND": 1}] if args[0] in CREDIT_KEYS else []
        elif "FROM `T_WC_T2S_CHARACTER` WHERE" in sql:
            name = CHARACTERS.get(args[0])
            self.rows = [{"CHARACTER_NAME": name}] if name else []
        elif "IS NOT NULL" in sql:  # the BK-tree load
            self.rows = [{"ID_ROW": r["ID_ROW"], "RESOLVE_NAME_NORM": r["RESOLVE_NAME_NORM"]} for r in live]
        elif "`RESOLVE_NAME_NORM` = %s" in sql:
            hits = [r for r in live if r["RESOLVE_NAME_NORM"] == args[0]]
            hits.sort(key=lambda r: (-r["CHARACTER_WORK_COUNT"], r["ID_ROW"]))
            self.rows = hits[:1]
        elif "`RESOLVE_NAME_KEY` LIKE" in sql:
            self.rows = [r for r in live if r["RESOLVE_NAME_KEY"].startswith(args[0])]
        elif "`ID_ROW` IN" in sql:
            self.rows = [r for r in live if r["ID_ROW"] in args]
        elif "`RESOLVE_NAME_NORM` LIKE" in sql:
            self.rows = [r for r in live if args[0] in r["RESOLVE_NAME_NORM"]]
        else:
            raise AssertionError(f"unexpected SQL: {sql[:160]}")

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)

    def fetchmany(self, size):
        out, self.rows = self.rows[:size], self.rows[size:]
        return out


class Connection:
    def __init__(self):
        self.log = []

    def cursor(self):
        return Cursor(self.log)


class Msg:
    def __init__(self, position, text):
        self.position, self.text = position, text


FAILED = 0


def check(label, got, want=True):
    global FAILED
    ok = got == want
    FAILED += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + ("" if ok else f": got {got!r}, want {want!r}"))


SQL = ("SELECT DISTINCT T_WC_T2S_PERSON.ID_PERSON FROM T_WC_T2S_PERSON JOIN (SELECT ID_PERSON FROM T_WC_T2S_PERSON_CHARACTER "
       "WHERE CHARACTER_NAME = '{{Character_name1}}' UNION SELECT ID_PERSON FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' "
       "AND CAST_CHARACTER = '{{Character_name1}}') cr ON cr.ID_PERSON = T_WC_T2S_PERSON.ID_PERSON")


def resolve(value):
    """Plan and apply one Character_name; returns (planned entity, applied result, queries)."""
    connection = Connection()
    plan = entity.plan_entity_resolutions(
        connection=connection,
        entity_extraction={"question": "Who played {{Character_name1}}?", "Character_name1": value},
        chromadb_collections_by_name={},
    )
    planned = next(e for e in plan["entities"] if e.key == "Character_name1")
    out = entity.apply_entity_resolutions(plan=plan, sql_query=SQL, justification="{{Character_name1}}", answer="",
                                          position_counter=0, text_message_cls=Msg, messages=[])
    return planned, out, connection.log


def both_branches(out, name):
    return out["sql_query"].count(f"'{name}'") == 2 and "{{" not in out["sql_query"]


# 1. The configuration: one lexical strategy on the resolvable names, the embeddings one off.
searches = CHARACTER["search_list"]
check("a miss is declared generic", CHARACTER.get("miss_is_generic"), True)
check("the lexicon is the resolvable names only", (searches[0]["rapidfuzz_col_norm"], searches[0]["rapidfuzz_col_key"]),
      ("RESOLVE_NAME_NORM", "RESOLVE_NAME_KEY"))
check("the English name of the character is substituted", searches[0]["resolve_to_canonical"]["value_column"], "CHARACTER_NAME")
check("the embeddings strategy ships switched off", [s.get("enabled") for s in searches if s["search_mode"] == "embeddings"], [False])
check("the configuration passes the load check", entity._validate_entity_resolution_config(CONFIG) is CONFIG, True)

# 2. An exact name, in English and in French, gives the English name in both branches.
for value, name in (("Darth Vader", "Darth Vader"), ("Dark Vador", "Darth Vader"), ("comte Dracula", "Dracula"), ("Joker", "The Joker")):
    planned, out, log = resolve(value)
    check(f"'{value}' resolves to '{name}' in both branches", both_branches(out, name), True)
    check(f"'{value}' is neither generic nor a raw fallback", (planned.is_generic, planned.is_raw_fallback), (False, False))
    check(f"'{value}' selects the key of the character", any("`t`.`ID_CHARACTER`" in q for q, _ in log), True)

# 3. Two characters bear a name: the one with the most works wins.
planned, out, log = resolve("Q")
check("'Q' goes to the character with the most works", [a for q, a in log if "FROM `T_WC_T2S_CHARACTER` WHERE" in q], [(60,)])

# 4. The article is not part of the name, and that is not a correction: no credit is probed.
planned, out, log = resolve("le comte Dracula")
check("'le comte Dracula' resolves to 'Dracula'", both_branches(out, "Dracula"), True)
check("an article apart is not a correction", any("SELECT 1 AS FOUND" in q for q, _ in log), False)

# 5. A misspelling that matches no credit is corrected.
planned, out, log = resolve("Sherlok Holmes")
check("'Sherlok Holmes' is corrected to 'Sherlock Holmes'", both_branches(out, "Sherlock Holmes"), True)
check("the credits were probed before correcting", sum("SELECT 1 AS FOUND" in q for q, _ in log), 2)

# 6. A value that exists as typed in the credits is a name: no correction, generic.
planned, out, log = resolve("Anna")
check("'Anna' is not turned into 'Hanna'", both_branches(out, "Anna"), True)
check("'Anna' is generic, not a raw fallback", (planned.is_generic, planned.is_raw_fallback), (True, False))
check("'Anna' was refused because it exists as typed", any("exists as typed" in m for m in planned.messages), True)
check("generic_count counts it", out.get("generic_count"), 1)
check("raw_fallback_count stays 0", out.get("raw_fallback_count"), 0)

# 7. An alias that is not resolvable is absent from the lexicon: 'Drake' never reaches Dracula.
planned, out, log = resolve("Drake")
check("'Drake' stays 'Drake'", both_branches(out, "Drake"), True)
check("'Drake' is generic", planned.is_generic, True)

# 8. A name with no entity at all.
planned, out, log = resolve("Philippe")
check("'Philippe' is substituted as typed", both_branches(out, "Philippe"), True)
check("'Philippe' is generic, not a raw fallback", (planned.is_generic, planned.is_raw_fallback), (True, False))
check("its final message keeps the generic wording", planned.final_message, "Entity resolution: {{Character_name1}} -> Philippe (generic)")

# 9. If the credits cannot be probed, the correction is refused.
_real = entity._known_spelling_table


def _raise(*a, **k):
    raise RuntimeError("no database")


entity._known_spelling_table = _raise
planned, out, log = resolve("Sherlok Holmes")
entity._known_spelling_table = _real
check("no correction when the probe fails", both_branches(out, "Sherlok Holmes"), True)

# 10. The load check refuses a table name that is not a plain identifier.
bad = json.loads(json.dumps(CONFIG))
next(e for e in bad if e.get("placeholder_prefix") == "Character_name")["search_list"][0]["no_fuzzy_when_value_in"][0]["table"] = "T; DROP"
try:
    entity._validate_entity_resolution_config(bad)
    check("a table name with a space is refused at load", False, True)
except ValueError:
    check("a table name with a space is refused at load", True, True)

# 11. The SQL guard: the shapes of the prompt pass, the alias table does not.
MOVIES = ("SELECT DISTINCT T_WC_T2S_MOVIE.ID_MOVIE, T_WC_T2S_MOVIE.MOVIE_TITLE FROM T_WC_T2S_MOVIE JOIN (SELECT ID_MOVIE, ID_PERSON "
          "FROM T_WC_T2S_MOVIE_CHARACTER WHERE CHARACTER_NAME = 'The Joker' UNION SELECT ID_MOVIE, ID_PERSON FROM T_WC_T2S_PERSON_MOVIE "
          "WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER = 'The Joker') cr ON cr.ID_MOVIE = T_WC_T2S_MOVIE.ID_MOVIE "
          "ORDER BY T_WC_T2S_MOVIE.IMDB_RATING_WEIGHTED DESC")
SERIES = MOVIES.replace("T_WC_T2S_MOVIE_CHARACTER", "T_WC_T2S_SERIE_CHARACTER").replace("T_WC_T2S_PERSON_MOVIE", "T_WC_T2S_PERSON_SERIE") \
    .replace("T_WC_T2S_MOVIE", "T_WC_T2S_SERIE").replace("ID_MOVIE", "ID_SERIE").replace("MOVIE_TITLE", "SERIE_TITLE")
ACTORS = SQL.replace("{{Character_name1}}", "Q")
for label, sql in (("movies", MOVIES), ("series", SERIES), ("actors", ACTORS)):
    try:
        generated_sql_guard.validate_generated_sql(sql)
        check(f"the guard admits the roles of a character ({label})", True, True)
    except generated_sql_guard.GeneratedSqlRejected as exc:
        check(f"the guard admits the roles of a character ({label})", str(exc), "admitted")
try:
    generated_sql_guard.validate_generated_sql("SELECT ALIAS_NAME FROM T_WC_T2S_CHARACTER_ALIAS")
    check("the guard refuses the alias table", "admitted", "table_not_allowed")
except generated_sql_guard.GeneratedSqlRejected as exc:
    check("the guard refuses the alias table", str(exc), "table_not_allowed")

print("\nOK" if FAILED == 0 else f"\n{FAILED} FAILURE(S)")
sys.exit(1 if FAILED else 0)
