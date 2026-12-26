import hashlib
import re
from typing import Any, Optional


# RESULT_ENTITY (the answer entity type the cached SQL projects, e.g. "movie"/"person")
# is stored and returned when the column exists on T_WC_T2S_CACHE. The module degrades
# gracefully when the column is absent (e.g. before the ALTER TABLE migration runs): on the
# first "Unknown column" error this flag flips to False and all subsequent reads/writes use
# the legacy column set, treating result_entity as empty. So a not-yet-migrated DB never
# breaks cache reads/writes: it just doesn't persist result_entity until the column exists.
_RESULT_ENTITY_COLUMN_AVAILABLE = True

# RESULT_INTENT (FASTAPI-TEXT2SQL-353): the question's intent read when the SQL was written,
# compact JSON {task, focus, requested_view, source} (result_intent.dumps_for_cache), so a
# cache hit, which skips the classifier, returns the stored intent rather than the keyword
# rules. Same graceful degradation as RESULT_ENTITY, with its own flag: it is the newer
# column (doc/sql/alter-cache-result-intent.sql), so on an "Unknown column" error it is
# dropped first, and RESULT_ENTITY only if the error persists without it.
_RESULT_INTENT_COLUMN_AVAILABLE = True

# Where the row comes from (FASTAPI-TEXT2SQL-454). The same question gets a different SQL
# from another model, and a row outlives the request by weeks: without these columns nothing in
# the database tells an OpenAI row from a Gemini one (an evaluation campaign writes here too).
# NULL means unknown or not involved, never a guess:
#   TEXT2SQL_MODEL           wrote the SQL; copied from the anonymized row when that row served it
#   ENTITY_EXTRACTION_MODEL  extracted the entities; NULL when the extraction failed or was seeded
#   COMPLEX_MODEL            rewrote the question; only on the row stored under the ORIGINAL
#                            wording after a stronger-model retry, so it also marks those rows
#   PROMPT_FINGERPRINT       git blob ids of the prompts (cache_provenance.py); the text2sql part
#                            follows the SQL's author, like TEXT2SQL_MODEL
#   LLM_COST_USD             cost of the whole request at list prices. The two or three rows of one
#                            request carry the SAME figure: count it once per REQUEST_ID
#   REQUEST_ID               id of the request's JSON journal
#   REQUEST_SOURCE           the client that asked, as it named itself
# They come from one migration (doc/sql/alter-cache-provenance.sql), hence one flag. They are
# the newest columns, so an "Unknown column" error drops them first. The flag is only read again
# at start-up: an instance started before the migration needs a restart to fill them.
_PROVENANCE_COLUMNS = ("TEXT2SQL_MODEL", "ENTITY_EXTRACTION_MODEL", "COMPLEX_MODEL",
                       "PROMPT_FINGERPRINT", "LLM_COST_USD", "REQUEST_ID", "REQUEST_SOURCE")
_PROVENANCE_COLUMNS_AVAILABLE = True


def _optional_columns() -> list[str]:
    """The optional columns the database is believed to have, in INSERT order."""
    columns = []
    if _RESULT_ENTITY_COLUMN_AVAILABLE:
        columns.append("RESULT_ENTITY")
    if _RESULT_INTENT_COLUMN_AVAILABLE:
        columns.append("RESULT_INTENT")
    if _PROVENANCE_COLUMNS_AVAILABLE:
        columns.extend(_PROVENANCE_COLUMNS)
    return columns


def _drop_newest_optional_column() -> bool:
    """Forget the newest optional column (or group) after an "Unknown column" error; False when none is left."""
    global _RESULT_ENTITY_COLUMN_AVAILABLE, _RESULT_INTENT_COLUMN_AVAILABLE, _PROVENANCE_COLUMNS_AVAILABLE
    if _PROVENANCE_COLUMNS_AVAILABLE:
        _PROVENANCE_COLUMNS_AVAILABLE = False
        return True
    if _RESULT_INTENT_COLUMN_AVAILABLE:
        _RESULT_INTENT_COLUMN_AVAILABLE = False
        return True
    if _RESULT_ENTITY_COLUMN_AVAILABLE:
        _RESULT_ENTITY_COLUMN_AVAILABLE = False
        return True
    return False

