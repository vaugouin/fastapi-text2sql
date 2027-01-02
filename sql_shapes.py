"""Structural predicates over a generated SQL query.

Pure string analysis, no database and no LLM: these functions answer "what shape does
this query have?", never "is this query right?". They exist so the runtime guard in
main.py and the measurement script analyze-complex-retry-logs.py apply the EXACT same
predicate. A guard measured with a different rule than the one it runs is a number about
nothing.
"""
import re

# --- Person-role collapse (FASTAPI-TEXT2SQL-211) --------------------------------------
# A question that designates its answer by a ROLE while naming a DIFFERENT person as a
# property of the work ("the costume designer of Capote with Philip Seymour Hoffman") is
# about two distinct humans. The generator sometimes folds them into one, pinning the
# ID_PERSON of the person being LISTED to the ID_PERSON of the person being NAMED:
#
#   AND T_WC_T2S_PERSON_MOVIE.ID_PERSON IN (
#         SELECT ID_PERSON FROM T_WC_T2S_PERSON_MOVIE
#         WHERE ID_MOVIE = T_WC_T2S_MOVIE.ID_MOVIE AND CREDIT_TYPE = 'cast'
#           AND ID_PERSON = (SELECT ID_PERSON FROM T_WC_T2S_PERSON
#                            WHERE PERSON_NAME = 'Philip Seymour Hoffman'))
#
# which reads "give me the costume designer, provided she is Philip Seymour Hoffman".
# Valid SQL, executes without error, empty by construction. Observed four times between
# 2026-08-25 and 2026-08-26 (logs 20260825-180503, -180636, -180913, 20260826-092145).
#
# The prompt-level fix is the "Two persons, two roles" rule in data/text_to_sql.md; this
# is the runtime belt behind it. It is a SUSPICION, not a proof: the same shape is
# legitimate when a question really is about one human in two roles ("who directed and
# starred in Unforgiven"), which is why a person pinned BY NAME inside the subquery is
# required. Firing wrongly costs one stronger-model call on a result that was ALREADY
# empty; missing it costs the user a silent "no results" on an answerable question. That
# asymmetry is the whole design.
_PERSON_CREDIT_TABLE_RE = re.compile(r"\bT_WC_T2S_PERSON_(?:MOVIE|SERIE)\b", re.IGNORECASE)
_PERSON_ID_SUBQUERY_RE = re.compile(r"\bID_PERSON\s*(?:=|\bIN\b)\s*\(", re.IGNORECASE)
_PINNED_PERSON_NAME_RE = re.compile(r"\bPERSON_NAME\b|\{\{Person_name\d*\}\}", re.IGNORECASE)


