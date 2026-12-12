"""What the API answers when it declines a question (FASTAPI-TEXT2SQL-295).

A question can end with no SQL to run: the stronger model could not tell which work or person
is meant, Text2SQL found nothing in the schema that answers it, or the provenance guard refused
a value the SQL invented. Until 2026-12-09 every one of these returned the same internal
sentence in `error`, "Complex entity resolution is required before SQL generation", with no
`error_code`, and the web front printed it to the visitors of the public demo (3 of 100
questions on 2026-12-07; 4 of 2,572 executions in the two 1.1.21 campaigns). The sentence the
stronger model had written FOR the user ("Do you remember what happens in the scene with the
bird or the snail?") was thrown away, and when the declined pass had written SQL, the
affirmative `answer` of that SQL ("Here are films tagged as parodies...") stayed above the
error with no row under it. A third shape, 3 executions in the same campaigns: Text2SQL wrote
its refusal in its own `error` field, and it left as it was, placeholders of the anonymized
question included ("I can look up {{Movie_title1}} ({{Release_year1}}), but this database
does not contain songs used in movies."), again with no code.

main.py decides WHEN a question is declined. This module decides WHAT the client receives:
a stable `error_code`, an `error` text an older client can still print as it is, and an
`answer` written for the person who asked. It is pure (no database, no model call), so
`checks/verif-295.py` runs it offline.
"""

import re

# The two stable codes. A client words them itself or shows `answer`; it never has to parse
# `error`. Both are final for the question as asked: `is_retryable` stays false.
CODE_CLARIFICATION = "clarification_needed"    # the question does not say which work or person
CODE_UNANSWERABLE = "unanswerable_question"    # understood, but the database cannot answer it

# `error` stays non-empty on a declined question: the pipeline, the logs and every client
# already read a non-empty `error` as "no result to show". These texts are plain English on
# purpose, because a client that predates the codes prints `error` verbatim.
ERROR_TEXTS = {
    CODE_CLARIFICATION: (
        "Clarification needed: the question does not identify precisely enough the film, "
        "the series or the person it is about."
    ),
    CODE_UNANSWERABLE: (
        "No reliable answer: the database holds nothing that answers this question as it "
        "is asked."
    ),
}

_FALLBACK_ANSWERS = {
    CODE_CLARIFICATION: {
        "en": (
            "I could not tell which film, series or person this question is about. Could "
            "you add a detail, such as a title, a name or a year?"
        ),
        "fr": (
            "Je n'ai pas réussi à déterminer de quel film, de quelle série ou de quelle "
            "personne parle cette question. Pouvez-vous ajouter un détail, par exemple un "
            "titre, un nom ou une année ?"
        ),
    },
    CODE_UNANSWERABLE: {
        "en": (
            "I could not find a reliable way to answer this question from the database. Try "
            "asking it differently, or name a film, a series or a person."
        ),
        "fr": (
            "Je n'ai pas trouvé de moyen fiable de répondre à cette question à partir de la "
            "base. Essayez de la formuler autrement, ou nommez un film, une série ou une "
            "personne."
        ),
    },
}

# A query killed at the statement time cap already had its own `error_code` (`sql_timeout`)
# and a readable `error`. What it lacked was an honest `answer`: the model writes `answer`
# before the query runs, so "Here are the pairs who worked together the most" stayed above
# the error (two questions of the 2026-12-07 demo campaign).
_TIMEOUT_ANSWERS = {
    "en": (
        "This question needs a search too heavy for the database to finish in time. Try a "
        "narrower question."
    ),
    "fr": (
        "Cette question demande une recherche trop lourde pour que la base réponde à "
        "temps. Essayez une question plus précise."
    ),
}

# Longer than this, a model text is an explanation, not a sentence to show under a search box.
MAX_SENTENCE_CHARS = 400

# What text2sql.py puts in `error` when the Text2SQL call or its JSON failed. Such a text is a
# provider or parser message: it keeps its own path (retry metadata, the 429 handling) and is
# never taken for a refusal the model wrote for the user.
_TECHNICAL_ERROR_PREFIXES = (
    "error:", "incomplete json", "json parsing failed", "json guardrail",
    "llm api call failed", "prompt formatting failed", "text2sql failed",
)

# The keys of the complex_question prompt contract. A dict that carries none of them was not
# written by the model: it is the `{"error": "LLM API call failed: ..."}` of a failed call.
_MODEL_CONTRACT_KEYS = ("question", "items", "justification", "authoritative_empty")


def _lang(ui_language) -> str:
    return "fr" if str(ui_language or "").strip().lower().startswith("fr") else "en"


def usable_sentence(text) -> str:
    """Return a model-written sentence cleaned for a visitor, or "" when it must not be shown.

    Refused: an empty text, one that still carries a `{{placeholder}}` of the anonymized
    question, and one longer than MAX_SENTENCE_CHARS.
    """
    sentence = re.sub(r"\s+", " ", str(text or "")).strip()
    if not sentence or "{{" in sentence or "}}" in sentence:
        return ""
    if len(sentence) > MAX_SENTENCE_CHARS:
        return ""
    return sentence


def model_refusal(text2sql_json) -> str:
    """Return the refusal Text2SQL wrote in its `error` field, or "" when there is none.

    Args:
        text2sql_json: The parsed answer of the Text2SQL call that returned no `sql_query`.

    Returns:
        The sentence as the model wrote it, placeholders of the anonymized question included
        (fill_placeholders() puts the user's words back). "" for a failed call or a failed
        parse: those carry `raw_content` or one of the prefixes text2sql.py writes.
    """
    if not isinstance(text2sql_json, dict) or "raw_content" in text2sql_json:
        return ""
    sentence = re.sub(r"\s+", " ", str(text2sql_json.get("error") or "")).strip()
    if not sentence or sentence.lower().startswith(_TECHNICAL_ERROR_PREFIXES):
        return ""
    return sentence


