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
- a name that differs only by spaces, punctuation and accents is the same name ("Ant Man",
  "C3PO", "Spiderman", "Cleopatre"), whatever its ratio and whatever the credits hold;
- every other match is a correction, made only when the value matches no cast credit as
  typed: "Sherlok Holmes" becomes 'Sherlock Holmes', "le comte Dracula" becomes 'Dracula',
  "Anna" is never turned into "Hanna" and "The Thing" never into "Thing";
- a name with no character entity is substituted as typed and flagged generic, never a raw
  fallback, so the SQL reads the cast credits spelled so;
- the in-memory tree survives a rebuild of the table with new ids, and is rebuilt when old
  or empty;
- the SQL guard admits the three link tables and the derived-table shape of the prompt, and
  still refuses the alias table; the answer-entity guard of main.py does not take the UNION
  inside that derived table for a movies-and-series query.

The cursor is stricter than a dictionary lookup on purpose: the normalized columns are
computed as the generated columns of the table compute them (no trim), a comparison ignores
trailing spaces only, as MariaDB does, the FULLTEXT branch is taken, and every query must
parse as MariaDB SQL.
"""
import ast
import json
import os
import re
import sys
import time
import unicodedata

import sqlglot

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
    (13, "Ant-Man", 70, 30, 1),
    (14, "Spider-Man", 80, 120, 1),
    (15, "C-3PO", 90, 12, 1),
    (16, "Thing", 100, 8, 1),          # Thing, of the Addams family
    (17, "The Thing", 101, 20, 0),     # another character, whose name is not resolvable
    (18, '"Dirty" Harry', 110, 5, 1),  # its normalized form starts with a space
    (19, "Cleopatra", 120, 73, 1),
    (20, "Cléopâtre", 120, 73, 1),     # the French label: two accents, ratio 77.8 against "Cleopatre"
    (21, "Napoleon", 130, 60, 1),      # ratio 87.5 against "Napoléon", under the gate of 88
]
CHARACTERS = {10: "Darth Vader", 20: "Sherlock Holmes", 30: "Dracula", 40: "The Joker", 50: "Hanna", 60: "Q", 61: "Q",
              70: "Ant-Man", 80: "Spider-Man", 90: "C-3PO", 100: "Thing", 101: "The Thing", 110: "Dirty Harry",
              120: "Cleopatra", 130: "Napoleon"}
# Cast credits as they are written: what `CAST_CHARACTER = '<value>'` matches today.
CREDITS = {"Anna", "Drake", "Joker", "Philippe", "Sherlock Holmes", "The Thing", "Spiderman", "Cléopâtre", "Napoléon"}


def generated_norm(name):
    """The generated column: lcase(regexp_replace(regexp_replace(name, '[^[:alnum:] ]', ' '), ' +', ' ')), no trim."""
    return re.sub(" +", " ", "".join(ch if (ch.isalnum() or ch == " ") else " " for ch in name)).lower()


def _unaccent(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))


def same(stored, value):
    """Equality as the column compares: case and accents apart (the collation of the base),
    trailing spaces ignored, leading ones kept. So "Cleopatre" exists as typed in the credits."""
    return _unaccent(stored.lower().rstrip(" ")) == _unaccent(str(value).lower().rstrip(" "))


def _row(r):
    norm = generated_norm(r[1]) if r[4] else None
    return {"ID_ROW": r[0], "ALIAS_NAME": r[1], "RESOLVE_NAME_NORM": norm,
            "RESOLVE_NAME_KEY": norm.replace(" ", "") if norm else None,
            "ID_CHARACTER": r[2], "CHARACTER_WORK_COUNT": r[3]}


ROWS = [_row(r) for r in ALIAS_ROWS]


class Cursor:
    """Answers the queries of the RapidFuzz strategy from ROWS, CHARACTERS and CREDITS."""

    def __init__(self, log):
        self.log = log
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def close(self):
        pass

    def execute(self, sql, args=None):
        self.log.append((sql, args))
        args = list(args or [])
        live = [r for r in ROWS if r["RESOLVE_NAME_NORM"]]
        if sql.startswith("SHOW INDEX"):
            self.rows = [{"Index_type": "FULLTEXT"}]
            return
        # Every other query must be MariaDB SQL once its parameters are in place.
        sqlglot.parse_one(sql.replace("%%", "%").replace("%s", "'x'"), read="mysql")
        if "SELECT 1 AS FOUND" in sql:
            if "`CAST_CHARACTER` = %s" not in sql or "`CREDIT_TYPE` = %s" not in sql or args[1:] != ["cast"]:
                raise AssertionError(f"the credits are not probed on the literal name: {sql} {args}")
            self.rows = [{"FOUND": 1}] if any(same(c, args[0]) for c in CREDITS) else []
        elif "FROM `T_WC_T2S_CHARACTER` WHERE" in sql:
            name = CHARACTERS.get(args[0])
            self.rows = [{"CHARACTER_NAME": name}] if name else []
        elif "FROM T_WC_T2S_CHARACTER WHERE ID_CHARACTER = %s" in sql:  # the embeddings row substitution
            name = CHARACTERS.get(int(args[0]))
            self.rows = [{"ID_CHARACTER": int(args[0]), "CHARACTER_NAME": name}] if name else []
        elif "IS NOT NULL" in sql:  # the BK-tree load
            self.rows = [{"ID_ROW": r["ID_ROW"], "RESOLVE_NAME_NORM": r["RESOLVE_NAME_NORM"]} for r in live]
        elif "`RESOLVE_NAME_NORM` = %s" in sql:
            hits = [r for r in live if same(r["RESOLVE_NAME_NORM"], args[0])]
            hits.sort(key=lambda r: (-r["CHARACTER_WORK_COUNT"], r["ID_ROW"]))
            self.rows = hits[:1]
        elif "`RESOLVE_NAME_KEY` LIKE" in sql:
            self.rows = [r for r in live if r["RESOLVE_NAME_KEY"].startswith(args[0])]
        elif "`ID_ROW` IN" in sql:
            raise AssertionError("the tree pool is read by id: ids change at every rebuild of the table")
        elif "`RESOLVE_NAME_NORM` IN" in sql:
            self.rows = [r for r in live if any(same(r["RESOLVE_NAME_NORM"], a) for a in args)]
        elif "MATCH(" in sql:
            tokens = [t.strip("+*") for t in str(args[0]).split()]
            self.rows = [r for r in live if all(any(w.startswith(t) for w in r["RESOLVE_NAME_NORM"].split()) for t in tokens)]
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

    def close(self):
        pass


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


def resolve(value, collections=None):
    """Plan and apply one Character_name; returns (planned entity, applied result, queries)."""
    connection = Connection()
    plan = entity.plan_entity_resolutions(
        connection=connection,
        entity_extraction={"question": "Who played {{Character_name1}}?", "Character_name1": value},
        chromadb_collections_by_name=collections or {},
    )
    planned = next(e for e in plan["entities"] if e.key == "Character_name1")
    out = entity.apply_entity_resolutions(plan=plan, sql_query=SQL, justification="{{Character_name1}}", answer="",
                                          position_counter=0, text_message_cls=Msg, messages=[])
    return planned, out, connection.log


def both_branches(out, name):
    return out["sql_query"].count(f"'{name}'") == 2 and "{{" not in out["sql_query"]


def probes(log):
    return sum("SELECT 1 AS FOUND" in q for q, _ in log)


# 1. The configuration: one lexical strategy on the resolvable names, then the embeddings one,
#    which declares the same test against the cast credits (FASTAPI-TEXT2SQL-453). It ships
#    switched off and is switched on by a separate commit once every instance runs this entity.py.
searches = CHARACTER["search_list"]
check("a miss is declared generic", CHARACTER.get("miss_is_generic"), True)
check("the lexicon is the resolvable names only", (searches[0]["rapidfuzz_col_norm"], searches[0]["rapidfuzz_col_key"]),
      ("RESOLVE_NAME_NORM", "RESOLVE_NAME_KEY"))
check("the English name of the character is substituted", searches[0]["resolve_to_canonical"]["value_column"], "CHARACTER_NAME")
check("the embeddings strategy ships switched off", [s.get("enabled") for s in searches if s["search_mode"] == "embeddings"], [False])
check("the embeddings strategy tests the credits like the lexical one",
      [s.get("no_fuzzy_when_value_in") for s in searches if s["search_mode"] == "embeddings"], [searches[0]["no_fuzzy_when_value_in"]])
check("the configuration passes the load check", entity._validate_entity_resolution_config(CONFIG) is CONFIG, True)

# 2. An exact name, in English and in French, gives the English name in both branches.
for value, name in (("Darth Vader", "Darth Vader"), ("Dark Vador", "Darth Vader"), ("comte Dracula", "Dracula"), ("Joker", "The Joker")):
    planned, out, log = resolve(value)
    check(f"'{value}' resolves to '{name}' in both branches", both_branches(out, name), True)
    check(f"'{value}' is neither generic nor a raw fallback", (planned.is_generic, planned.is_raw_fallback), (False, False))
    check(f"'{value}' selects the key of the character", any("`t`.`ID_CHARACTER`" in q for q, _ in log), True)
    check(f"'{value}' is exact: the credits are not probed", probes(log), 0)

# 3. Two characters bear a name: the one with the most works wins.
planned, out, log = resolve("Q")
check("'Q' goes to the character with the most works", [a for q, a in log if "FROM `T_WC_T2S_CHARACTER` WHERE" in q], [(60,)])

# 4. Spaces and punctuation apart, it is the same name: no gate, no probe of the credits.
for value, name in (("Ant Man", "Ant-Man"), ("C3PO", "C-3PO"), ("Spiderman", "Spider-Man"), ("Dirty Harry", "Dirty Harry")):
    planned, out, log = resolve(value)
    check(f"'{value}' is the same name as '{name}'", both_branches(out, name), True)
    check(f"'{value}' is not treated as a correction", probes(log), 0)

# 4b. Accents apart, it is the same name too (FASTAPI-TEXT2SQL-447): "Cleopatre" scored 77.8
# against "Cléopâtre" and fell to the generic substitution, 11 films of 73 on 2026-12-13.
for value, name in (("Cleopatre", "Cleopatra"), ("CLEOPATRE", "Cleopatra"), ("Napoléon", "Napoleon")):
    planned, out, log = resolve(value)
    check(f"'{value}' is the same name as '{name}'", both_branches(out, name), True)
    check(f"'{value}' is neither generic nor a raw fallback", (planned.is_generic, planned.is_raw_fallback), (False, False))
    check(f"'{value}' is not treated as a correction", probes(log), 0)
check("the fold keeps the marks of other scripts", rapidfuzz_query.to_key_unaccented("अमिताभ") == rapidfuzz_query.to_key_unaccented("अमताभ"), False)
check("the fold spells out the ligatures", rapidfuzz_query.to_key_unaccented("Cœur de Lion"), "coeurdelion")

# 5. A misspelling that matches no credit is corrected, after the credits were probed.
planned, out, log = resolve("Sherlok Holmes")
check("'Sherlok Holmes' is corrected to 'Sherlock Holmes'", both_branches(out, "Sherlock Holmes"), True)
check("the credits of movies and series were probed", probes(log), 2)

# 6. An article apart is a correction too: made when no credit is spelled so, refused otherwise.
planned, out, log = resolve("le comte Dracula")
check("'le comte Dracula' resolves to 'Dracula'", both_branches(out, "Dracula"), True)
check("the credits were probed for the article", probes(log), 2)
planned, out, log = resolve("The Thing")
check("'The Thing' is not turned into 'Thing'", both_branches(out, "The Thing"), True)
check("'The Thing' is generic", (planned.is_generic, planned.is_raw_fallback), (True, False))

# 7. A value that exists as typed in the credits is a name: no correction, generic.
planned, out, log = resolve("Anna")
check("'Anna' is not turned into 'Hanna'", both_branches(out, "Anna"), True)
check("'Anna' is generic, not a raw fallback", (planned.is_generic, planned.is_raw_fallback), (True, False))
check("'Anna' was refused because it exists as typed", any("exists as typed" in m for m in planned.messages), True)
check("generic_count counts it", out.get("generic_count"), 1)
check("raw_fallback_count stays 0", out.get("raw_fallback_count"), 0)

# 8. An alias that is not resolvable is absent from the lexicon: 'Drake' never reaches Dracula.
planned, out, log = resolve("Drake")
check("'Drake' stays 'Drake'", both_branches(out, "Drake"), True)
check("'Drake' is generic", planned.is_generic, True)

# 9. A name with no entity at all.
planned, out, log = resolve("Philippe")
check("'Philippe' is substituted as typed", both_branches(out, "Philippe"), True)
check("'Philippe' is generic, not a raw fallback", (planned.is_generic, planned.is_raw_fallback), (True, False))
check("its final message keeps the generic wording", planned.final_message, "Entity resolution: {{Character_name1}} -> Philippe (generic)")

# 10. If the credits cannot be probed, the correction is refused.
_real = entity._known_spelling_table


def _raise(*a, **k):
    raise RuntimeError("no database")


entity._known_spelling_table = _raise
planned, out, log = resolve("Sherlok Holmes")
entity._known_spelling_table = _real
check("no correction when the probe fails", both_branches(out, "Sherlok Holmes"), True)

# 11. The table is rebuilt with new ids: a misspelling in the first letters, which only the
#     tree can reach, still resolves, because the rows are read by name.
for r in ROWS:
    r["ID_ROW"] += 1000
planned, out, log = resolve("Shrelock Holmes")
check("'Shrelock Holmes' resolves after the ids changed", both_branches(out, "Sherlock Holmes"), True)

# 12. The tree is rebuilt in the background when old, sooner when it is empty.
KEY = ("T_WC_T2S_CHARACTER_ALIAS", "ID_ROW", "RESOLVE_NAME_NORM")
entity.LEXICON_CONNECTION_FACTORY = Connection
check("a fresh tree is left alone", entity.refresh_bktree_in_background(KEY, 6 * 3600), None)
before = entity._BKTREE_CACHE[KEY]
entity._BKTREE_BUILT_AT[KEY] = time.time() - 7 * 3600
thread = entity.refresh_bktree_in_background(KEY, 6 * 3600)
check("an old tree starts a rebuild", thread is not None, True)
if thread is not None:
    thread.join(10)
check("the rebuilt tree replaces the old one", entity._BKTREE_CACHE[KEY] is not before and entity._BKTREE_CACHE[KEY].size, before.size)
entity._BKTREE_CACHE[KEY] = rapidfuzz_query.BKTreeIndex()
entity._BKTREE_BUILT_AT[KEY] = time.time() - 700
thread = entity.refresh_bktree_in_background(KEY, 6 * 3600)
if thread is not None:
    thread.join(10)
check("an empty tree is rebuilt after ten minutes", entity._BKTREE_CACHE[KEY].size, before.size)
entity.LEXICON_CONNECTION_FACTORY = None

# 13. The load check refuses a table name that is not a plain identifier.
bad = json.loads(json.dumps(CONFIG))
next(e for e in bad if e.get("placeholder_prefix") == "Character_name")["search_list"][0]["no_fuzzy_when_value_in"][0]["table"] = "T; DROP"
try:
    entity._validate_entity_resolution_config(bad)
    check("a table name with a space is refused at load", False, True)
except ValueError:
    check("a table name with a space is refused at load", True, True)

# 14. The SQL guard: the shapes of the prompt pass, the alias table does not.
MOVIES = ("SELECT DISTINCT T_WC_T2S_MOVIE.ID_MOVIE, T_WC_T2S_MOVIE.MOVIE_TITLE FROM T_WC_T2S_MOVIE JOIN (SELECT ID_MOVIE, ID_PERSON "
          "FROM T_WC_T2S_MOVIE_CHARACTER WHERE CHARACTER_NAME = 'The Joker' UNION SELECT ID_MOVIE, ID_PERSON FROM T_WC_T2S_PERSON_MOVIE "
          "WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER = 'The Joker') cr ON cr.ID_MOVIE = T_WC_T2S_MOVIE.ID_MOVIE "
          "ORDER BY T_WC_T2S_MOVIE.IMDB_RATING_WEIGHTED DESC")
SERIES = MOVIES.replace("T_WC_T2S_MOVIE_CHARACTER", "T_WC_T2S_SERIE_CHARACTER").replace("T_WC_T2S_PERSON_MOVIE", "T_WC_T2S_PERSON_SERIE") \
    .replace("T_WC_T2S_MOVIE", "T_WC_T2S_SERIE").replace("ID_MOVIE", "ID_SERIE").replace("MOVIE_TITLE", "SERIE_TITLE")
ACTORS = SQL.replace("{{Character_name1}}", "Q")
ABSENT = MOVIES.replace("JOIN (", "LEFT JOIN (").replace(" ORDER BY", " WHERE cr.ID_MOVIE IS NULL ORDER BY")
for label, sql in (("movies", MOVIES), ("series", SERIES), ("actors", ACTORS), ("works without the character", ABSENT)):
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

# 15. The answer-entity guard of main.py reads a UNION at the top level only. main.py cannot be
#     imported offline (it opens the database and ChromaDB), so its masking function is taken
#     from the source, and the line of the guard is checked to use it.
with open(os.path.join(RACINE, "main.py"), encoding="utf-8") as f:
    MAIN_SOURCE = f.read()
_mask = next(n for n in ast.parse(MAIN_SOURCE).body if isinstance(n, ast.FunctionDef) and n.name == "_mask_nested")
_namespace = {}
exec(compile(ast.Module(body=[_mask], type_ignores=[]), "main.py", "exec"), _namespace)
top_level_union = lambda sql: bool(re.search(r"\bunion\b", _namespace["_mask_nested"](sql), re.IGNORECASE))  # noqa: E731
check("the UNION inside the roles of a character is not a top-level one", top_level_union(MOVIES), False)
check("a movies-and-series UNION still is", top_level_union(MOVIES + " UNION " + SERIES), True)
check("the guard of main.py reads the masked SQL", 're.search(r"\\bunion\\b", _mask_nested(sql_query), re.IGNORECASE)' in MAIN_SOURCE, True)

# 16. The embeddings strategy after a lexicon miss (FASTAPI-TEXT2SQL-453), switched on in memory
#     here as the separate commit will switch it on in the file. A fake t2scharacters collection
#     returns the documents of the collection, '<name>: <kind>, <description>'.
CHARACTERS[140] = "Indiana Jones"   # a character the alias table above does not hold
_ON = json.loads(json.dumps(CONFIG))
for _s in next(e for e in _ON if e.get("placeholder_prefix") == "Character_name")["search_list"]:
    if _s["search_mode"] == "embeddings":
        _s["enabled"] = True
_CONFIG_BEFORE = entity.ENTITY_RESOLUTION_CONFIG
entity.ENTITY_RESOLUTION_CONFIG = entity._validate_entity_resolution_config(_ON)


def refused_as_typed(planned, name):
    return any(f"embeddings match '{name}'" in m and "exists as typed" in m for m in planned.messages)



class Collection:
    def __init__(self, docs):
        self.docs = docs  # [(id, document, distance)]

    def query(self, query_texts=None, n_results=10, **kwargs):
        return {"ids": [[d[0] for d in self.docs]], "documents": [[d[1] for d in self.docs]],
                "distances": [[d[2] for d in self.docs]]}


T2SCHARACTERS = {"t2scharacters": Collection([
    ("characterid_50_en", "Hanna: character, a teenage assassin raised in the wilderness", 0.21),
    ("characterid_140_en", "Indiana Jones: character, archaeologist and adventurer", 0.30),
])}
INDY = {"t2scharacters": Collection([
    ("characterid_140_en", "Indiana Jones: character, archaeologist and adventurer", 0.12),
])}

planned, out, log = resolve("Anna", T2SCHARACTERS)
check("embeddings on: 'Anna' is still not turned into 'Hanna'", both_branches(out, "Anna"), True)
check("embeddings on: 'Anna' stays generic", (planned.is_generic, planned.is_raw_fallback), (True, False))
check("embeddings on: the embeddings match was refused because 'Anna' exists as typed", refused_as_typed(planned, "Hanna"), True)

# The candidate is picked at rank 2 by the rerank: the test reads that candidate, not rank 1.
planned, out, log = resolve("Anna", {"t2scharacters": Collection([
    ("characterid_140_en", "Indiana Jones: character, archaeologist and adventurer", 0.10),
    ("characterid_50_en", "Hanna: character, a teenage assassin raised in the wilderness", 0.30),
])})
check("rank 2: 'Anna' is not turned into 'Hanna'", (both_branches(out, "Anna"), refused_as_typed(planned, "Hanna")), (True, True))
check("rank 2: the rerank did pick rank 2", any("picked rank 2 'hanna'" in m for m in planned.messages), True)

# The candidate passes only after the typographic rescue ("anna!" scores 80 against "hanna", 88.9
# once the punctuation is dropped): the test still refuses it, "Anna!" being credited as typed.
CREDITS.add("Anna!")
planned, out, log = resolve("Anna!", T2SCHARACTERS)
CREDITS.discard("Anna!")
check("rescue: 'Anna!' is not turned into 'Hanna'", (both_branches(out, "Anna!"), refused_as_typed(planned, "Hanna")), (True, True))
check("rescue: the candidate did come through the typographic rescue", any("typographic rescue" in m for m in planned.messages), True)

planned, out, log = resolve("Indiana Jone", INDY)
check("a misspelling the alias table misses is corrected by embeddings", both_branches(out, "Indiana Jones"), True)
check("the embeddings branch probed the credits before that correction",
      any("Indiana Jones" in m and "RapidFuzz" not in m for m in planned.messages) and probes(log) == 2, True)

planned, out, log = resolve("Indiana Jones", INDY)
check("the same name found only by embeddings passes without a probe", (both_branches(out, "Indiana Jones"), probes(log)), (True, 0))

entity._known_spelling_table = _raise
planned, out, log = resolve("Indiana Jone", INDY)
entity._known_spelling_table = _real
check("embeddings: no correction when the probe fails", both_branches(out, "Indiana Jone"), True)
entity.ENTITY_RESOLUTION_CONFIG = _CONFIG_BEFORE

print("\nOK" if FAILED == 0 else f"\n{FAILED} FAILURE(S)")
sys.exit(1 if FAILED else 0)
