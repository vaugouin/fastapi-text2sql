"""When a second Text2SQL pass on the persons' occupations runs, and what it is told (FASTAPI-TEXT2SQL-456).

decide() says whether the pass runs, notes() writes the block added to the unchanged Text2SQL
prompt, reply_problem() refuses a reply that is no better than the first query. main.py makes the
call and keeps the first query on any refusal. OCCUPATION_PASS=0 in the environment switches the
pass off: the decision is still logged.

The database holds each person's Wikidata occupations in T_WC_T2S_OCCUPATION and
T_WC_T2S_PERSON_OCCUPATION. The SQL model is not told about them, because they overlap with what
already works: "film director" and KNOWN_FOR_DEPARTMENT = 'Directing' agree on 32,165 persons,
but 29,302 more have the occupation only (2026-12-22). A model that saw both could change its
answer to "Japanese directors". So the tables are kept for a second pass, and only for a question
that opens two locks:

  a. the question names a trade that no film department and no credit covers ("politician",
     "chanteuse"), or a word that asks for the occupation itself ("profession", "métier");
  b. the first pass declared, in `dropped_clause`, that it left the trade out. A word that asks
     for the occupation opens this lock on its own: the first pass often answers such a question
     with the department or the credits, and declares nothing. Not when it answered with movies or
     series, though: "Films about the medical profession" is a search on a subject, and it works.

The names that extraction isolated (titles, persons, groups) are taken out before the search:
"Who directed Profession: Reporter?" asks for no occupation. In the same way the single word
"occupation" is not listed, only phrases that ask for a person's: it is also the military one,
as in "films about the German occupation of France".

A question that extraction classed `descriptive_identification` never opens the locks: it is a
riddle, and the stronger model answers it. Nor is a refusal of the first pass enough on its own:
"actors who died from the illness that killed the singer of Queen" is refused every time, and the
stronger model finds it.

The words are in data/occupation_words.json, written by hand and matched exactly. Do not load the
Wikidata names instead: with all 3,986 of them, which include "film", "king" and "original", 69
logged questions out of 3,576 opened both locks instead of 6, and the 63 others were all wrong
(2026-12-23). Do not use the closed-vocabulary matcher either: it reads "businessperson" as Sound.

No database and no model call here, so checks/verif-456.py runs offline.
"""

import html
import itertools
import json
import os
import re
import unicodedata
from typing import NamedTuple

import data_watcher
from generated_sql_guard import OCCUPATION_TABLES, GeneratedSqlRejected, validate_generated_sql

WORDS_FILE = "occupation_words.json"
NOTES_FILE = "occupation_pass.md"
ENABLED = os.getenv("OCCUPATION_PASS", "1").strip().lower() in {"1", "true", "yes", "on"}

# Values of `reason`, a closed list: a log reader groups on them.
REASON_ATTRIBUTE = "attribute_word"               # would run
REASON_DROPPED = "trade_dropped"                  # would run
REASON_NOT_DROPPED = "trade_not_dropped"          # stays closed: the first pass used the trade
REASON_NO_SQL = "no_first_pass_sql"               # stays closed: it failed or refused, so it used nothing
REASON_DESCRIPTIVE = "descriptive_identification"  # stays closed: the stronger model's question

# Extraction keys, without their number, whose value is a proper name. A topic or a department is
# not one: a trade can be extracted there, and taking it out would hide it.
_NAME_KEYS = frozenset({
    "Movie_title", "Serie_title", "Collection_name", "Source_work_name", "Song_name", "Person_name",
    "Character_name", "Company_name", "Group_name", "Network_name", "List_name", "Award_name",
    "Nomination_name",
})


class _Form(NamedTuple):
    label: str               # "film", "trade", "attribute", or "other" for a phrase that only hides
    trades: frozenset[str]   # the trades written this way
    broader: frozenset[str]  # those trades and the wider ones: a surgeon is a doctor


