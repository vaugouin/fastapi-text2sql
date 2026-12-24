"""When a second Text2SQL pass on the persons' occupations would run (FASTAPI-TEXT2SQL-456).

LOG ONLY: nothing here changes an answer. main.py writes the decision into the response and its
log, so the rule can be judged on real traffic before any second pass exists.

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
     with the department or the credits, and declares nothing.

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

import json
import re
import unicodedata

import data_watcher

WORDS_FILE = "occupation_words.json"

# Values of `reason`, a closed list: a log reader groups on them.
REASON_ATTRIBUTE = "attribute_word"               # would run
REASON_DROPPED = "trade_dropped"                  # would run
REASON_NOT_DROPPED = "trade_not_dropped"          # stays closed: the first pass used the trade
REASON_DESCRIPTIVE = "descriptive_identification"  # stays closed: the stronger model's question

# Normalized form -> "film", "trade" or "attribute", and the word count of the longest form.
# One tuple, replaced whole, so a request never reads half of a hot reload.
_WORDS: tuple[dict[str, str], int] = ({}, 0)


def _normalize(text) -> str:
    """Lower case, no accent, every other character a space: "Chef d'orchestre" -> "chef d orchestre"."""
    s = str(text or "").lower().replace("œ", "oe")
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _with_plurals(form: str) -> set[str]:
    """The form, and its plurals on the last word or on the first ("acteurs de doublage")."""
    words = form.split()
    out = {form}
    for i in {0, len(words) - 1}:
        w = words[i]
        plurals = {w + "s", w + "x"}
        if w.endswith("y"):
            plurals.add(w[:-1] + "ies")
        if w.endswith("man"):
            plurals.add(w[:-3] + "men")
        out.update(" ".join(words[:i] + [p] + words[i + 1:]) for p in plurals)
    return out


def _build(content: str) -> tuple[dict[str, str], int]:
    data = json.loads(content)
    groups = [
        ("film", data["film_forms"]),
        ("trade", [form for forms in data["trades"].values() for form in forms]),
        ("attribute", data["attribute_forms"]),
    ]
    forms: dict[str, str] = {}
    for label, items in groups:
        for item in items:
            for form in _with_plurals(_normalize(item)):
                forms.setdefault(form, label)  # a film job wins over a trade written the same way
    if not forms or "" in forms:
        raise ValueError("empty word list or empty form")
    return forms, max(len(form.split()) for form in forms)


def _on_words_change(content: str) -> None:
    """Hot-reload callback. A broken file keeps the previous list, and never stops the API."""
    global _WORDS
    try:
        _WORDS = _build(content)
    except Exception as e:
        print(f"[occupation_pass] Failed to load {WORDS_FILE}, keeping previous: {type(e).__name__}: {e}")


data_watcher.register(WORDS_FILE, _on_words_change)


def _find(text) -> list[tuple[str, str]]:
    """(form, label) of each trade or attribute word, in order, each one once.

    The longest form is taken first and film jobs are matched too, then left out: that is how
    "costume designer" hides "designer".
    """
    forms, longest = _WORDS
    words, found, i = _normalize(text).split(), [], 0
    while i < len(words):
        for n in range(min(longest, len(words) - i), 0, -1):
            form = " ".join(words[i:i + n])
            label = forms.get(form)
            if label:
                if label != "film" and (form, label) not in found:
                    found.append((form, label))
                i += n
                break
        else:
            i += 1
    return found


def decide(question, dropped_clause, descriptive: bool = False) -> dict | None:
    """What the two locks say of one pass, or None when the question names no trade.

    `dropped_clause` is kept in the record because a pass that goes to the stronger model has its
    own overwritten by the retry: without it, a decision taken on that pass could not be checked.
    """
    found = _find(question)
    if not found:
        return None
    dropped = str(dropped_clause or "").strip()
    padded = f" {_normalize(dropped)} "
    # The clause is often in English under a French question, so any trade it names counts.
    trade_dropped = bool(_find(dropped)) or any(f" {form} " in padded for form, _ in found)
    if descriptive:
        would_run, reason = False, REASON_DESCRIPTIVE
    elif any(label == "attribute" for _, label in found):
        would_run, reason = True, REASON_ATTRIBUTE
    elif trade_dropped:
        would_run, reason = True, REASON_DROPPED
    else:
        would_run, reason = False, REASON_NOT_DROPPED
    return {
        "would_run": would_run,
        "reason": reason,
        "words": [form for form, _ in found],
        "dropped_clause": dropped,
    }
