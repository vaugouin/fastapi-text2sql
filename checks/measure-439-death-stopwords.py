#!/usr/bin/env python3
"""Offline measure for FASTAPI-TEXT2SQL-439: what `score_stopwords` on Death_name would accept.

WHY THIS EXISTS
The Death_name gate compares the whole mention with the whole stored label (fuzz.ratio, floor
54.05). A one-word mention of a cause whose label is a phrase is refused even when the label holds
the word: on 2026-12-10 "sida" against "décès dû au SIDA" scored 40.0, so the French question
"Quels acteurs sont morts des suites du sida ?" returned nothing while its English twin returned
100 actors. `score_stopwords` (the mechanism of -206) neutralises an entity's own descriptor words
on BOTH sides before scoring; this script measures a candidate list before it ships.

HOW
Catalogue: doc/sql/check-439-death-catalogue-20261211.txt (393 causes, both languages). Two tests:
  positives  hand-written mentions with the cause they must reach, scored against their target;
  strangers  every label of the catalogue used as a mention against every OTHER label of the same
             language. This is stricter than production, where the gate only sees the ChromaDB
             shortlist of ten, so a stranger admitted here is a risk, not a proven defect. Pairs
             that become identical once stripped (two causes with one name) are counted apart.
It reports what the list changes: positives turned green or red, strangers newly admitted.

RESULT, 2026-12-11: ship ["décès"] alone. "sida" 40.0 -> 57.1, "le sida" 45.2 -> 58.8, one stranger
pair admitted ("aide au suicide" / "décès dû au SIDA", 64.0), harmless because "aide au suicide" is
itself a label and an exact match always passes. Rejected lists, and why:
  "dû"     folds to "du" (accents are dropped before comparing), so every "cancer du ..." loses a
           word: 86 strangers admitted, "cancer" -> "cancer du testicule" among them.
  "death"  identifies as often as it describes in English ("brain death" becomes "brain", which
           then admits "burn"): 42 strangers.
  "from"   adds 12 strangers ("falling" -> "falling from height") and fixes nothing: the English
           mentions already pass, "AIDS-related complications" scored 82.5.

  uv run --no-project --with rapidfuzz --with pymysql --with python-dotenv checks/measure-439-death-stopwords.py
"""
import os
import re
import sys

from rapidfuzz import fuzz

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rapidfuzz_query  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOGUE = os.path.join(REPO, "doc/sql/check-439-death-catalogue-20261211.txt")
FLOOR = 54.05

CANDIDATE = sys.argv[1].split(",") if len(sys.argv) > 1 else [
    "décès",
]

# (mention as extraction gives it, language, IDs that are a right answer)
POSITIVES = [
    ("sida", "fr", {175, 137, 32}),
    ("le sida", "fr", {175, 137, 32}),
    ("complications liées au sida", "fr", {175, 137, 32}),
    ("aids", "en", {175, 137, 32}),
    ("AIDS-related complications", "en", {175, 137}),
    ("death from AIDS-related complications", "en", {175}),
    ("scuba diving", "en", {288}),
    ("plongée sous-marine", "fr", {288}),
    ("cancer", "fr", {24}),
    ("overdose", "fr", {156, 142}),
    ("noyade", "fr", {183}),
    ("crise cardiaque", "fr", {29, 110, 352}),
    ("accidental death", "en", {253}),
    ("mort accidentelle", "fr", {253}),
    ("peine de mort", "fr", {258}),
    ("brain death", "en", {330}),
    ("sudden cardiac death", "en", {268}),
]


def load():
    rows = []
    for line in open(CATALOGUE, encoding="utf-8"):
        m = re.match(r"^\|\s*(\d+)\s*\|(.*)\|(.*)\|\s*(\d+)\s*\|\s*$", line)
        if m:
            rows.append((int(m.group(1)), m.group(2).strip(), m.group(3).strip()))
    return rows


def score(mention, label, words):
    a, b = mention.strip().lower(), label.strip().lower()
    if words:
        a = rapidfuzz_query.strip_franchise_words(a, words)
        b = rapidfuzz_query.strip_franchise_words(b, words)
    return fuzz.ratio(a, b)


def main():
    rows = load()
    label = {("en", i): en for i, en, fr in rows}
    label.update({("fr", i): fr for i, en, fr in rows})
    print(f"{len(rows)} causes; floor {FLOOR}; candidate stopwords: {CANDIDATE}\n")

    print("POSITIVES: best right answer, before -> after")
    for mention, lang, ids in POSITIVES:
        best = lambda w: max((score(mention, label[(lang, i)], w), i) for i in ids if (lang, i) in label)
        (b0, _), (b1, i1) = best(None), best(CANDIDATE)
        flag = "  NOW PASSES" if b0 < FLOOR <= b1 else ("  NOW FAILS" if b1 < FLOOR <= b0 else "")
        print(f"  {mention!r:42} {lang}  {b0:5.1f} -> {b1:5.1f}  ({label[(lang, i1)]}){flag}")
        # the stranger that would outrank the right answer once stripped, if any
        top = max(((score(mention, label[(lang, j)], CANDIDATE), j) for j, _, _ in rows if j not in ids))
        if top[0] >= FLOOR and top[0] >= b1:
            print(f"  {'':42}      a stranger scores {top[0]:.1f}: {label[(lang, top[1])]}")

    print("\nSTRANGERS newly admitted (label as mention against another label, same language)")
    new, twins = [], []
    for lang in ("en", "fr"):
        for i, *_ in rows:
            for j, *_ in rows:
                if i == j:
                    continue
                a, b = label[(lang, i)], label[(lang, j)]
                if a.lower() == b.lower():
                    continue
                s0, s1 = score(a, b, None), score(a, b, CANDIDATE)
                if s0 < FLOOR <= s1:
                    stripped_equal = (
                        rapidfuzz_query.strip_franchise_words(a.lower(), CANDIDATE)
                        == rapidfuzz_query.strip_franchise_words(b.lower(), CANDIDATE)
                    )
                    (twins if stripped_equal else new).append((lang, s0, s1, a, b))
    for lang, s0, s1, a, b in sorted(new):
        print(f"  {lang}  {s0:5.1f} -> {s1:5.1f}  {a!r} -> {b!r}")
    print(f"  total {len(new)} newly admitted; {len(twins)} pairs identical once stripped")
    for lang, s0, s1, a, b in twins:
        print(f"    identical: {lang} {a!r} / {b!r}")


if __name__ == "__main__":
    main()