# Normalized form -> _Form, and the word count of the longest form.
# One tuple, replaced whole, so a request never reads half of a hot reload.
_WORDS: tuple[dict[str, _Form], int] = ({}, 0)
# Trade -> the OCCUPATION_NAME values that mean it, narrower trades included. Replaced whole too.
_DATABASE_NAMES: dict[str, tuple[str, ...]] = {}
_NOTES = ""


def _normalize(text) -> str:
    """Lower case, no accent, every other character a space: "Chef d'orchestre" -> "chef d orchestre".

    A client may send the apostrophe as "&#039;", which would leave a stray word "039".
    """
    s = html.unescape(str(text or "")).lower().replace("œ", "oe")
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _with_plurals(form: str) -> set[str]:
    """The form with any of its words in the plural: "acteurs de doublage", "danseurs étoiles".

    Some of the forms made here do not exist, and match nothing.
    """
    options = []
    for w in form.split():
        plurals = [w]
        if len(w) > 2:  # not "de", "d", "tv"; "dj" gets its "s" below
            plurals += [w + "s", w + "x"]
        if w.endswith(("s", "x", "z", "ch", "sh")):
            plurals.append(w + "es")
        if w.endswith("y"):
            plurals.append(w[:-1] + "ies")
        if w.endswith("man"):
            plurals.append(w[:-3] + "men")
        options.append(plurals)
    if len(options) == 1:
        options[0].append(form + "s")
    return {" ".join(words) for words in itertools.product(*options)}


def _build(content: str) -> tuple[dict[str, _Form], int]:
    data = json.loads(content)
    trades, parents = data["trades"], data["broader"]
    unknown = {name for child, wider in parents.items() for name in (child, *wider)} - set(trades)
    if unknown:
        raise ValueError(f"broader names unknown trades: {sorted(unknown)}")

    def with_wider(name: str) -> set[str]:
        seen, todo = set(), [name]
        while todo:
            current = todo.pop()
            if current not in seen:
                seen.add(current)
                todo.extend(parents.get(current, ()))
        return seen

    forms: dict[str, _Form] = {}

    def add(items, label: str, trade: str = "") -> None:
        own = frozenset({trade} if trade else ())
        wider = frozenset(with_wider(trade) if trade else ())
        for item in items:
            for form in _with_plurals(_normalize(item)):
                known = forms.get(form)
                if known is None:
                    forms[form] = _Form(label, own, wider)
                elif known.label == label == "trade":  # one word, two trades: "dramaturge"
                    forms[form] = _Form(label, known.trades | own, known.broader | wider)
                # else the first label stays: a film job wins over a trade written the same way

    add(data["film_forms"], "film")
    add(data["other_senses"], "other")
    for name, items in trades.items():
        add(items, "trade", name)
    add(data["attribute_forms"], "attribute")
    if not forms or "" in forms:
        raise ValueError("empty word list or empty form")
    return forms, max(len(form.split()) for form in forms)


def _build_database_names(content: str) -> dict[str, tuple[str, ...]]:
    """A person who is only a "guitarist" in Wikidata is a musician too, so a trade covers its
    narrower ones. A trade is named as in Wikidata, except those of `database_names`."""
    data = json.loads(content)
    trades, parents, own = data["trades"], data["broader"], data["database_names"]
    unknown = set(own) - set(trades)
    if unknown:
        raise ValueError(f"database_names names unknown trades: {sorted(unknown)}")
    result = {}
    for trade in trades:
        covered, todo = [], [trade]
        while todo:
            current = todo.pop(0)
            if current not in covered:
                covered.append(current)
                todo.extend(child for child, wider in parents.items() if current in wider)
        result[trade] = tuple(dict.fromkeys(name for t in covered for name in own.get(t, [t])))
    return result


def _on_words_change(content: str) -> None:
    """Hot-reload callback. A broken file keeps the previous list, and never stops the API."""
    global _WORDS, _DATABASE_NAMES
    try:
        words, names = _build(content), _build_database_names(content)
        _WORDS, _DATABASE_NAMES = words, names
    except Exception as e:
        print(f"[occupation_pass] Failed to load {WORDS_FILE}, keeping previous: {type(e).__name__}: {e}")


