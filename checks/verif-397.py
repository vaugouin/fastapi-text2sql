#!/usr/bin/env python3
"""Offline check of FASTAPI-TEXT2SQL-397: "Oscar" is the Academy Awards, never "Osgar".

No API, no database, no LLM call. "Oscar" is no AWARD_NAME, so the exact award lexicon missed
and ChromaDB accepted "Osgar" (an unrelated prize) at fuzz 80; the SQL found nothing and the
demo drew a red "No" (judge campaign of 2026-12-13, questions 40 and 48). This checks the
`value_rewrites` of the Award_name entry (entity.apply_value_rewrites), the guard that keeps an
empty result after a near-neighbour match from being shown as a "No" (result_shape), and that
entity.py, main.py and the prompt are wired to both.

    uv run --no-project checks/verif-397.py
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8")

import result_shape as rs  # noqa: E402

failures = 0


def check(label, got, want):
    global failures
    ok = got == want
    failures += 0 if ok else 1
    print(f"{'ok  ' if ok else 'FAIL'} {label}: {got!r}" + ("" if ok else f" (want {want!r})"))


# entity.py imports ChromaDB and the database driver: take the one pure function from its source.
with open(os.path.join(ROOT, "entity.py"), encoding="utf-8") as handle:
    entity_src = handle.read()
start = entity_src.index("def apply_value_rewrites")
namespace = {"re": re}
exec(entity_src[start:entity_src.index("\n\n\n", start)], namespace)
rewrite = namespace["apply_value_rewrites"]

with open(os.path.join(ROOT, "data", "entity_resolution.json"), encoding="utf-8") as handle:
    config = json.load(handle)
award = next(e for e in config if e.get("placeholder_prefix") == "Award_name")
RULES = award.get("value_rewrites")
check("the Award_name entry declares its rewrites", isinstance(RULES, list) and len(RULES) >= 3, True)

# --- the family -------------------------------------------------------------------------------
for value in ("Oscar", "Oscars", "the Oscars", "OSCAR", "Academy Award", "Academy Awards",
              "les Oscars", "l'Oscar", "l’Oscar", "Oscars du cinéma", "cérémonie des Oscars"):
    check(f"family: {value!r}", rewrite(RULES, value), "Academy Awards")
# The French Cesar has the same gap: "César" alone is no AWARD_NAME, so it matched nothing.
for value in ("César", "césars", "les César", "Césars du cinéma", "César Awards", "cérémonie des César"):
    check(f"family: {value!r}", rewrite(RULES, value), "César Award")
# The BAFTAs, the Golden Globes and the Emmys have the same gap: "BAFTA" took the Britannia Awards
# ("BAFTA/LA" in French), the others matched nothing (FASTAPI-TEXT2SQL-462).
for value in ("bafta", "BAFTA", "BAFTAs", "les BAFTA", "a BAFTA Award", "BAFTA Film Awards"):
    check(f"family: {value!r}", rewrite(RULES, value), "British Academy Film Awards")
for value in ("Golden Globe", "golden globes", "the Golden Globes", "Golden Globe Award", "un Golden Globe"):
    check(f"family: {value!r}", rewrite(RULES, value), "Golden Globes")
for value in ("Emmy", "Emmys", "an Emmy", "Emmy Award", "Emmy Awards"):
    check(f"family: {value!r}", rewrite(RULES, value), "Emmy Award")
for value in ("Primetime Emmy", "Primetime Emmys", "Primetime Emmy Awards"):
    check(f"family: {value!r}", rewrite(RULES, value), "Primetime Emmy Award")
# --- a category -------------------------------------------------------------------------------
check("Oscar for Best Actress", rewrite(RULES, "Oscar for Best Actress"), "Academy Award for Best Actress")
check("the Oscar for the Best Picture", rewrite(RULES, "the Oscar for the Best Picture"), "Academy Award for Best Picture")
check("Best Director Oscar", rewrite(RULES, "Best Director Oscar"), "Academy Award for Best Director")
# --- left alone: stored names, other awards, near spellings -----------------------------------
for value in ("Oscar de la meilleure actrice", "Oscar d'honneur", "Student Academy Award", "Osgar",
              "Ophir Award", "BAFTA Fellowship", "BAFTA Cymru", "BAFTA/LA", "BAFTA Award for Best Film",
              "Golden Globe Award for Best Director", "Miss Golden Globe", "Daytime Emmy Award",
              "International Emmy Award", "Primetime Emmy Award for Outstanding Drama Series", "César du meilleur film", "César d'honneur", "Oscar Wilde Award"):
    check(f"left alone: {value!r}", rewrite(RULES, value), None)
# A stored category name may come back unchanged: entity.py acts only when the value changes.
check("a stored category name is kept", rewrite(RULES, "Academy Award for Best Actress") in (None, "Academy Award for Best Actress"), True)
check("no rules", rewrite(None, "Oscar"), None)
check("a broken rule is skipped", rewrite([{"pattern": "(", "replace": "x"}, {"pattern": "oscar", "replace": "y"}], "Oscar"), "y")

# --- doubtful_resolution ----------------------------------------------------------------------
OSGAR = {"placeholder": "{{Award_name1}}", "search_mode": "embeddings", "sought": "Oscar",
         "candidate": "Osgar", "exact_match": False, "rejected": False}
check("embeddings neighbour accepted: doubtful", rs.doubtful_resolution([OSGAR]), True)
check("embeddings exact name: not doubtful", rs.doubtful_resolution([dict(OSGAR, exact_match=True)]), False)
check("rejected candidate: not doubtful", rs.doubtful_resolution([dict(OSGAR, rejected=True)]), False)
check("lexicon exact: not doubtful",
      rs.doubtful_resolution([{"search_mode": "lexicon", "lexicon_stage": "exact", "rejected": False}]), False)
check("lexicon fuzzy: doubtful",
      rs.doubtful_resolution([{"search_mode": "lexicon", "lexicon_stage": "fuzzy", "rejected": False}]), True)
check("rapidfuzz person completed: not doubtful",
      rs.doubtful_resolution([{"search_mode": "rapidfuzz", "exact_match": False, "rejected": False}]), False)
check("nothing resolved", rs.doubtful_resolution(None), False)

# --- the classifier: no "No" on a doubtful resolution ------------------------------------------
YES_NO = {"task": "verdict", "focus": [], "requested_view": "", "source": "llm"}
plain = rs.classify_result("SELECT ...", [], "person", intent=YES_NO)
check("clean resolution, no row: verdict No, unchanged", plain["summary_facts"]["verdict"], "no")
doubt = rs.classify_result("SELECT ...", [], "person", intent=YES_NO, resolution_doubtful=True)
check("doubtful resolution, no row: no verdict", doubt["representation"] == "verdict", False)
COUNT0 = [{"index": 0, "data": {"AWARD_WIN_COUNT": 0}}]
check("clean resolution, count 0: verdict No",
      (rs.classify_result("SELECT COUNT(*) AS AWARD_WIN_COUNT ...", COUNT0, "", intent=YES_NO)["summary_facts"] or {}).get("verdict"), "no")
check("doubtful resolution, count 0: no verdict",
      (rs.classify_result("SELECT COUNT(*) AS AWARD_WIN_COUNT ...", COUNT0, "", intent=YES_NO,
                          resolution_doubtful=True)["summary_facts"] or {}).get("verdict"), None)
ROWS = [{"index": 0, "data": {"ID_PERSON": 5064, "PERSON_NAME": "Meryl Streep"}}]
check("rows keep their Yes on a doubtful resolution",
      rs.classify_result("SELECT ...", ROWS, "person", intent=YES_NO, resolution_doubtful=True)["summary_facts"]["verdict"], "yes")

# --- wiring -------------------------------------------------------------------------------------
check("entity.py rewrites the value before the strategies",
      'apply_value_rewrites(cfg.get("value_rewrites"), raw_value)' in entity_src, True)
check("entity.py refuses an embeddings neighbour after a rewrite", "no embeddings neighbour accepted" in entity_src, True)
with open(os.path.join(ROOT, "main.py"), encoding="utf-8") as handle:
    main_src = handle.read()
check("main.py tells the classifier", "resolution_doubtful=_resolution_doubtful" in main_src, True)
with open(os.path.join(ROOT, "data", "text_to_sql.md"), encoding="utf-8") as handle:
    prompt = handle.read()
# A family of families (Emmy Award > Primetime Emmy Award > its categories) needs the second level
# in every copy of the filter: the model follows the worked examples before the rule.
check("every family filter of the prompt goes down two levels",
      prompt.count("ID_AWARD_PARENT IN (SELECT"), prompt.count("LEFT JOIN T_WC_T2S_AWARD g ON g.ID_AWARD = p.ID_AWARD_PARENT"))
check("the prompt matches an award through its categories", "ID_AWARD_PARENT IN (SELECT" in prompt, True)

print("OK" if failures == 0 else f"{failures} FAILURE(S)")
sys.exit(1 if failures else 0)
