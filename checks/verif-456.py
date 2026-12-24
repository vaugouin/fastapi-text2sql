"""Offline check of the occupation pass decision (FASTAPI-TEXT2SQL-456), no database, no model.

The second Text2SQL pass on the persons' occupations must open on a question only an occupation
can answer, and stay closed on every question that already works. This check loads the real
data/occupation_words.json, then asserts the decision on both sides, the hot reload of a broken
word file, and the wiring in main.py: the pass is log only, so the block that calls it may write
its own record and the messages, and nothing the answer is made of.

    python checks/verif-456.py
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import occupation_pass as op  # noqa: E402

failures = []


def check(name, ok, got=""):
    print("OK  " if ok else "FAIL", name, "" if ok else got)
    if not ok:
        failures.append(name)


def decision(name, question, dropped, expected, descriptive=False):
    """expected: (would_run, reason), or None when the question names no trade."""
    d = op.decide(question, dropped, descriptive)
    got = (d["would_run"], d["reason"]) if d else None
    check(name, got == expected, got)


# Would run: the trade was dropped, or the question asks for the occupation itself.
decision("trade dropped", "Japanese actors who are also politicians", "politicians", (True, op.REASON_DROPPED))
decision("French question, English clause", "Les réalisatrices qui sont aussi chanteuses", "who are also singers", (True, op.REASON_DROPPED))
decision("plural on the first word", "Les acteurs de doublage nés à Lyon", "voice actors", (True, op.REASON_DROPPED))
decision("apostrophe and accents", "Des films avec un chef d’orchestre", "chef d'orchestre", (True, op.REASON_DROPPED))
decision("occupation asked, nothing dropped", "What is the profession of Meryl Streep?", "", (True, op.REASON_ATTRIBUTE))
decision("French occupation asked", "Quels sont les métiers de Jeanne Moreau ?", None, (True, op.REASON_ATTRIBUTE))
# Stays closed.
decision("trade used by the first pass", "Films about a boxer", "", (False, op.REASON_NOT_DROPPED))
decision("another part dropped", "Films about a boxer with a happy ending", "happy ending", (False, op.REASON_NOT_DROPPED))
decision("a word is matched whole", "Films about a model", "remodeled house", (False, op.REASON_NOT_DROPPED))
decision("riddle", "The film where a nurse finds a suitcase", "a nurse", (False, op.REASON_DESCRIPTIVE), True)
decision("riddle, even with an attribute word", "The film where a man changes profession", "", (False, op.REASON_DESCRIPTIVE), True)
for q in ("Japanese directors", "Films by female screenwriters", "Best costume designers", "Les cascadeuses françaises",
          "Actors with a circus past", "Films policiers des années 70", "The career of Alain Delon", "", None):
    decision(f"no trade: {q!r}", q, "singers", None)

d = op.decide("Singers and dancers, singers first", " dancers ")
check("words once each, clause kept", (d["words"], d["dropped_clause"]) == (["singers", "dancers"], "dancers"), d)

before = op._WORDS
for name, content in [("not JSON", "{"), ("missing key", '{"film_forms": []}'),
                      ("empty form", '{"film_forms": [""], "attribute_forms": [], "trades": {}}'),
                      ("empty list", '{"film_forms": [], "attribute_forms": [], "trades": {}}')]:
    op._on_words_change(content)
    check(f"broken word file keeps the previous list: {name}", op._WORDS is before)

# Wiring: find the block of main.py that calls decide().
tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
calls = [n for n in ast.walk(tree) if isinstance(n, ast.Try)
         and any(isinstance(c, ast.Call) and ast.unparse(c.func) == "occupation_pass.decide"
                 for s in n.body for c in ast.walk(s) if not isinstance(s, ast.Try))]
block = min(calls, key=lambda n: n.end_lineno - n.lineno, default=None)
check("main.py calls decide() inside a try", block is not None)
if block:
    written = {t.id for n in ast.walk(block) if isinstance(n, (ast.Assign, ast.AugAssign))
               for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
    check("the block writes its record and nothing else", written == {"dctoccupationpass", "position_counter"}, written)
    check("the block cannot leave the request", not any(isinstance(n, (ast.Return, ast.Raise, ast.Await)) for n in ast.walk(block)))
reads = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "dctoccupationpass" and isinstance(n.ctx, ast.Load)
         and not (block and block.lineno <= n.lineno <= block.end_lineno)]
check("the record is read twice, by the two response fields", len(reads) == 2, [n.lineno for n in reads])

print(f"\n{'ALL OK' if not failures else str(len(failures)) + ' FAILED: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
