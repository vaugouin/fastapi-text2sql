#!/usr/bin/env python3
"""Offline check of FASTAPI-TEXT2SQL-429: the client's question hash is never trusted on its own.

No API, no database, no LLM call. Before the fix, question Y sent with the hash of question X
stored Y's SQL under X's hash, and every later request for X carrying its hash was served Y's
rows. This checks the two helpers of sql_cache.py (a hash that disagrees with its question is
dropped, a row found by hash serves only its own question), then that main.py is wired to them:
checked once before the cache tiers, at the hash lookup, and at the cache write.

    uv run --no-project checks/verif-429.py
"""
import hashlib
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8")

import sql_cache  # noqa: E402

failures = 0


def check(label, got, want):
    global failures
    ok = got == want
    failures += 0 if ok else 1
    print(("ok   " if ok else "FAIL ") + label + ("" if ok else "  got %r, want %r" % (got, want)))


def h(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


X = "Films directed by Agnès Varda"
Y = "Films with Tom Cruise"

# The cache key itself.
check("question_hash is sha256 of the UTF-8 text", sql_cache.question_hash(X), h(X))

# trusted_question_hash: (hash to use, dropped?)
check("question alone: the server's hash", sql_cache.trusted_question_hash(X, None), (h(X), False))
check("question with its own hash: kept", sql_cache.trusted_question_hash(X, h(X)), (h(X), False))
check("question with its hash in upper case: kept", sql_cache.trusted_question_hash(X, h(X).upper()), (h(X), False))
check("question Y with X's hash: dropped, Y's own hash used", sql_cache.trusted_question_hash(Y, h(X)), (h(Y), True))
check("question with a junk hash: dropped", sql_cache.trusted_question_hash(X, "abc"), (h(X), True))
check("hash alone (pagination): honoured", sql_cache.trusted_question_hash(None, h(X)), (h(X), False))
check("hash alone, empty question string: honoured", sql_cache.trusted_question_hash("", h(X)), (h(X), False))
check("nothing at all", sql_cache.trusted_question_hash(None, None), (None, False))
check("blank hash with a question: not counted as dropped", sql_cache.trusted_question_hash(X, "  "), (h(X), False))

# cache_row_matches_question
row_x = {"found": True, "question": X}
check("row of X serves X", sql_cache.cache_row_matches_question(row_x, X), True)
check("row of X does not serve Y (a row poisoned before the fix)", sql_cache.cache_row_matches_question(row_x, Y), False)
check("row serves a hash sent alone", sql_cache.cache_row_matches_question(row_x, None), True)
check("row with no stored question does not serve a question", sql_cache.cache_row_matches_question({"found": True}, X), False)

# Wiring in main.py.
with open(os.path.join(ROOT, "main.py"), encoding="utf-8") as f:
    main = f.read()

check("main.py: hash checked once, before the feedback bypass and the cache tiers",
      bool(re.search(r"trusted_question_hash\(\s*request\.question, request\.question_hashed\)"
                     r"[\s\S]{0,1500}?FASTAPI-TEXT2SQL-061\. An open thumbs down", main)), True)
check("main.py: the check comes after the vision step rewrites request.question",
      main.find("request.question = strvisioncomposed") < main.find("sql_cache.trusted_question_hash("), True)
check("main.py: a row found by hash is checked against the question",
      bool(re.search(r"search_sql_cache_by_question_hash\([\s\S]{0,900}?cache_row_matches_question\(cache_result_exact, request\.question\)", main)), True)
check("main.py: the cache write key is the server's hash of the question",
      bool(re.search(r"question_hash = request\.question_hashed\n\s+if request\.question:\n\s+question_hash = sql_cache\.question_hash\(request\.question\)", main)), True)

print()
print("FAILURES: %d" % failures if failures else "All checks pass.")
sys.exit(1 if failures else 0)
