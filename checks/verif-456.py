"""Offline check of the occupation pass decision (FASTAPI-TEXT2SQL-456), no database, no model.

The second Text2SQL pass on the persons' occupations must open on a question only an occupation
can answer, and stay closed on every question that already works. This check loads the real
data/occupation_words.json, then asserts the decision on both sides, the hot reload of a broken
word file, what the second pass is told, the replies it refuses, and the wiring in main.py.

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


def decision(name, question, dropped, expected, descriptive=False, **more):
    """expected: (would_run, reason), or None when the question names no trade."""
    d = op.decide(question, dropped, descriptive, **more)
    got = (d["would_run"], d["reason"]) if d else None
    check(name, got == expected, got)


# Would run: the trade was dropped, or the question asks for the occupation itself.
decision("trade dropped", "Japanese actors who are also politicians", "politicians", (True, op.REASON_DROPPED))
decision("French question, English clause", "Les réalisatrices qui sont aussi chanteuses", "who are also singers", (True, op.REASON_DROPPED))
decision("plural on the first word", "Les acteurs de doublage nés à Lyon", "voice actors", (True, op.REASON_DROPPED))
decision("apostrophe and accents", "Des films avec un chef d’orchestre", "chef d'orchestre", (True, op.REASON_DROPPED))
decision("occupation asked, nothing dropped", "What is the profession of Meryl Streep?", "", (True, op.REASON_ATTRIBUTE))
decision("French occupation asked", "Quels sont les métiers de Jeanne Moreau ?", None, (True, op.REASON_ATTRIBUTE))
decision("occupation dropped by a query on movies", "Films by someone with the same profession as Varda", "same profession",
         (True, op.REASON_ATTRIBUTE), result_entity="movie")
# Stays closed.
for q in ("Films about the medical profession", "Movies where a hitman changes profession", "Films sur les métiers du cinéma"):
    decision(f"subject of the works: {q!r}", q, "", (False, op.REASON_NOT_DROPPED), result_entity="movie")
decision("trade used by the first pass", "Films about a boxer", "", (False, op.REASON_NOT_DROPPED))
decision("another part dropped", "Films about a boxer with a happy ending", "happy ending", (False, op.REASON_NOT_DROPPED))
decision("a word is matched whole", "Films about a model", "remodeled house", (False, op.REASON_NOT_DROPPED))
decision("riddle", "The film where a nurse finds a suitcase", "a nurse", (False, op.REASON_DESCRIPTIVE), True)
decision("riddle, even with an attribute word", "The film where a man changes profession", "", (False, op.REASON_DESCRIPTIVE), True)
for q in ("Japanese directors", "Films by female screenwriters", "Best costume designers", "Les cascadeuses françaises",
          "Actors with a circus past", "Films policiers des années 70", "The career of Alain Delon", "", None):
    decision(f"no trade: {q!r}", q, "singers", None)

# "occupation" is also the military one: only the phrases that ask for a person's open.
for q in ("Films about the German occupation of France", "Films sur l'Occupation allemande", "Paris under the occupation",
          "Germany's occupation of Norway", "La France sous l'Occupation"):
    decision(f"military occupation: {q!r}", q, "", None)
# Asked live on 2026-12-24: the first pass compared KNOWN_FOR_DEPARTMENT and declared nothing.
varda = {"Person_name1": "Agnès Varda", "Person_name2": "Stanley Kubrick"}
decision("occupations in common", "Which occupations do Agnès Varda and Stanley Kubrick have in common?", "",
         (True, op.REASON_ATTRIBUTE), extraction=varda)
for q in ("What is Agnès Varda's occupation?", "What was the occupation of Agnès Varda?", "Who has the same occupation as Agnès Varda?",
          "Quelle était l'occupation d'Agnès Varda ?"):
    decision(f"occupation asked: {q!r}", q, "", (True, op.REASON_ATTRIBUTE), extraction=varda)
# A title or a name is not a trade; the same word outside the title still counts.
decision("title with an attribute word", "Who directed Profession: Reporter?", "", None, extraction={"Movie_title1": "Profession: Reporter"})
decision("title in the clause", "Actors in The Pianist and their mood", "the pianist", None, extraction={"Movie_title1": "The Pianist"})
decision("title beside a trade", "Singers in The Pianist", "the pianist", (False, op.REASON_NOT_DROPPED), extraction={"Movie_title1": "The Pianist"})
decision("trade beside a title", "Singers in The Pianist", "singers", (True, op.REASON_DROPPED), extraction={"Movie_title1": "The Pianist"})
decision("a topic is not a name", "Movies about singers", "singers", (True, op.REASON_DROPPED), extraction={"Topic_name1": "singers"})
decision("comics are not comedians", "Movies adapted from DC Comics with a dark mood", "adapted from DC Comics", None)
decision("stand-up comics are", "Actors who were stand-up comics", "comedians", (True, op.REASON_DROPPED))
# The clause must name the trade of the question.
decision("another trade dropped", "Films with a doctor and a happy ending set in a school", "the main character's teacher", (False, op.REASON_NOT_DROPPED))
decision("another health trade dropped", "Films with a doctor", "a nurse", (False, op.REASON_NOT_DROPPED))
decision("two sports are two trades", "Actors who were boxers", "swimmers", (False, op.REASON_NOT_DROPPED))
decision("a film job hides the trade in the clause", "Films about a designer", "costume designer", (False, op.REASON_NOT_DROPPED))
decision("wider trade in the clause", "Les acteurs qui ont été nageurs", "former athletes", (True, op.REASON_DROPPED))
decision("clause says occupation", "Actors who are also politicians", "their occupation", (True, op.REASON_DROPPED))
d = op.decide("Voice actors who are also politicians", "voice actors")
check("only the dropped trade is listed as dropped", (d["words"], d["dropped_words"]) == (["voice actors", "politicians"], ["voice actors"]), d)
# Plurals.
for q, clause in (("Voice actresses born in Japan", "voice actresses"), ("Stage actresses who won an Oscar", "stage actresses"),
                  ("Child actresses", "child actors"), ("Les auteurs-compositeurs qui ont joué dans un film", "songwriters"),
                  ("Les danseurs classiques", "ballet dancers"), ("Les danseuses étoiles", "ballet dancers"),
                  ("Les artistes lyriques", "opera singers"), ("Les acteurs pornographiques", "pornographic actors"),
                  ("Actors who were DJs", "DJs")):
    decision(f"plural: {q!r}", q, clause, (True, op.REASON_DROPPED))
check("compound trade kept whole", list(op._find("Les artistes lyriques")) == ["artistes lyriques"], op._find("Les artistes lyriques"))
# Apostrophe sent as an HTML entity.
decision("encoded apostrophe", "Actrices qui sont femmes d&#039;affaires", "businesswomen", (True, op.REASON_DROPPED))
check("encoded conductor is not a cook", list(op._find("Un chef d&#039;orchestre")) == ["chef d orchestre"], op._find("Un chef d&#039;orchestre"))
# A pass without SQL did not use the trade.
decision("no SQL, nothing dropped", "Actors who are also politicians", "", (False, op.REASON_NO_SQL), has_sql=False)
decision("no SQL, trade dropped", "Actors who are also politicians", "politicians", (True, op.REASON_DROPPED), has_sql=False)
decision("no SQL, riddle", "The film where a nurse finds a suitcase", "", (False, op.REASON_DESCRIPTIVE), True, has_sql=False)

d = op.decide("Singers and dancers, singers first", " dancers ")
check("words once each, clause kept", (d["words"], d["dropped_clause"]) == (["singers", "dancers"], "dancers"), d)

before = op._WORDS
for name, content in [("not JSON", "{"), ("missing key", '{"film_forms": []}'),
                      ("empty form", '{"film_forms": [""], "attribute_forms": [], "other_senses": [], "trades": {}, "database_names": {}, "broader": {}}'),
                      ("empty list", '{"film_forms": [], "attribute_forms": [], "other_senses": [], "trades": {}, "database_names": {}, "broader": {}}'),
                      ("unknown wider trade", '{"film_forms": ["actor"], "attribute_forms": [], "other_senses": [], "trades": {}, "database_names": {}, "broader": {"x": ["y"]}}')]:
    op._on_words_change(content)
    check(f"broken word file keeps the previous list: {name}", op._WORDS is before)

# What the second pass is told.
import json  # noqa: E402
words = json.loads((ROOT / "data" / "occupation_words.json").read_text(encoding="utf-8"))


def told(question, clause="", **more):
    return op.notes(op.decide(question, clause, extraction=more.get("extraction")), question, **more)


n = told("Actors who were also doctors", "doctors")
check("database name of a trade", "'physician', 'surgeon', 'psychiatrist'" in n and '"doctors"' in n, n[-900:])
check("every field is filled", not any(f in n for f in ("{first_pass}", "{trades}", "{occupation_columns}")))
check("the dropped clause is told", 'it dropped "doctors"' in n)
check("no database name, no pass", told("Actors who were senators", "senators") == "")
n = told("Films about singers", "singers", extraction={"question": "Films about {{Topic_name1}}", "Topic_name1": "singers"})
check("a placeholder that hides a trade is told", '{{Topic_name1}} stands for the trade "singers"' in n)
n = told("Quels sont les métiers de Jeanne Moreau ?", extraction={"Person_name1": "Jeanne Moreau"}, ui_language="fr")
check("French names, no trade line", "OCCUPATION_NAME_FR, o.OCCUPATION_NAME) AS OCCUPATION_NAME" in n and "The trades of the question" not in n)
check("a clause cannot open a field", "{trades}" in told("Actors who are politicians", "politicians {trades}"))
check("no name in the pool of an unknown trade", set(op._DATABASE_NAMES) == set(words["trades"]))

# What may replace the first query.
good = "SELECT o.ID_OCCUPATION, o.OCCUPATION_NAME FROM T_WC_T2S_OCCUPATION o WHERE o.DELETED = 0 ORDER BY o.PERSON_COUNT DESC"
for name, sql, expected in [
    ("good query", good, ""), ("no query", "", "no_sql"),
    ("same query as the first pass", "SELECT ID_PERSON FROM T_WC_T2S_PERSON", "occupations_not_used"),
    ("invented placeholder", good.replace("o.DELETED = 0", "o.OCCUPATION_NAME = '{{Occupation_name1}}'"), "unknown_placeholder"),
    ("placeholder of the question", good.replace("o.DELETED = 0", "o.OCCUPATION_NAME = '{{Topic_name1}}'"), ""),
    ("year placeholder without quotes", good.replace("o.DELETED = 0", "o.ID_OCCUPATION = {{Birth_year1}}"), ""),
    ("another table", good.replace("WHERE", "JOIN T_WC_T2S_CACHE c ON 1 = 1 WHERE"), "rejected:table_not_allowed"),
]:
    got = op.reply_problem({"sql_query": sql}, "Films about {{Topic_name1}} {{Birth_year1}}")
    check(f"reply: {name}", got == expected, got)

for name, reply, expected in [("declined with a query", {"sql_query": good, "error": "not an occupation question"}, "declined"),
                              ("asks for the stronger model", {"sql_query": good, "requires_complex_resolution": True}, "declined"),
                              ("provider error", {"error": "Error: timeout"}, "no_sql"), ("not a dict", None, "no_sql")]:
    check(f"reply: {name}", op.reply_problem(reply, "") == expected, op.reply_problem(reply, ""))
check("an accident is not cached, a refusal is", "no_sql" not in op.SETTLED and "failed" not in op.SETTLED and "declined" in op.SETTLED)
n = told("Movies about a teacher-student relationship starring a singer", "a singer", extraction={"Topic_name1": "teacher-student relationship"})
check("a topic that contains a trade stays a topic", "Topic_name1" not in n)

# Wiring in main.py.
source = (ROOT / "main.py").read_text(encoding="utf-8")
tree = ast.parse(source)
calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) == "occupation_pass.decide"]
check("decide() is called twice: with a first query, and without", len(calls) == 2)
check("extraction and has_sql are passed", all({"descriptive", "extraction", "has_sql"} <= {a.arg for a in c.keywords} for c in calls))
check("each call is inside a try", all(any(isinstance(t, ast.Try) and t.lineno < c.lineno < t.end_lineno and t.end_lineno - t.lineno < 120
                                           for t in ast.walk(tree)) for c in calls))
check("the pass runs before the answer-entity guard", source.index("occupation_pass.notes(") < source.index("_guard_entity = expected_result_entity"))
check("the guard leaves its query alone", "and not stroccupationnotes and _guard_entity in _RESULT_ENTITY_SOURCES" in source)
check("the classifier is not offered occupation", source.count("_CLASSIFIER_ENTITIES") == 3 and 'if e != "occupation"' in source)
check("the three shared cache writes are closed to it", source.count("and not intoccupationdue") == 3)
check("the regeneration sees the occupation tables", "(placeholder_notes_block, stroccupationnotes)" in source)

print(f"\n{'ALL OK' if not failures else str(len(failures)) + ' FAILED: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