data_watcher.register(WORDS_FILE, _on_words_change)


def _on_notes_change(content: str) -> None:
    """Hot-reload callback. A file without its three fields keeps the previous text."""
    global _NOTES
    if all(field in content for field in ("{first_pass}", "{trades}", "{occupation_columns}")):
        _NOTES = content
    else:
        print(f"[occupation_pass] {NOTES_FILE} lacks a field, keeping previous")


data_watcher.register(NOTES_FILE, _on_notes_change)


def _names(extraction) -> list[str]:
    """The proper names of an extraction, normalized, longest first."""
    if not isinstance(extraction, dict):
        return []
    names = {_normalize(value) for key, value in extraction.items()
             if isinstance(value, str) and re.sub(r"\d+$", "", str(key)) in _NAME_KEYS}
    return sorted(names - {""}, key=len, reverse=True)


def _find(text, names=()) -> dict[str, _Form]:
    """The trade and attribute forms of a text, in order, each one once.

    The longest form is taken first and film jobs are matched too, then left out: that is how
    "costume designer" hides "designer".
    """
    forms, longest = _WORDS
    padded = f" {_normalize(text)} "
    for name in names:
        # "|" belongs to no form, so the words on each side of a name are not joined.
        while f" {name} " in padded:
            padded = padded.replace(f" {name} ", " | ")
    words, found, i = padded.split(), {}, 0
    while i < len(words):
        for n in range(min(longest, len(words) - i), 0, -1):
            text_form = " ".join(words[i:i + n])
            form = forms.get(text_form)
            if form:
                if form.label in ("trade", "attribute"):
                    found[text_form] = form
                i += n
                break
        else:
            i += 1
    return found


def _same_trade(a: _Form, b: _Form) -> bool:
    """True for one trade, in either language, or when one is a kind of the other."""
    return bool(a.trades & b.broader or b.trades & a.broader)


def decide(question, dropped_clause, descriptive: bool = False, extraction=None,
           has_sql: bool = True, result_entity: str = "") -> dict | None:
    """What the two locks say of one pass, or None when the question names no trade.

    `extraction` is the entity extraction of the pass, `has_sql` whether the pass wrote a query,
    `result_entity` what that query returns.
    `dropped_clause` is kept in the record because a later step can replace the one the response
    returns (the stronger model's retry, the SQL regeneration after a refused query): without it,
    a decision taken on this pass could not be checked. `dropped_words` are the words of the
    question that the clause names.
    """
    names = _names(extraction)
    found = _find(question, names)
    if not found:
        return None
    dropped = str(dropped_clause or "").strip()
    # The clause is often in English under a French question, so trades are compared, not words.
    # A clause that says "their occupation" names no trade: it stands for those of the question.
    in_clause = _find(dropped, names).values()
    asks_occupation = any(form.label == "attribute" for form in found.values()) and (
        result_entity not in ("movie", "serie", "movie_serie", "movie_image", "serie_image")
        or any(c.label == "attribute" for c in in_clause))
    dropped_words = [
        word for word, form in found.items()
        if form.label == "trade" and any(c.label == "attribute" or _same_trade(form, c) for c in in_clause)
    ]
    if descriptive:
        would_run, reason = False, REASON_DESCRIPTIVE
    elif asks_occupation:
        would_run, reason = True, REASON_ATTRIBUTE
    elif dropped_words:
        would_run, reason = True, REASON_DROPPED
    elif not has_sql:
        would_run, reason = False, REASON_NO_SQL
    else:
        would_run, reason = False, REASON_NOT_DROPPED
    return {
        "would_run": would_run,
        "reason": reason,
        "words": list(found),
        "dropped_words": dropped_words,
        "dropped_clause": dropped,
    }