def fill_placeholders(text, entity_extraction) -> str:
    """Put the user's own words back in place of the `{{Placeholder}}` of an anonymized text.

    The values are the ones entity extraction read in the question, so nothing is resolved or
    guessed here. A placeholder with no extracted value is left as it is, and usable_sentence()
    then refuses the text.
    """
    sentence = str(text or "")
    if not isinstance(entity_extraction, dict):
        return sentence

    def _value(match):
        value = entity_extraction.get(match.group(1))
        return str(value) if isinstance(value, (str, int, float)) and str(value).strip() else match.group(0)

    return re.sub(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}", _value, sentence)


def read_decline(retry_payload) -> dict:
    """Read what the stronger model said when it gave no question to retry.

    Args:
        retry_payload: The dict of text2sql.f_resolve_complex_question_retry_payload.

    Returns:
        {"kind", "clarification", "justification"}. `kind` is `clarification` (the model asked
        the user something in its `error` field, kept in `clarification`), `authoritative_empty`,
        `no_question` (a well-formed answer with nothing to retry), or `call_failed` (the call or
        its JSON failed: the text is a provider or parser message, never shown to a visitor).
    """
    resolved = retry_payload.get("resolved") if isinstance(retry_payload, dict) else None
    if (
        not isinstance(resolved, dict)
        or "raw_content" in resolved
        or not any(key in resolved for key in _MODEL_CONTRACT_KEYS)
    ):
        return {"kind": "call_failed", "clarification": "", "justification": ""}
    justification = re.sub(r"\s+", " ", str(resolved.get("justification") or "")).strip()
    if resolved.get("authoritative_empty"):
        return {"kind": "authoritative_empty", "clarification": "", "justification": justification}
    clarification = usable_sentence(resolved.get("error"))
    if clarification:
        return {"kind": "clarification", "clarification": clarification, "justification": justification}
    return {"kind": "no_question", "clarification": "", "justification": justification}


# A sentence that announces rows. The model writes `answer` before anything runs, so a pass
# that ends with nothing to run can still hold "Here are the Parisian locations associated with
# Amélie." Measured on 2026-12-09 over the 30,112 local API logs: of the 427 responses that
# ended on the internal sentence, 368 had no `answer`, 21 announced rows and every one of those
# began with one of these words, and the 38 others were fit to show as they were (a refusal that
# names what is missing, or a question back).
_ANNOUNCES_ROWS_RE = re.compile(r"^\s*(here\s+(is|are)|voici|voil[aà])\b", re.IGNORECASE)


def announces_rows(sentence) -> bool:
    """True when a sentence presents a result ("Here are...", "Voici...")."""
    return bool(_ANNOUNCES_ROWS_RE.search(str(sentence or "")))


def response_fields(routing_code, decline, pass_sentence, ui_language) -> dict:
    """Build `error_code`, `error` and `answer` for a declined question.

    Args:
        routing_code: Why the pass ended with nothing to run: `descriptive_identification`
            (extraction saw a description of an unnamed work or person),
            `requires_complex_resolution` (Text2SQL declared itself unable),
            `text2sql_refusal` (Text2SQL returned no SQL and a refusal in its `error` field) or
            `unbacked_entity_literal` (the provenance guard refused a value in the SQL).
        decline: read_decline() of the last stronger-model call of this request, or None when
            that model was not asked (the pass that follows its rewrite, or entity identification off).
        pass_sentence: What Text2SQL wrote for the user on this pass, de-anonymized: its
            refusal on `text2sql_refusal`, its `answer` otherwise. "" when it wrote nothing.
        ui_language: The request's `ui_language`.

    Returns:
        {"error_code", "error", "answer", "source"}; `source` names where `answer` comes from
        (`text2sql`, `complex_model`, `fallback`), for the trace.
    """
    lang = _lang(ui_language)
    clarification = (decline or {}).get("clarification") or ""
    own_words = usable_sentence(pass_sentence)
    if announces_rows(own_words):
        own_words = ""
    if own_words:
        # What Text2SQL said wins over a question the stronger model asks back: it names what
        # is missing ("this database does not contain songs used in movies"). A sentence that
        # ends on a question mark asks the user something, which is what the first code means.
        code = CODE_CLARIFICATION if own_words.endswith("?") else CODE_UNANSWERABLE
        answer, source = own_words, "text2sql"
    elif clarification:
        # The stronger model asked the user something: that question is the answer.
        code, answer, source = CODE_CLARIFICATION, clarification, "complex_model"
    elif routing_code == "descriptive_identification":
        code, answer, source = CODE_CLARIFICATION, _FALLBACK_ANSWERS[CODE_CLARIFICATION][lang], "fallback"
    else:
        code, answer, source = CODE_UNANSWERABLE, _FALLBACK_ANSWERS[CODE_UNANSWERABLE][lang], "fallback"
    return {"error_code": code, "error": ERROR_TEXTS[code], "answer": answer, "source": source}


def is_decline_error(error_text) -> bool:
    """True when `error_text` is one of the two decline texts this module writes."""
    return str(error_text or "") in ERROR_TEXTS.values()


def timeout_answer(ui_language) -> str:
    """The `answer` of a query interrupted at the statement time cap (`sql_timeout`)."""
    return _TIMEOUT_ANSWERS[_lang(ui_language)]
