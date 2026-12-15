"""Offline check of the placeholder notes (FASTAPI-TEXT2SQL-450), no database.

The SQL model used to see "{{Technical_format1}}" without knowing it held black and white, so a
rule keyed on "black and white" never fired (41 and 44 failed in three runs of three on
2026-12-14). closed_vocab.placeholder_notes now names each closed-vocabulary value before
generation, with a declared SQL hint for the few values whose SQL differs. This check loads the
real data/closed_vocabularies.json, fakes the canonical maps the database would load, and
asserts the notes, the hints that must fire, the ones that must not, and the cache suffix.

    python checks/verif-450.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import closed_vocab as cv  # noqa: E402

cv._on_aliases_change((Path(__file__).resolve().parent.parent / "data" / "closed_vocabularies.json").read_text(encoding="utf-8"))
cv._CANONICAL.update({
    "Technical_format": {"black_and_white_movie": 58, "color_movie": 57, "technicolor": 4},
    "Department_name": {"directing": "Directing", "writing": "Writing", "camera": "Camera"},
    "Movie_genre": {"documentary": 99, "western": 37},
    "Production_label": {"death during production": 8},
})
cv._LABELS.update({
    "Technical_format": {58: "black_and_white_movie", 57: "color_movie", 4: "technicolor"},
    "Movie_genre": {99: "Documentary", 37: "Western"},
    "Production_label": {8: "death_on_set"},
})

failures = []


def check(name, extraction, expected):
    """expected: list of (placeholder, value, has_hint)."""
    got = [(n["placeholder"], n["value"], bool(n["hint"])) for n in cv.placeholder_notes(extraction)]
    ok = got == expected
    print(("OK  " if ok else "FAIL"), name, got)
    if not ok:
        failures.append(name)


check("black and white, award not noted", {"question": "q", "Technical_format1": "black and white movie", "Award_name1": "Best Picture"},
      [("{{Technical_format1}}", "black_and_white_movie", True)])
check("colour and black and white together", {"question": "q", "Technical_format1": "colors", "Technical_format2": "noir et blanc"},
      [("{{Technical_format1}}", "color_movie", True), ("{{Technical_format2}}", "black_and_white_movie", True)])
check("Technicolor: note, no hint", {"question": "q", "Technical_format1": "Technicolor"},
      [("{{Technical_format1}}", "technicolor", False)])
check("directors: job hint", {"question": "q", "Department_name1": "directors"}, [("{{Department_name1}}", "Directing", True)])
check("réalisatrice: job hint", {"question": "q", "Department_name1": "réalisatrice"}, [("{{Department_name1}}", "Directing", True)])
check("directing: department, no hint", {"question": "q", "Department_name1": "directing"}, [("{{Department_name1}}", "Directing", False)])
check("Documentary genre: hint", {"question": "q", "Movie_genre1": "documentary", "Person_name1": "X"},
      [("{{Movie_genre1}}", "Documentary", True)])
check("Western genre: note only", {"question": "q", "Movie_genre1": "western"}, [("{{Movie_genre1}}", "Western", False)])
check("death during production: hint", {"question": "q", "Production_label1": "death during production"},
      [("{{Production_label1}}", "death_on_set", True)])
check("names are never noted", {"question": "q", "Person_name1": "Tom Hanks", "Movie_title1": "Big"}, [])

suffix = cv.notes_cache_suffix(cv.placeholder_notes({"Technical_format1": "black and white movie"}))
for name, ok in [
    ("cache suffix differs by value", suffix != cv.notes_cache_suffix(cv.placeholder_notes({"Technical_format1": "Technicolor"}))),
    ("cache suffix strips back", cv.strip_notes_cache_suffix("Movies in {{Technical_format1}}" + suffix) == "Movies in {{Technical_format1}}"),
    ("no note, no suffix", cv.notes_cache_suffix([]) == ""),
    ("role and name only: person-search hint",
     "Persons query" in cv.placeholder_notes({"question": "{{Department_name1}} {{Person_name1}}", "Department_name1": "directeur de la photographie"})[0]["hint"]),
    ("role and name only, reversed with a comma",
     "Persons query" in cv.placeholder_notes({"question": "{{Person_name1}}, {{Department_name1}}", "Department_name1": "camera"})[0]["hint"]),
    ("role and name only beats the Directing hint",
     "Persons query" in cv.placeholder_notes({"question": "{{Department_name1}} {{Person_name1}}", "Department_name1": "directors"})[0]["hint"]),
    ("films of a role and name keep no person hint",
     not cv.placeholder_notes({"question": "Films of {{Department_name1}} {{Person_name1}}", "Department_name1": "camera"})[0]["hint"]),
    ("hint quotes the placeholder", "'{{Department_name1}}'" in cv.placeholder_notes({"Department_name1": "directors"})[0]["hint"]),
]:
    print(("OK  " if ok else "FAIL"), name)
    if not ok:
        failures.append(name)

print("All checks passed" if not failures else f"{len(failures)} failure(s): {failures}")
sys.exit(1 if failures else 0)
