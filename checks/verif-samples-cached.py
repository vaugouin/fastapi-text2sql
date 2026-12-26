#!/usr/bin/env python3
"""Offline check of GET /samples?cached=true: only the samples a visitor without a key can open.

No API, no database, no model. A fake connection holds cache rows and ratings; the check covers the
question text shared with the search, the row that must hold this very question, the open thumbs
down, the French fallback, and the wiring in main.py. The fill script is checked on a fake API.

    uv run --no-project checks/verif-samples-cached.py
"""
import ast
import html
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import feedback  # noqa: E402
import sql_cache  # noqa: E402

failures = []


def check(label, got, want):
    print("ok  " if got == want else "FAIL", label, "" if got == want else f"got {got!r}, want {want!r}")
    if got != want:
        failures.append(label)


class FakeConnection:
    """cache: [(hash, question)], disputed: hashes under an open thumbs down."""

    def __init__(self, cache, disputed=(), broken=False):
        self.cache, self.disputed, self.broken, self.rows = cache, set(disputed), broken, []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params):
        if query.count("%s") != len(params):
            raise AssertionError("placeholders and parameters differ")
        if "FEEDBACK" in query:
            if self.broken:
                raise RuntimeError("(1146, 'no table')")
            self.rows = [{"QUESTION_HASHED": h} for h in self.disputed if h in params]
        else:
            self.rows = [{"QUESTION_HASHED": h, "QUESTION": q} for h, q in self.cache if h in params]

    def fetchall(self):
        return self.rows


H = sql_cache.question_hash
check("same text as the search", sql_cache.normalize_question(" l\u2019a  b&#039; "), "l'a b'")
conn = FakeConnection([(H("l'eau"), "l'eau"), (H("Dune"), "Another question"), (H("Alien"), "Alien")])
check("cached, normalized, own question only",
      sql_cache.cached_questions(conn, ["l\u2019eau ", "Dune", "Alien", "Heat", ""], "001.001.021"), {"l\u2019eau ", "Alien"})
check("no question, no query", sql_cache.cached_questions(None, [], "x"), set())
check("more than one chunk", len(sql_cache.cached_questions(
    FakeConnection([(H(f"q{i}"), f"q{i}") for i in range(1201)]), [f"q{i}" for i in range(1201)], "x")), 1201)
check("missing feedback table hides nothing",
      feedback.f_open_negative_hashes(FakeConnection([], broken=True), ["a"], "en"), set())

source = (ROOT / "main.py").read_text(encoding="utf-8")
node = next(n for n in ast.parse(source).body if getattr(n, "name", "") == "_samples_served_by_cache")
scope = {"sql_cache": sql_cache, "feedback": feedback, "html": html, "strapiversionformatted": "x"}
exec(compile(ast.Module([node], []), "main.py", "exec"), scope)
rows = [
    {"ID_T2S_EVALUATION": 1, "QUESTION": "Alien", "QUESTION_FR": "", "INPUT_KIND": None},
    {"ID_T2S_EVALUATION": 2, "QUESTION": "Heat", "QUESTION_FR": "Heat FR", "INPUT_KIND": None},
    {"ID_T2S_EVALUATION": 3, "QUESTION": "Rated", "QUESTION_FR": None, "INPUT_KIND": None},
    {"ID_T2S_EVALUATION": 4, "QUESTION": "", "QUESTION_FR": None, "INPUT_KIND": "image"},
    {"ID_T2S_EVALUATION": 5, "QUESTION": "Absent", "QUESTION_FR": None, "INPUT_KIND": None},
]
conn = FakeConnection([(H(q), q) for q in ("Alien", "Heat FR", "Rated")], disputed=[H("Rated")])


def kept(language):
    return [r["ID_T2S_EVALUATION"] for r in scope["_samples_served_by_cache"](conn, rows, language)]


check("English: the French wording does not count", kept("en"), [1])
check("French: its wording, English when it is empty", kept("fr"), [1, 2])
check("the search and the samples share one normalization",
      "request.question = sql_cache.normalize_question(request.question)" in source, True)
check("the answer says it was filtered", '"cached_only": cached' in source, True)

spec = importlib.util.spec_from_file_location("fill", ROOT / "maintenance" / "fill-samples-cache.py")
fill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fill)
tree = [{"samples": [{"QUESTION": "a"}, {"QUESTION": "", "INPUT_KIND": "image"}],
         "categories": [{"samples": [{"QUESTION": "b"}, {"QUESTION": "a"}], "categories": []}]}]
check("each text sample once", sorted(fill.text_questions(tree)), ["a", "b"])


class FakeApi:
    def __init__(self, status, cost):
        self.status, self.cost, self.asked = status, cost, 0

    def call(self, path, payload=None, extra=None):
        self.asked += 1
        return self.status, {"llm_cost": {"total_usd": self.cost}}


api, spent = FakeApi(200, 1.0), [0.0]
check("the budget stops the run", (fill.fill(api, "en", list("abcdefgh"), "k", 3.0, spent, 1)[0], api.asked), (False, 3))
api = FakeApi(401, 0)
check("a refused key stops the run", (fill.fill(api, "en", list("abcd"), "k", 3.0, [0.0], 1)[0], api.asked), (False, 1))
check("the reason comes from the retry policy", fill.refusal({"complex_retry_cache_policy": "skipped:added_constraint (year 1977)"}), "added_constraint (year 1977)")
check("an empty first pass has a reason", fill.refusal({"messages": [{"text": "0 rows returned; skipping every cache write"}]}), "empty_result")
check("a cached answer has none", fill.refusal({"complex_retry_cache_policy": "stored", "result": [{}]}), "")

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