def notes(decision: dict, question, extraction=None, ui_language: str = "en") -> str:
    """The block that shows the occupation tables to the SQL model, for one question.

    It gives the OCCUPATION_NAME values of each trade, because the model would have to guess them
    ("doctor" is stored as "physician"). It also names the placeholders that hide a trade:
    extraction can class "politicians" as a topic, and the model only sees {{Topic_name1}}.
    "" when a trade of the question has no name in the database: a guessed one would match nobody.
    """
    found = _find(question, _names(extraction))
    lines = []
    for word, form in found.items():
        names = list(dict.fromkeys(n for t in sorted(form.trades) for n in _DATABASE_NAMES.get(t, ())))
        if form.label == "trade" and not names:
            return ""
        if names:
            quoted = ", ".join("'" + n.replace("'", "''") + "'" for n in names)
            lines.append(f'- "{word}": OCCUPATION_NAME IN ({quoted})')
    if lines:
        lines.insert(0, "The trades of the question, with the names to compare, to copy as they are:")
    for key, value in (extraction.items() if isinstance(extraction, dict) else ()):
        prefix = re.sub(r"\d+$", "", str(key))
        # Only a value that is the dropped trade and nothing else: "teacher-student relationship"
        # is a real topic, and so is "boxers" when the first query used it.
        word = _normalize(value) if isinstance(value, str) and prefix not in _NAME_KEYS else ""
        if word and word in decision["dropped_words"]:
            lines.append(f'- {{{{{key}}}}} stands for the trade "{word}" here: do not write this placeholder in the SQL.')
    columns = ("o.ID_OCCUPATION, o.OCCUPATION_NAME, o.PERSON_COUNT, o.WIKIPEDIA_MAIN_IMAGE_URL"
               if ui_language != "fr" else
               "o.ID_OCCUPATION, COALESCE(o.OCCUPATION_NAME_FR, o.OCCUPATION_NAME) AS OCCUPATION_NAME, "
               "o.PERSON_COUNT, o.WIKIPEDIA_MAIN_IMAGE_URL")
    first = f'it dropped "{decision["dropped_clause"]}"' if decision["dropped_clause"] else "it did not read the occupations"
    values = {"first_pass": first, "trades": "\n".join(lines), "occupation_columns": f"`{columns}`"}
    # One pass over the template: a value that holds "{trades}" is not expanded again.
    return re.sub(r"\{(first_pass|trades|occupation_columns)\}", lambda m: values[m.group(1)], _NOTES)


# Outcomes that say something about the question. Any other one is an accident of this call: the
# first answer is served but not cached, or every later visitor would be served it too.
SETTLED = frozenset({"", "adopted", "declined", "left_to_stronger_model", "identity_lookup",
                     "no_database_name", "not_reached", "disabled"})


def reply_problem(reply, question_sent) -> str:
    """Why the reply of the second pass cannot replace the first query, "" when it can.

    Checked before it replaces anything. A placeholder stands for a value here, and some are
    written without quotes (BIRTH_YEAR = {{Birth_year1}}), which no SQL parser accepts.
    """
    if not isinstance(reply, dict):
        return "no_sql"
    if reply.get("requires_complex_resolution") or "not an occupation question" in str(reply.get("error") or ""):
        return "declined"
    sql = str(reply.get("sql_query") or "").strip()
    if reply.get("error") or not sql:
        return "no_sql"
    if not any(re.search(rf"\b{table}\b", sql, re.IGNORECASE) for table in OCCUPATION_TABLES):
        return "occupations_not_used"
    placeholders = set(re.findall(r"\{\{\s*(\w+)\s*\}\}", sql))
    if placeholders - set(re.findall(r"\{\{\s*(\w+)\s*\}\}", str(question_sent or ""))):
        return "unknown_placeholder"
    try:
        validate_generated_sql(re.sub(r"\{\{\s*\w+\s*\}\}", "1", sql))
    except GeneratedSqlRejected as exc:
        return f"rejected:{exc}"
    return ""