def _balanced_block(text, open_index):
    """Return what sits between the parenthesis at open_index and its matching close.

    Args:
        text: The SQL string to read.
        open_index: Index of the opening parenthesis.

    Returns:
        The inner text, or "" when the parenthesis is never closed.
    """
    depth = 0
    for index in range(open_index, len(text)):
        char = text[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return text[open_index + 1:index]
    return ""


def detect_person_role_collapse(sql_query, result_entity):
    """Tell whether a person-listing query pins its answer to a person named in the question.

    Fires when a query whose answer entity is `person` constrains an `ID_PERSON` to a
    subquery that both reads a person-credit table and pins a person by name. That
    combination can only ever return the named person, so a question asking for somebody
    else by role comes back empty whatever the data holds. See the block comment above.

    Args:
        sql_query: The SQL actually executed, entity values already substituted. The
            anonymized form works too: `{{Person_nameN}}` counts as a pin.
        result_entity: The answer entity the pipeline settled on.

    Returns:
        True when the collapse shape is present, False otherwise.
    """
    if not sql_query or str(result_entity or "").strip().lower() != "person":
        return False
    for match in _PERSON_ID_SUBQUERY_RE.finditer(sql_query):
        block = _balanced_block(sql_query, match.end() - 1)
        if not block.lstrip().upper().startswith("SELECT"):
            continue
        if _PERSON_CREDIT_TABLE_RE.search(block) and _PINNED_PERSON_NAME_RE.search(block):
            return True
    return False


# --- Paging: only the statement's own trailing LIMIT -------------------
# The execution block used to strip every `LIMIT n` it found anywhere in the SQL before
# appending its page, including one inside a recursive CTE, a derived table or one branch of
# a UNION, which silently changed the meaning of the query (the phase 3 study, 2026-11-11:
# the model writes WITH RECURSIVE on its own for remake chains). Only the LIMIT that ends
# the statement is the model's page size; an inner one belongs to the query.
_TRAILING_LIMIT_RE = re.compile(
    r"\s+LIMIT\s+(\d+)(?:\s+OFFSET\s+(\d+)|\s*,\s*(\d+))?\s*;?\s*$", re.IGNORECASE)


_CHARACTER_CARD_FROM = re.compile(r"\bFROM\s+T_WC_T2S_CHARACTER\b(?:\s+(?:AS\s+)?(?!WHERE\b)\w+)?\s+WHERE\b(.*?)(?:\bORDER\s+BY\b.*)?$", re.IGNORECASE | re.DOTALL)
_CHARACTER_NAME_IS = re.compile(r"(?:\w+\.)?CHARACTER_NAME\s*=\s*('(?:[^'\\]|''|\\.)*')", re.IGNORECASE | re.DOTALL)
_NOT_DELETED = re.compile(r"COALESCE\s*\(\s*(?:\w+\.)?DELETED\s*,\s*0\s*\)\s*=\s*0", re.IGNORECASE)


_WHO_IS = re.compile(
    r"^\s*(?:who\s+is|who's|who\s+was|qui\s+est|qui\s+était|c'est\s+qui)\s+\{\{(Character|Person)_name\d+\}\}\s*[?.!]*\s*$",
    re.IGNORECASE)


def who_is_entity(question_anonymized):
    """"character" or "person" for a bare "who is {{X}}?", "" for any other question.

    The placeholder chosen by the extraction decides, because the value is then resolved against
    that table. The classifier reads the name alone and disagrees on historical figures: on
    2027-01-02 it said person for Louis XIV, Cleopatra and Elizabeth I, extracted as characters,
    and the answer-entity guard then rewrote a right query into the list of their actors.
    """
    found = _WHO_IS.match((question_anonymized or "").replace("\u2019", "'"))
    return found.group(1).lower() if found else ""


def credited_role_fallback_sql(sql_query):
    """SQL of the persons credited with a role, for a query that only looks a character up by name.

    "Who is Ugarte?" is answered from T_WC_T2S_CHARACTER, which holds the well-known characters
    only: the hero of a single film exists as the text of a cast credit and nowhere else, so the
    lookup finds no row. The answer is then the actor credited with the role. Returns "" for any
    query that is not that plain lookup (a join, another condition, a ranking): an empty result
    means something else there. The quoted name is carried over as it stands, quotes included.
    """
    text = split_trailing_limit((sql_query or "").strip().rstrip(";"))[0].strip()
    found = _CHARACTER_CARD_FROM.search(text)
    if not found:
        return ""
    names = _CHARACTER_NAME_IS.findall(found.group(1))
    left = _NOT_DELETED.sub("", _CHARACTER_NAME_IS.sub("", found.group(1)))
    if len(names) != 1 or re.sub(r"\bAND\b|[\s()]", "", left, flags=re.IGNORECASE):
        return ""
    role = names[0]
    return (
        "SELECT DISTINCT T_WC_T2S_PERSON.ID_PERSON, T_WC_T2S_PERSON.PERSON_NAME, T_WC_T2S_PERSON.POPULARITY, "
        "T_WC_T2S_PERSON.KNOWN_FOR_DEPARTMENT, T_WC_T2S_PERSON.BIRTH_YEAR, T_WC_T2S_PERSON.DEATH_YEAR, "
        "T_WC_T2S_PERSON.PROFILE_PATH FROM T_WC_T2S_PERSON JOIN ("
        f"SELECT ID_PERSON FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER = {role} "
        f"UNION SELECT ID_PERSON FROM T_WC_T2S_PERSON_SERIE WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER = {role}"
        ") cr ON cr.ID_PERSON = T_WC_T2S_PERSON.ID_PERSON ORDER BY T_WC_T2S_PERSON.POPULARITY DESC"
    )


def split_trailing_limit(sql_query):
    """(sql without its trailing LIMIT, limit, offset); limit and offset None when the
    statement does not end with one. `LIMIT n OFFSET m` and MariaDB's `LIMIT m, n` both read;
    a trailing semicolon goes with the clause. Any LIMIT inside the statement is kept."""
    text = sql_query or ""
    m = _TRAILING_LIMIT_RE.search(text)
    if not m:
        return text.rstrip().rstrip(";").rstrip(), None, None
    if m.group(3) is not None:
        offset, limit = int(m.group(1)), int(m.group(3))
    else:
        limit, offset = int(m.group(1)), int(m.group(2) or 0)
    return text[:m.start()].rstrip(), limit, offset
