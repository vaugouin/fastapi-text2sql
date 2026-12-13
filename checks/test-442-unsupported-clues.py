"""Offline check of the FASTAPI-TEXT2SQL-442 guard (no API, no database).

The entity identification model lists in `unsupported_clues` the clues its answer does not
satisfy. A non-empty list withholds the guess: no retry question, and the model's question back
(or its justification) in `error`, read by question_decline as a clarification. The answer that
triggered the ticket is replayed: *Mean Streets* for a Naples riddle, refuted by the model itself.

    uv run --no-project --with-requirements requirements.txt checks/test-442-unsupported-clues.py
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import question_decline as qd  # noqa: E402
import text2sql as t2s  # noqa: E402

failures = 0
answers = []


def fake_call(**kwargs):
    return json.dumps(answers.pop(0))


def check(label, ok, detail=""):
    global failures
    print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  ({detail})"))
    failures += 0 if ok else 1


t2s._call_chat_llm = fake_call
QUESTION = "Le film de mafia de 1973 de Martin Scorsese qui se passe a Naples, sur un tueur russe"

# 1. The defect: a guess with two clues it does not satisfy, and a question back.
answers.append({"question": "Movie Mean Streets (1973)", "items": [], "authoritative_empty": False,
                "justification": "Mean Streets se deroule a New York, pas a Naples.",
                "unsupported_clues": ["set in Naples", "Russian hitman"],
                "error": "Mean Streets est le film le plus proche, mais il ne se passe pas a Naples : est-ce celui-la ?"})
p = t2s.f_resolve_complex_question_retry_payload(QUESTION, "default")
check("guess withheld: no retry question", p["retry_question"] == "", p["retry_question"])
check("guess withheld: has_error", p["has_error"] is True)
check("guess withheld: clues reported", p["unsupported_clues"] == ["set in Naples", "Russian hitman"], p["unsupported_clues"])
check("guess withheld: guess kept for the log", p["resolved"].get("guessed_question") == "Movie Mean Streets (1973)")
check("guess withheld: no identity target", p["identity_target"] is None and p["identity_seed"] is None)
d = qd.read_decline(p)
check("decline: read as a clarification with the model's question", d["kind"] == "clarification"
      and d["clarification"].startswith("Mean Streets est le film le plus proche"), d)

# 2. Same guess, no question back: the justification becomes the clarification.
answers.append({"question": "Movie Mean Streets (1973)", "items": [], "authoritative_empty": False,
                "justification": "Mean Streets se deroule a New York, pas a Naples.",
                "unsupported_clues": "set in Naples", "error": ""})
p = t2s.f_resolve_complex_question_retry_payload(QUESTION, "default")
check("no question back: justification used", qd.read_decline(p)["clarification"].startswith("Mean Streets se deroule"))
check("no question back: lone string read as one clue", p["unsupported_clues"] == ["set in Naples"], p["unsupported_clues"])

# 3. Every clue fits: unchanged, as before the field existed.
for clues in ([], None, "", [""], 42):
    answers.append({"question": "Movie Taxi Driver (1976)", "items": [], "authoritative_empty": False,
                    "justification": "", "error": "", "unsupported_clues": clues})
    p = t2s.f_resolve_complex_question_retry_payload(QUESTION, "default")
    check(f"no clue ({clues!r}): retry kept", p["retry_question"] == "Movie Taxi Driver (1976)"
          and not p["has_error"] and p["unsupported_clues"] == [], p)

# 4. An answer without the field (an older prompt, a cached run): unchanged.
answers.append({"question": "Movie Taxi Driver (1976)", "items": [], "authoritative_empty": False,
                "justification": "", "error": ""})
p = t2s.f_resolve_complex_question_retry_payload(QUESTION, "default")
check("field absent: retry kept", p["retry_question"] == "Movie Taxi Driver (1976)" and not p["has_error"])

# 5. Clues but nothing to withhold: an authoritative empty and an error keep their own path.
answers.append({"question": "", "items": [], "authoritative_empty": True, "justification": "x",
                "error": "", "unsupported_clues": ["y"]})
p = t2s.f_resolve_complex_question_retry_payload(QUESTION, "default")
check("authoritative empty: untouched", p["authoritative_empty"] and not p["has_error"]
      and "guessed_question" not in p["resolved"] and p["unsupported_clues"] == [])
answers.append({"question": "", "items": [], "authoritative_empty": False, "justification": "",
                "error": "Which film do you mean?", "unsupported_clues": ["y"]})
p = t2s.f_resolve_complex_question_retry_payload(QUESTION, "default")
check("model error: untouched", p["resolved"]["error"] == "Which film do you mean?"
      and "guessed_question" not in p["resolved"])

# 6. A list of candidates with items: items are withheld too.
answers.append({"question": "Movies A (1990), B (1991)", "authoritative_empty": False,
                "items": [{"type": "movie", "value": "A", "year": "1990"}, {"type": "movie", "value": "B", "year": "1991"}],
                "justification": "Neither is set in Naples.", "error": "", "unsupported_clues": ["set in Naples"]})
p = t2s.f_resolve_complex_question_retry_payload(QUESTION, "default")
check("list: withheld, items emptied", p["retry_question"] == "" and p["resolved"]["items"] == [])

# 7. Items with an empty question line: the retry would be built from the items, so they are
# withheld too. The JSON guardrail rejects this shape on the entity identification path today,
# so the guard is called directly: it must not depend on that guardrail staying as it is.
g, c = t2s.f_apply_unsupported_clues_guard(
    {"question": "", "authoritative_empty": False, "error": "", "justification": "Not set in Naples.",
     "items": [{"type": "movie", "value": "Mean Streets", "year": "1973"}], "unsupported_clues": ["set in Naples"]})
check("items without question: withheld", c == ["set in Naples"] and g["items"] == []
      and g["guessed_question"] == "Movie Mean Streets released in 1973"
      and t2s.f_build_retry_question_from_reasoning(g) == "", g)

# 8. The -367 second call (first answer: authoritative empty, no SQL ran). A withheld guess wins
# over the first answer, so the user gets the model's question; a plain failure does not.
answers.append({"question": "Movie Mean Streets (1973)", "items": [], "authoritative_empty": False,
                "justification": "Not set in Naples.", "unsupported_clues": ["set in Naples"],
                "error": "Mean Streets is the closest film, but it is not set in Naples: is that the one you mean?"})
p = t2s.f_resolve_complex_question_retry_payload(QUESTION, "default", t2s.COMPLEX_NO_QUERY_RAN_NOTE)
check("second call withheld: replaces the first answer", t2s.f_second_complex_payload_wins(p))
check("second call withheld: read as a clarification", qd.read_decline(p)["kind"] == "clarification")
answers.append({"question": "", "items": [], "authoritative_empty": False, "justification": "",
                "error": "Which film do you mean?"})
p = t2s.f_resolve_complex_question_retry_payload(QUESTION, "default", t2s.COMPLEX_NO_QUERY_RAN_NOTE)
check("second call failed: first answer kept", not t2s.f_second_complex_payload_wins(p))
check("second call fine: replaces the first answer", t2s.f_second_complex_payload_wins(
    {"has_error": False, "unsupported_clues": []}))
check("second call not a dict: first answer kept", not t2s.f_second_complex_payload_wins(None))

print("OK" if failures == 0 else f"{failures} FAILURE(S)")
sys.exit(1 if failures else 0)