_SELECT_CACHE_COLUMNS = """QUESTION, SQL_QUERY, SQL_PROCESSED, JUSTIFICATION, ANSWER,
       ENTITY_EXTRACTION_PROCESSING_TIME, TEXT2SQL_PROCESSING_TIME, EMBEDDINGS_TIME, QUERY_TIME,
       TOTAL_PROCESSING_TIME, QUESTION_HASHED, IS_ANONYMIZED"""

SELECT_CACHE_QUERY = """
SELECT {columns}
FROM T_WC_T2S_CACHE
WHERE {where_clause}
AND API_VERSION = %s
AND (DELETED IS NULL OR DELETED = 0)
ORDER BY TIM_UPDATED DESC
LIMIT 1
"""

INSERT_CACHE_QUERY = """
INSERT INTO T_WC_T2S_CACHE
(QUESTION, QUESTION_HASHED, SQL_QUERY, SQL_PROCESSED, JUSTIFICATION, ANSWER, API_VERSION,
ENTITY_EXTRACTION_PROCESSING_TIME, TEXT2SQL_PROCESSING_TIME, EMBEDDINGS_TIME, QUERY_TIME, TOTAL_PROCESSING_TIME,
DELETED, DAT_CREAT, TIM_UPDATED, IS_ANONYMIZED, UI_LANGUAGE{optional_cols})
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURDATE(), NOW(), %s, %s{optional_vals})
"""


def _is_unknown_column_error(exc: Exception) -> bool:
    """Detect a MariaDB/MySQL "Unknown column" (error 1054) failure."""
    msg = str(exc).lower()
    return "1054" in msg or "unknown column" in msg


def question_hash(question: str) -> str:
    """The cache key of a question: SHA-256 of its UTF-8 text, as hex."""
    return hashlib.sha256(question.encode("utf-8")).hexdigest()


def normalize_question(question: str) -> str:
    """The question as /search/text2sql reads it, hence the text its cache rows are keyed on.

    One function for the search and for cached_questions(): a copy that drifted would announce as
    cached a question the search then looks up under another text.
    """
    return (question.strip().replace('  ', ' ')
            .replace('&#039;', "'").replace('\u2019', "'"))


# FASTAPI-TEXT2SQL-429. `question_hashed` comes from the client (the fronts relay it from the
# browser), so it is a claim, never a key the server may write under or serve from on its own.
# Before this check, question Y sent with the hash of question X stored Y's SQL under X's hash,
# and every later request for X that carried its hash was served Y's rows, for every visitor,
# by one ordinary request. Two rules close it: a hash that disagrees with the question it
# travels with is dropped (the request goes on by its text), and a row found by hash is used
# only if its stored question is the request's question. A hash sent alone (pagination) is
# still honoured: it can only read, and every row written since this check sits under the hash
# of its own question.
def trusted_question_hash(question: Optional[str], question_hashed: Optional[str]) -> tuple[Optional[str], bool]:
    """Return (the hash this request may use, whether the client's hash was dropped).

    With a question, the hash is always the server's own; the client's value is kept only
    when there is no question to check it against.
    """
    strhashed = (question_hashed or "").strip().lower() or None
    if not question:
        return strhashed, False
    strown = question_hash(question)
    return strown, bool(strhashed) and strhashed != strown


def cache_row_matches_question(cache_entry: dict[str, Any], question: Optional[str]) -> bool:
    """True when a row found by hash may serve this request (always, for a hash sent alone)."""
    if not question:
        return True
    return (cache_entry.get("question") or "") == question


