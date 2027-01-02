"""Offline check of the two rules behind "who is <character>?" (sql_shapes.py).

Run from the repository root: python checks/test-character-lookup-fallback.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import generated_sql_guard  # noqa: E402
from sql_shapes import credited_role_fallback_sql, who_is_entity  # noqa: E402

C = "T_WC_T2S_CHARACTER"
LOOKUP = (f"SELECT {C}.ID_CHARACTER, {C}.CHARACTER_NAME FROM {C} WHERE {C}.CHARACTER_NAME = 'Ugarte' "
          f"AND COALESCE({C}.DELETED, 0) = 0 ORDER BY ({C}.MOVIE_COUNT + {C}.SERIE_COUNT) DESC")
failures = []


def check(label, condition):
    print(("ok    " if condition else "FAIL  ") + label)
    if not condition:
        failures.append(label)


sql = credited_role_fallback_sql(LOOKUP)
check("plain lookup gives the credited persons", sql.count("CAST_CHARACTER = 'Ugarte'") == 2)
generated_sql_guard.validate_generated_sql(sql)
check("trailing LIMIT and semicolon", credited_role_fallback_sql(LOOKUP + " LIMIT 1;") == sql)
check("alias, conditions in the other order", credited_role_fallback_sql(
    f"SELECT c.ID_CHARACTER FROM {C} c WHERE COALESCE(c.DELETED, 0) = 0 AND c.CHARACTER_NAME = 'Ugarte'") == sql)
for quoted in ("'Miles O''Brien'", "'Miles O\\'Brien'", "'Rick AND Ilsa'"):
    check(f"name kept as quoted {quoted}", credited_role_fallback_sql(LOOKUP.replace("'Ugarte'", quoted)).count(quoted) == 2)
for label, other in {
    "another condition": LOOKUP.replace("ORDER BY", f"AND {C}.IS_REAL_PERSON = 1 ORDER BY"),
    "two names": LOOKUP.replace("ORDER BY", f"OR {C}.CHARACTER_NAME = 'Rick' ORDER BY"),
    "a ranking": f"SELECT {C}.ID_CHARACTER FROM {C} WHERE COALESCE({C}.DELETED, 0) = 0 ORDER BY {C}.MOVIE_COUNT DESC",
    "a join": f"SELECT 1 FROM {C} JOIN T_WC_T2S_PERSON_CHARACTER pc ON pc.ID_CHARACTER = {C}.ID_CHARACTER WHERE {C}.CHARACTER_NAME = 'Ugarte'",
    "another table": "SELECT ID_PERSON FROM T_WC_T2S_PERSON WHERE PERSON_NAME = 'Ugarte'",
    "a name holding SQL words (refused, never cut)": LOOKUP.replace("Ugarte", "X ORDER BY 1"),
    "no query": "",
}.items():
    check(f"no fallback for {label}", credited_role_fallback_sql(other) == "")

for question, expected in {
    "Who is {{Character_name1}}?": "character", "Qui est {{Character_name1}} ?": "character",
    "who's {{Person_name1}}": "person", "Who was {{Person_name1}}?": "person", "c\u2019est qui {{Character_name1}} ?": "character",
    "Who is the actor playing {{Character_name1}}?": "", "Who is {{Character_name1}} in {{Movie_title1}}?": "",
    "Who played {{Character_name1}}?": "", "": "",
}.items():
    check(f"who_is_entity({question!r}) == {expected!r}", who_is_entity(question) == expected)

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
