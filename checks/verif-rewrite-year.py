#!/usr/bin/env python3
"""Offline check: which rewrites of the stronger model may be cached under the original question.

    uv run --no-project checks/verif-rewrite-year.py
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sql_cache import rewrite_added_constraint as added  # noqa: E402

RIDDLE = "In which film does Tom Hanks play a FedEx employee stranded on a desert island?"
BIRTH = {"Birth_year1": "1939"}
CASES = [
    # original, rewrite, second extraction, described?, expected
    ("Pour le plaisir", "Movie Pour le plaisir (2004)", None, False, "year 2004"),
    ("Movie Star Wars Episode 4", "Movie Star Wars (1977)", None, False, "year 1977"),
    ("Who played the Bionic Man?", "Person Lee Majors born in 1939", BIRTH, False, "year 1939"),
    ("Marion Morrison", "Person John Wayne", None, False, ""),
    ("Marion Morrison", "Person John Wayne", BIRTH, False, "year placeholder Birth_year1"),
    ("Movie Crash 2004", "Movie Crash (2004)", {"Release_year1": "2004"}, False, ""),
    (RIDDLE, "Movie Cast Away (2000)", {"Release_year1": "2000"}, True, ""),
    (RIDDLE, "Movie Cast Away (2000)", None, False, "year 2000"),
    ("Who is the King of Pop?", "Person Michael Jackson born in 1958", BIRTH, True, ""),
    ("a guy relives the same day", "Movies Groundhog Day (1993), Palm Springs (2020)", None, True, ""),
    # a year that filters is still refused, even beside one that dates
    ("films about a shark", "Movies about a shark released in 2004", None, True, "year 2004"),
    ("films about a shark", "Movies like Jaws (1975) released in 2004", None, True, "year 2004"),
    ("films about a shark", "Movies about a shark", {"Release_year1": "1975"}, True, "year placeholder Release_year1"),
    ("", "", None, True, ""),
    (None, None, None, False, ""),
]
failures = 0
for original, rewrite, extraction, described, want in CASES:
    got = added(original, rewrite, extraction, is_description=described)
    failures += got != want
    print("ok  " if got == want else "FAIL", repr(original), "->", repr(rewrite), described, repr(got))

calls = [n for n in ast.walk(ast.parse((ROOT / "main.py").read_text(encoding="utf-8")))
         if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "rewrite_added_constraint"]
wired = len(calls) == 1 and "descriptive_identification" in ast.dump(calls[0])
failures += not wired
print("ok  " if wired else "FAIL", "main.py calls it once, open to descriptions only")
sys.exit(1 if failures else 0)