def _normalize_cache_row(row: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Normalize a raw SQL cache row into the API-facing cache payload shape."""
    if not row:
        return {
            "found": False,
            "question": None,
            "question_hashed": None,
            "sql_query": "",
            "sql_query_raw": "",
            "sql_query_processed": "",
            "justification": "",
            "answer": "",
            "entity_extraction_processing_time": 0.0,
            "text2sql_processing_time": 0.0,
            "embeddings_time": 0.0,
            "query_time": 0.0,
            "total_processing_time": 0.0,
            "is_anonymized": False,
            "result_entity": "",
            "result_intent": "",
            "text2sql_model": "",
            "prompt_fingerprint": "",
            "used_raw_query_to_preserve_limit": False,
            "row": None,
        }

    sql_query_raw = row.get("SQL_QUERY") or ""
    sql_query_processed = row.get("SQL_PROCESSED") or ""
    sql_query = sql_query_processed or sql_query_raw
    used_raw_query_to_preserve_limit = False

    if sql_query_processed and sql_query_raw and "{{" not in sql_query_raw:
        match_raw_limit = re.search(r"\blimit\b\s+(\d+)", sql_query_raw, re.IGNORECASE)
        match_processed_limit = re.search(r"\blimit\b\s+(\d+)", sql_query_processed, re.IGNORECASE)
        if match_raw_limit and match_processed_limit:
            raw_limit = int(match_raw_limit.group(1))
            processed_limit = int(match_processed_limit.group(1))
            if raw_limit < processed_limit:
                sql_query = sql_query_raw
                used_raw_query_to_preserve_limit = True

    return {
        "found": True,
        "question": row.get("QUESTION"),
        "question_hashed": row.get("QUESTION_HASHED"),
        "sql_query": sql_query,
        "sql_query_raw": sql_query_raw,
        "sql_query_processed": sql_query_processed,
        "justification": row.get("JUSTIFICATION") or "",
        "answer": row.get("ANSWER") or "",
        "entity_extraction_processing_time": row.get("ENTITY_EXTRACTION_PROCESSING_TIME") or 0.0,
        "text2sql_processing_time": row.get("TEXT2SQL_PROCESSING_TIME") or 0.0,
        "embeddings_time": row.get("EMBEDDINGS_TIME") or 0.0,
        "query_time": row.get("QUERY_TIME") or 0.0,
        "total_processing_time": row.get("TOTAL_PROCESSING_TIME") or 0.0,
        "is_anonymized": bool(row.get("IS_ANONYMIZED") or 0),
        "result_entity": row.get("RESULT_ENTITY") or "",
        "result_intent": row.get("RESULT_INTENT") or "",
        "text2sql_model": row.get("TEXT2SQL_MODEL") or "",
        "prompt_fingerprint": row.get("PROMPT_FINGERPRINT") or "",
        "used_raw_query_to_preserve_limit": used_raw_query_to_preserve_limit,
        "row": row,
    }


def _fetch_latest_cache_entry(connection, *, where_clause: str, where_params: tuple[Any, ...], api_version: str) -> dict[str, Any]:
    """Fetch the most recent non-deleted cache entry matching the supplied condition.

    Includes RESULT_ENTITY, RESULT_INTENT and the provenance columns when the columns are available, falling back
    transparently to the legacy column set when they are not (see ``_optional_columns``).
    """
    params = (*where_params, api_version)
    while True:
        optional = _optional_columns()
        columns = _SELECT_CACHE_COLUMNS + "".join(f", {c}" for c in optional)
        query = SELECT_CACHE_QUERY.format(columns=columns, where_clause=where_clause)
        try:
            with connection.cursor() as cursor:
                cursor.execute(query, params)
                row = cursor.fetchone()
            return _normalize_cache_row(row)
        except Exception as exc:
            # A column not migrated yet: forget it once and retry without it.
            if not optional or not _is_unknown_column_error(exc) or not _drop_newest_optional_column():
                raise


# A lookup must target one side of the cache and only that side. Without this clause, a raw
# question and its anonymized form that happen to be the SAME string (entity extraction
# extracted nothing, so `input_text_anonymized == question`) produce two rows sharing QUESTION
# and QUESTION_HASHED, and `ORDER BY TIM_UPDATED DESC LIMIT 1` cannot separate them: both are
# written in the same request and TIM_UPDATED is a second-granularity datetime, so the row
# served depends on the execution plan. Harmless while the twins are byte-identical, a coin
# toss the day anything makes the two payloads diverge before the write.
#
# NULL is treated as non-anonymized: the writer has always passed 0 or 1 explicitly, so a NULL
# can only be a legacy row predating the column, and those are raw questions. Tighten to a bare
# `IS_ANONYMIZED = 0` once a count confirms no NULL remains (same method as -163 for UI_LANGUAGE).
_ANONYMIZED_CLAUSE = {
    False: "(IS_ANONYMIZED = 0 OR IS_ANONYMIZED IS NULL)",
    True: "IS_ANONYMIZED = 1",
}


def search_sql_cache_by_question_hash(connection, question_hash: str, api_version: str, ui_language: str = "en", is_anonymized: bool = False) -> dict[str, Any]:
    """Look up the latest cache entry by hashed original question text.

    ``is_anonymized`` selects which side of the cache to read: the raw questions (default)
    or the anonymized ones. See ``_ANONYMIZED_CLAUSE`` for why the two must never mix.
    """
    return _fetch_latest_cache_entry(
        connection,
        # FASTAPI-TEXT2SQL-163: a cache hit is served only for the SAME ui_language. The old
        # `OR UI_LANGUAGE IS NULL` let a language-less legacy row match any language (a
        # cross-language leak); verified in DB that 0 rows have UI_LANGUAGE IS NULL, so the
        # clause was dead and is removed before multilingual serving makes the leak real.
        where_clause=f"QUESTION_HASHED = %s AND UI_LANGUAGE = %s AND {_ANONYMIZED_CLAUSE[bool(is_anonymized)]}",
        where_params=(question_hash, ui_language),
        api_version=api_version,
    )


def search_sql_cache_by_question_text(connection, question_text: str, api_version: str, ui_language: str = "en", is_anonymized: bool = False) -> dict[str, Any]:
    """Look up the latest cache entry by exact stored question text.

    ``is_anonymized`` selects which side of the cache to read: the raw questions (default)
    or the anonymized ones. See ``_ANONYMIZED_CLAUSE`` for why the two must never mix.
    """
    return _fetch_latest_cache_entry(
        connection,
        # FASTAPI-TEXT2SQL-163: same-ui_language-only (see the hash lookup above).
        where_clause=f"QUESTION = %s AND UI_LANGUAGE = %s AND {_ANONYMIZED_CLAUSE[bool(is_anonymized)]}",
        where_params=(question_text, ui_language),
        api_version=api_version,
    )


def cached_questions(connection, questions, api_version: str, ui_language: str = "en") -> set:
    """Among these questions, those an exact cache row answers, so without any model call.

    Same conditions as the exact lookup by hash (version, language, raw side of the cache, not
    deleted, and the row must hold this very question), in one query per 500 questions. The
    lookup by text that the search tries next also matches under the table's collation (case,
    accents): a question only it would find is left out here, which hides a sample, never
    announces one that would then ask for a key.
    """
    by_hash = {}
    for question in questions:
        text = normalize_question(question or "")
        if text:
            by_hash.setdefault(question_hash(text), (text, []))[1].append(question)
    hashes, found = list(by_hash), set()
    for start in range(0, len(hashes), 500):
        chunk = hashes[start:start + 500]
        with connection.cursor() as cursor:
            cursor.execute(
                f"""SELECT QUESTION_HASHED, QUESTION FROM T_WC_T2S_CACHE
                    WHERE QUESTION_HASHED IN ({", ".join(["%s"] * len(chunk))})
                    AND UI_LANGUAGE = %s AND {_ANONYMIZED_CLAUSE[False]} AND API_VERSION = %s
                    AND (DELETED IS NULL OR DELETED = 0)""",
                (*chunk, ui_language, api_version),
            )
            for row in cursor.fetchall():
                text, originals = by_hash.get(row["QUESTION_HASHED"], (None, []))
                if text is not None and row["QUESTION"] == text:
                    found.update(originals)
    return found


_YEAR = re.compile(r"\b(?:1[89]\d{2}|20\d{2})\b")
# The two ways the stronger model dates the work or person it names: "Movie Big (1988)",
# "Person Lee Majors born in 1939".
_IDENTITY_YEAR = re.compile(r"\((1[89]\d{2}|20\d{2})\)|\bborn in (1[89]\d{2}|20\d{2})\b", re.IGNORECASE)


def rewrite_added_constraint(original: str, rewritten: str, inner_extraction: Any = None,
                             *, is_description: bool = False) -> str:
    """The year a stronger-model rewrite added to the question, "" when the row may be cached.

    A bare title rewritten with a year ("Pour le plaisir" -> "Movie Pour le plaisir (2004)") is
    narrower than what was asked: cached under the original wording, it hid the 2026 film from
    everyone (2026-09-08). Two belts: the years written in the rewrite, and the year placeholders
    the second extraction produced.

    ``is_description``: the first pass read the question as the description of a work or person
    ("In which film is Tom Hanks stranded on a desert island?" -> "Movie Cast Away (2000)"). The
    year then dates the answer and narrows nothing, so it is accepted, but only where it dates a
    named work or person: "Movies released in 2004" is still a filter the user did not state.
    """
    original_years = set(_YEAR.findall(original or ""))
    added = set(_YEAR.findall(rewritten or "")) - original_years
    if added and is_description:
        added -= set(_YEAR.findall(rewritten or "")) - set(_YEAR.findall(_IDENTITY_YEAR.sub(" ", rewritten or "")))
        if not added:
            return ""
    if added:
        return "year " + ", ".join(sorted(added))
    if isinstance(inner_extraction, dict) and not original_years:
        keys = sorted(str(k) for k in inner_extraction
                      if re.match(r"(?:Release|First_air|Birth|Death)_year", str(k)))
        if keys:
            return "year placeholder " + ", ".join(keys)
    return ""


def write_sql_cache_entry(
    connection,
    *,
    question: str,
    question_hashed: str,
    sql_query: str,
    sql_processed: str,
    justification: str,
    answer: str = "",
    api_version: str,
    entity_extraction_processing_time: float,
    text2sql_processing_time: float,
    embeddings_time: float,
    query_time: float,
    total_processing_time: float,
    is_anonymized: bool,
    deleted: int = 0,
    ui_language: str = "en",
    result_entity: str = "",
    result_intent_json: str = "",
    text2sql_model: str = "",
    entity_extraction_model: str = "",
    complex_model: str = "",
    prompt_fingerprint: str = "",
    llm_cost_usd: Optional[float] = None,
    request_id: str = "",
    request_source: str = "",
) -> dict[str, Any]:
    """Insert a cache entry into ``T_WC_T2S_CACHE`` and return a summary payload.

    Persists RESULT_ENTITY, RESULT_INTENT and the provenance columns when they are available, falling
    back transparently to the legacy column set when they are not (see ``_optional_columns``).
    An empty provenance value is stored as NULL: unknown, or not involved. A cost of 0 is kept.
    """
    base_values = (
        question,
        question_hashed,
        sql_query,
        sql_processed,
        justification,
        answer,
        api_version,
        entity_extraction_processing_time,
        text2sql_processing_time,
        embeddings_time,
        query_time,
        total_processing_time,
        deleted,
        1 if is_anonymized else 0,
        ui_language,
    )

    optional_values = {"RESULT_ENTITY": result_entity or "", "RESULT_INTENT": result_intent_json or None,
                       "TEXT2SQL_MODEL": text2sql_model or None,
                       "ENTITY_EXTRACTION_MODEL": entity_extraction_model or None,
                       "COMPLEX_MODEL": complex_model or None,
                       "PROMPT_FINGERPRINT": prompt_fingerprint or None,
                       "LLM_COST_USD": llm_cost_usd,
                       "REQUEST_ID": request_id or None,
                       "REQUEST_SOURCE": request_source or None}
    while True:
        optional = _optional_columns()
        query = INSERT_CACHE_QUERY.format(
            optional_cols="".join(f", {c}" for c in optional),
            optional_vals=", %s" * len(optional),
        )
        try:
            with connection.cursor() as cursor:
                cursor.execute(query, (*base_values, *(optional_values[c] for c in optional)))
            connection.commit()
            return _write_summary(question, question_hashed, is_anonymized, sql_query, sql_processed, justification, answer, result_entity)
        except Exception as exc:
            if not optional or not _is_unknown_column_error(exc) or not _drop_newest_optional_column():
                raise
            try:
                connection.rollback()
            except Exception:
                pass


def _write_summary(question, question_hashed, is_anonymized, sql_query, sql_processed, justification, answer, result_entity):
    """Build the summary payload returned by ``write_sql_cache_entry``."""
    return {
        "written": True,
        "question": question,
        "question_hashed": question_hashed,
        "is_anonymized": bool(is_anonymized),
        "sql_query": sql_query,
        "sql_processed": sql_processed,
        "justification": justification,
        "answer": answer,
        "result_entity": result_entity or "",
    }
