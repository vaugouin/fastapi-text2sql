#!/usr/bin/env python3
"""Offline check of FASTAPI-TEXT2SQL-295: a declined question answers the person who asked.

No API, no database, no LLM call. A question that ends with no SQL to run used to return
"Complex entity resolution is required before SQL generation" in `error`, with no `error_code`;
the web front printed it to visitors. This checks question_decline.py (what the stronger model
said is read and kept, Text2SQL's own refusal is read and de-anonymized, a sentence that
announces rows is dropped, the code and the sentence chosen for each routing), the classifier gate
(no row is not the verdict "No" when no query answered), and that main.py is wired to both.

    uv run --no-project checks/verif-295.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8")

import question_decline as qd  # noqa: E402
import result_shape as rs  # noqa: E402

failures = 0


def check(label, got, want):
    global failures
    ok = got == want
    failures += 0 if ok else 1
    print(f"{'ok  ' if ok else 'FAIL'} {label}: {got!r}" + ("" if ok else f" (want {want!r})"))


OLD_ERROR = "Complex entity resolution is required before SQL generation"
# Built from its code point: the long dash is banned from every text written for a reader, and
# this file must be able to say so without containing one.
LONG_DASH = chr(0x2014)

# --- read_decline: the shapes text2sql.f_resolve_complex_question really returns -------------
# Measured on green (1.1.21) on 2026-12-09, "What is the Woody Allen movie with a bird and a snail?"
ASKED = {"resolved": {"question": "", "items": [],
                      "justification": "The bird and snail clues do not reliably identify a Woody Allen film.",
                      "error": "Do you remember what happens in the scene with the bird or the snail?",
                      "authoritative_empty": False},
         "has_error": True, "authoritative_empty": False}
d = qd.read_decline(ASKED)
check("the model's question to the user is kept", (d["kind"], d["clarification"]),
      ("clarification", "Do you remember what happens in the scene with the bird or the snail?"))
check("its justification is kept", d["justification"], "The bird and snail clues do not reliably identify a Woody Allen film.")
check("authoritative empty: no clarification",
      qd.read_decline({"resolved": {"question": "", "items": [], "error": "", "justification": "The database result stands.",
                                    "authoritative_empty": True}, "authoritative_empty": True})["kind"], "authoritative_empty")
check("a well-formed answer with nothing to retry",
      qd.read_decline({"resolved": {"question": "", "items": [], "error": "", "justification": ""}})["kind"], "no_question")
for label, resolved in (
    ("failed call", {"error": "LLM API call failed: Error code: 429 - rate limit"}),
    ("guardrail failure", {"error": "JSON guardrail: missing keys", "raw_content": "{}"}),
    ("unparsed JSON", {"error": "JSON parsing failed: Expecting value", "raw_content": "oops"}),
    ("not a dict", "boom"),
):
    d = qd.read_decline({"resolved": resolved, "has_error": True})
    check(f"{label}: a provider or parser text is never a clarification", (d["kind"], d["clarification"]), ("call_failed", ""))
check("no payload at all", qd.read_decline(None)["kind"], "call_failed")

# --- usable_sentence ---------------------------------------------------------------------------
check("whitespace collapsed", qd.usable_sentence("  Which  film\n do you mean? "), "Which film do you mean?")
check("a surviving placeholder is refused", qd.usable_sentence("Which film of {{Person_name1}} do you mean?"), "")
check("an over-long text is refused", qd.usable_sentence("x" * (qd.MAX_SENTENCE_CHARS + 1)), "")
check("empty", qd.usable_sentence(None), "")

# --- model_refusal and fill_placeholders: the refusal Text2SQL writes in its own `error` ---------
# Campaign 1.1.21 EN, evaluation 2998 "Which songs are used in Guardians of the Galaxy (2014)?"
SONGS = "I can look up {{Movie_title1}} ({{Release_year1}}), but this database does not contain songs used in movies."
SONGS_EXTRACTION = {"question": "Which songs are used in {{Movie_title1}} ({{Release_year1}})?", "query_mode": "named_entity_query",
                    "Movie_title1": "Guardians of the Galaxy", "Release_year1": "2014"}
check("a refusal written by the model is read", qd.model_refusal({"error": SONGS, "justification": ""}), SONGS)
check("a refusal alone in the JSON is read too", qd.model_refusal({"error": SONGS}), SONGS)
for label, payload in (
    ("exception text", {"error": "Error: Error code: 429 - rate limit"}),
    ("parser failure", {"error": "JSON parsing failed: Expecting value", "raw_content": "oops"}),
    ("guardrail failure", {"error": "JSON guardrail: bad type", "raw_content": "{}"}),
    ("truncated JSON", {"error": "Incomplete JSON response from API", "raw_content": "{"}),
    ("no error", {"sql_query": "", "requires_complex_resolution": True, "error": ""}),
    ("not a dict", "boom"),
):
    check(f"{label}: not a refusal", qd.model_refusal(payload), "")
check("the user's own words are put back",
      qd.fill_placeholders(SONGS, SONGS_EXTRACTION),
      "I can look up Guardians of the Galaxy (2014), but this database does not contain songs used in movies.")
check("a placeholder nobody extracted stays, and the sentence is then refused",
      qd.usable_sentence(qd.fill_placeholders("Films of {{Person_name1}} and {{Person_name2}}", {"Person_name1": "Louis de Funès"})), "")
check("no extraction: text unchanged", qd.fill_placeholders(SONGS, None), SONGS)

# --- announces_rows -----------------------------------------------------------------------------
for sentence in ("Here are the Parisian locations associated with Amélie.", "Here is the movie Taxi Driver (1976).",
                 "Voici les films inspirés d’une histoire vraie.", " voilà les films"):
    check(f"announces rows: {sentence[:30]!r}", qd.announces_rows(sentence), True)
for sentence in ("I can’t reliably identify the movies from that scene alone.", "Which people do you mean?",
                 "Pouvez-vous préciser de quel film, série ou autre élément vous parlez ?", ""):
    check(f"does not announce rows: {sentence[:30]!r}", qd.announces_rows(sentence), False)

# --- response_fields: code, error and answer for each way a question is declined -----------------
f = qd.response_fields("descriptive_identification", qd.read_decline(ASKED), "", "en")
check("clarification from the stronger model", (f["error_code"], f["answer"], f["source"]),
      (qd.CODE_CLARIFICATION, "Do you remember what happens in the scene with the bird or the snail?", "complex_model"))
f = qd.response_fields("unbacked_entity_literal", qd.read_decline(ASKED), "Here are films.", "en")
check("a sentence that announces rows never hides the model's question", (f["error_code"], f["source"]),
      (qd.CODE_CLARIFICATION, "complex_model"))
f = qd.response_fields("descriptive_identification", None, "", "fr")
check("description nobody identified, French fallback", (f["error_code"], f["source"], f["answer"].startswith("Je n'ai pas réussi")),
      (qd.CODE_CLARIFICATION, "fallback", True))
# Campaign 1.1.21 EN, evaluation 2988 "Which films pay homage to Vertigo?": Text2SQL declined twice.
HONEST = "I can’t reliably identify films that pay homage to Vertigo (1958) from the available data."
f = qd.response_fields("requires_complex_resolution", None, HONEST, "en")
check("Text2SQL declined: its own sentence is the answer", (f["error_code"], f["answer"], f["source"]),
      (qd.CODE_UNANSWERABLE, HONEST, "text2sql"))
f = qd.response_fields("requires_complex_resolution", qd.read_decline(ASKED), HONEST, "en")
check("what Text2SQL said wins over the stronger model's question", (f["error_code"], f["source"]),
      (qd.CODE_UNANSWERABLE, "text2sql"))
f = qd.response_fields("requires_complex_resolution", None, "Which people do you mean?", "en")
check("a sentence that asks something back is a clarification", (f["error_code"], f["source"]), (qd.CODE_CLARIFICATION, "text2sql"))
f = qd.response_fields("requires_complex_resolution", None, "Films of {{Person_name1}} with his sons.", "en")
check("a placeholder left in the sentence: fallback", (f["error_code"], f["source"]), (qd.CODE_UNANSWERABLE, "fallback"))
f = qd.response_fields("text2sql_refusal", None, qd.fill_placeholders(SONGS, SONGS_EXTRACTION), "en")
check("Text2SQL refusal, placeholders filled", (f["error_code"], f["source"], "{{" in f["answer"], "Guardians of the Galaxy (2014)" in f["answer"]),
      (qd.CODE_UNANSWERABLE, "text2sql", False, True))
# Campaign 1.1.21 EN, evaluation 2989 "Which films are parodies of other films?": the SQL invented
# TOPIC_NAME='parody', the provenance guard refused it, and the answer still announced rows.
f = qd.response_fields("unbacked_entity_literal", None, "Here are films tagged as parodies that are linked to another film as their source.", "en")
check("refused SQL: its affirmative answer is never kept", (f["error_code"], f["source"], "Here are" in f["answer"]),
      (qd.CODE_UNANSWERABLE, "fallback", False))
f = qd.response_fields("unbacked_entity_literal", {"kind": "authoritative_empty", "clarification": "", "justification": ""},
                       "Voici les films répertoriés comme des parodies et liés à un autre film.", "fr")
check("French fallback of an unanswerable question", (f["source"], f["answer"].startswith("Je n'ai pas trouvé")), ("fallback", True))
for code in (qd.CODE_CLARIFICATION, qd.CODE_UNANSWERABLE):
    check(f"{code}: the error text is one this module recognises", qd.is_decline_error(qd.ERROR_TEXTS[code]), True)
    check(f"{code}: the error text is not the internal sentence", OLD_ERROR in qd.ERROR_TEXTS[code], False)
check("another error is not a decline", qd.is_decline_error("Error code: 429 - rate limit"), False)
check("the internal sentence is not a decline text", qd.is_decline_error(OLD_ERROR), False)
check("timeout answer, English", qd.timeout_answer("en").startswith("This question needs a search too heavy"), True)
check("timeout answer, French", qd.timeout_answer("fr-FR").startswith("Cette question demande"), True)
written = list(qd.ERROR_TEXTS.values()) + [qd.timeout_answer("en"), qd.timeout_answer("fr")]
written += [sentence for by_lang in qd._FALLBACK_ANSWERS.values() for sentence in by_lang.values()]
check("no long dash in any sentence written here", any(LONG_DASH in text for text in written), False)

# --- the classifier: no row is a "No" only when a query answered ---------------------------------
YES_NO = {"task": "verdict", "focus": [], "requested_view": "", "source": "llm"}
answered = rs.classify_result("SELECT ...", [], "person", intent=YES_NO)
check("empty result of a query that ran: verdict No, unchanged",
      (answered["representation"], answered["summary_facts"]["verdict"]), ("verdict", "no"))
unanswered = rs.classify_result("SELECT ...", [], "person", intent=YES_NO, query_answered=False)
check("empty result with an error: no verdict", unanswered["representation"] == "verdict", False)
check("empty result with an error: no verdict among the options", "verdict" in unanswered["representation_options"], False)
check("empty result with an error: no summary", unanswered["summary_facts"], None)
ROWS = [{"index": 0, "data": {"ID_MOVIE": 578, "MOVIE_TITLE": "Jaws"}}]
check("rows keep their verdict whatever the flag",
      rs.classify_result("SELECT ...", ROWS, "movie", intent=YES_NO, query_answered=False)["summary_facts"]["verdict"], "yes")

# --- main.py is wired -----------------------------------------------------------------------------
with open(os.path.join(ROOT, "main.py"), encoding="utf-8") as handle:
    main_src = handle.read()
check("main.py no longer writes the internal sentence into error_text2sql",
      re.search(r'error_text2sql\s*=[^\n]*Complex entity resolution', main_src) is None, True)
check("both silent exits of the stronger-model retry keep what the model said",
      main_src.count("dctcomplexdecline = question_decline.read_decline(retry_payload)"), 2)
check("the response assembly words the declined question",
      "question_decline.is_decline_error(response_error_text)" in main_src, True)
check("the timeout replaces the answer written before the query ran",
      "answer = question_decline.timeout_answer(request.ui_language)" in main_src, True)
check("the classifier is told when no query answered", "query_answered=not response_error_text" in main_src, True)
check("the Text2SQL refusal is read where it is returned",
      "strtext2sqlrefusal = question_decline.model_refusal(json_content)" in main_src, True)
check("the sentence of the pass gets the user's words back before it is judged",
      "question_decline.fill_placeholders(strtext2sqlrefusal or answer, entity_extraction)" in main_src, True)

print("OK" if failures == 0 else f"{failures} FAILURE(S)")
sys.exit(1 if failures else 0)
