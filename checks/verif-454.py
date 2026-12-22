#!/usr/bin/env python3
"""Offline check of FASTAPI-TEXT2SQL-454: a cache row records where it comes from.

No API, no database, no LLM call. A fake connection receives the SQL of sql_cache.py: the
provenance columns are written and read, an empty value is stored as NULL, and a database without the
columns keeps working (they are dropped first, RESULT_INTENT and RESULT_ENTITY stay). Then the
wiring in main.py: the author of the SQL is the cached row's on a hit, this request's model only
when it generated the SQL.

    uv run --no-project checks/verif-454.py
"""
import importlib
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8")

import cache_provenance as cp  # noqa: E402
import sql_cache  # noqa: E402

failures = 0


def check(label, got, want):
    global failures
    ok = got == want
    failures += 0 if ok else 1
    print(("ok   " if ok else "FAIL ") + label + ("" if ok else "  got %r, want %r" % (got, want)))


class FakeConnection:
    """Refuses the columns listed in ``missing``, keeps the last row inserted."""

    def __init__(self, missing=()):
        self.missing, self.row, self.statements = set(missing), None, 0

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def commit(self):
        pass

    rollback = commit

    def execute(self, query, params):
        self.statements += 1
        for column in self.missing:
            if re.search(r"\b%s\b" % column, query):
                raise RuntimeError("(1054, \"Unknown column '%s' in 'field list'\")" % column)
        if "INSERT INTO" in query:
            names = [c.strip() for c in re.search(r"\(([^)]*)\)\s*VALUES", query).group(1).split(",")]
            values = re.search(r"VALUES \((.*)\)", query, re.S).group(1)
            check("INSERT: as many values as columns", len(re.findall(r"%s|CURDATE\(\)|NOW\(\)", values)), len(names))
            check("INSERT: as many parameters as placeholders", len(params), values.count("%s"))
            left = iter(params)
            tokens = re.findall(r"%s|CURDATE\(\)|NOW\(\)", values)
            self.row = {n: (next(left) if t == "%s" else t) for n, t in zip(names, tokens)}

    def fetchone(self):
        return self.row


def write(connection, **models):
    sql_cache.write_sql_cache_entry(
        connection, question="Q", question_hashed="h", sql_query="SELECT 1", sql_processed="SELECT 1",
        justification="", api_version="001.001.021", entity_extraction_processing_time=0.0,
        text2sql_processing_time=0.0, embeddings_time=0.0, query_time=0.0, total_processing_time=0.0,
        is_anonymized=False, result_entity="movie", result_intent_json="{}", **models)


def read(connection):
    return sql_cache.search_sql_cache_by_question_text(connection, "Q", "001.001.021")


db = FakeConnection()
write(db, text2sql_model="model-a", entity_extraction_model="model-b", complex_model="model-c",
      prompt_fingerprint="text2sql=aa;entity_extraction=bb", llm_cost_usd=0.02, request_id="r1", request_source="mcp")
check("provenance stored", [db.row.get(c) for c in sql_cache._PROVENANCE_COLUMNS],
      ["model-a", "model-b", "model-c", "text2sql=aa;entity_extraction=bb", 0.02, "r1", "mcp"])
check("fingerprint read back", cp.text2sql_prompt_id(read(db)["prompt_fingerprint"]), "aa")
check("author read back", read(db)["text2sql_model"], "model-a")
write(db, text2sql_model="model-a")
check("a model not involved is NULL", (db.row["ENTITY_EXTRACTION_MODEL"], db.row["COMPLEX_MODEL"]), (None, None))
write(db)
check("unknown author reads as an empty string", read(db)["text2sql_model"], "")
check("no row: empty author", sql_cache._normalize_cache_row(None)["text2sql_model"], "")

check("cost never guessed: NULL", db.row["LLM_COST_USD"], None)

# cache_provenance.py
check("cost: a model without a price makes it unknown",
      [cp.request_cost_usd(x) for x in (None, {"total_usd": 0.1, "unpriced_models": ["x"]}, {"total_usd": 0.1, "unpriced_models": []})],
      [None, None, 0.1])
with open(os.path.join(ROOT, "data", "text_to_sql.md"), encoding="utf-8") as f:
    prompt = f.read()
blob = subprocess.run(["git", "hash-object", "data/text_to_sql.md"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
check("prompt id is git's own blob id", cp.prompt_id(prompt), blob[:12])
check("fingerprint leaves out the unknown part", (cp.prompt_fingerprint("", "bb"), cp.prompt_fingerprint("", "")), ("entity_extraction=bb", ""))
labels = []
for value in ("t2s-front", " MCP ", None, "", "a b", "x" * 41, "'; drop", object()):
    cp.set_client(value)
    labels.append(cp.current_client())
check("client label: short lower-case names only", labels, ["t2s-front", "mcp", "", "", "", "", "", ""])

# A database where the migration has not run.
old = FakeConnection(missing=sql_cache._PROVENANCE_COLUMNS)
write(old, text2sql_model="model-a")
check("before the migration: the row is written without the models",
      (old.row["RESULT_ENTITY"], old.row["RESULT_INTENT"], "TEXT2SQL_MODEL" in old.row), ("movie", "{}", False))
check("before the migration: the read works", (read(old)["found"], read(old)["text2sql_model"]), (True, ""))
before = old.statements
read(old)
check("the absence is remembered: one statement per read", old.statements - before, 1)
importlib.reload(sql_cache)

# Wiring in main.py.
with open(os.path.join(ROOT, "main.py"), encoding="utf-8") as f:
    main = f.read()
check("main.py: author taken from the cached row on both kinds of hit",
      len(re.findall(r'strsqlquerymodel = cache_result_(?:exact|anonymized)\.get\("text2sql_model"', main)), 2)
check("main.py: author is this request's model on generation and on regeneration",
      main.count("strsqlquerymodel = strtext2sqlmodel"), 2)
writes = re.findall(r"sql_cache\.write_sql_cache_entry\([\s\S]*?\n +\)\n", main)
check("main.py: three cache writes", len(writes), 3)
check("main.py: each write names the author and the extraction model",
      [("text2sql_model=" in w, "entity_extraction_model=" in w) for w in writes], [(True, True)] * 3)
check("main.py: each write carries the rest of the provenance",
      ["**dctprovenance" in w or all(k in w for k in ("prompt_fingerprint=", "llm_cost_usd=", "request_id=", "request_source="))
       for w in writes], [True] * 3)
check("main.py: the prompt id follows the author, on hits and on regeneration",
      (len(re.findall(r"strsqlpromptid = cache_provenance\.text2sql_prompt_id\(cache_result_", main)),
       main.count("strsqlpromptid = _regen_promptid")), (2, 1))
check("main.py: MCP names itself", 'cache_provenance.HEADER_NAME: "mcp"' in main, True)
check("main.py: only the retry write names the stronger model", sum("complex_model=" in w for w in writes), 1)

print()
print("FAILURES: %d" % failures if failures else "All checks pass.")
sys.exit(1 if failures else 0)
