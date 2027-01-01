import json
import os
import re
import time
import threading
import unicodedata
from typing import Any

from language_family import guess_language_family
from rapidfuzz import fuzz
import rapidfuzz_query
import title_lexicon
import text2sql as t2s
import gemini_embeddings
import data_watcher
import json_guardrails
import closed_vocab
import logs


# Which sibling year placeholder dates which title placeholder: a movie by its release
# year, a series by its first-air year. A series title must never borrow a movie's year
# (or the reverse) when a question names both.
_YEAR_PREFIX_BY_TITLE_PREFIX = {
    "Movie_title": "Release_year",
    "Serie_title": "First_air_year",
}


def _embedding_min_fuzz_ratio(search_cfg: dict):
    """Confidence gate of an embeddings strategy, for the model that searched this request.

    `min_fuzz_ratio` scores the label of the returned neighbour, not a vector distance, so the
    score itself is model-free; but the neighbour is not. On the same 3,550 cases (bench of
    2026-12-15), gemini-embedding-2 returns short generic labels for topics ("trio" for "Alex
    trilogy", "film" for "IMDb Top 250") and wants 80 to 85.7 there, where text-embedding-3-large
    wants 72.7 to 75; for locations the two move in opposite directions (62.5 to 66.7 against
    73.7 to 80). `min_fuzz_ratio_by_embedding` maps a model name to its own threshold; a model
    it does not name keeps `min_fuzz_ratio`. The request's model is the one that answered: since
    2026-12-15 a failed search is never retried with the other model.
    """
    by_model = search_cfg.get("min_fuzz_ratio_by_embedding") or {}
    if by_model:
        strmodel = gemini_embeddings.MODEL_BY_PROVIDER.get(gemini_embeddings.request_provider())
        if strmodel in by_model:
            return by_model[strmodel]
    return search_cfg.get("min_fuzz_ratio")


def _extract_year_context(entity_extraction, placeholder=None):
    """Return a plausible year (int) from the sibling year placeholder that dates
    ``placeholder`` (``Release_year*`` for a movie title, ``First_air_year*`` for a
    series title), or None. Used to tighten the embeddings shortlist via a
    ChromaDB ``where={"year": {...}}`` filter when disambiguating same-title
    works (voie B / hybrid). Without a placeholder, falls back to ``Release_year``."""
    if not isinstance(entity_extraction, dict):
        return None
    strkey = str(placeholder or "").strip("{}")
    stryearprefix = "Release_year"
    for strtitleprefix, strcandidate in _YEAR_PREFIX_BY_TITLE_PREFIX.items():
        if strkey.startswith(strtitleprefix):
            stryearprefix = strcandidate
            break
    # FASTAPI-TEXT2SQL-360: the year that dates THIS title (title_lexicon.year_for_title). Taking
    # the first year key gave every title of a list the year of the first one: in "La La Land
    # (2016), Pulp Fiction (1994), ... Casablanca (1942)" all were filtered on 2015-2017, and
    # ChromaDB answered 'Andalusian Dance' for Casablanca (evaluations 2135, 2137).
    return title_lexicon.year_for_title(entity_extraction, strkey, stryearprefix)


# Descriptor words that can trail a resolved franchise/collection name and get
# duplicated by the answer template (see _collapse_repeated_descriptor).
_DESCRIPTOR_BASE = {
    "collection": "collection", "collections": "collection",
    "saga": "saga", "sagas": "saga",
    "universe": "universe", "universes": "universe",
    "franchise": "franchise", "franchises": "franchise",
    "trilogy": "trilogy", "trilogies": "trilogy",
}
_REPEATED_DESCRIPTOR_RE = re.compile(
    r"\b(" + "|".join(_DESCRIPTOR_BASE) + r")\s+(" + "|".join(_DESCRIPTOR_BASE) + r")\b",
    re.IGNORECASE,
)


def _collapse_repeated_descriptor(text: str) -> str:
    """Collapse a franchise/collection descriptor word repeated back-to-back
    (e.g. "Star Wars Collection collection" -> "Star Wars Collection"), keeping the
    first copy. Only the SAME descriptor is collapsed (singular/plural tolerant);
    mixed wording such as "Dollars Trilogy collection" is left untouched."""
    if not text:
        return text

    def _keep_first(m):
        if _DESCRIPTOR_BASE.get(m.group(1).lower()) == _DESCRIPTOR_BASE.get(m.group(2).lower()):
            return m.group(1)
        return m.group(0)

    return _REPEATED_DESCRIPTOR_RE.sub(_keep_first, text)


strentityextractionprompttemplate = "entity_extraction.md"
strentityresolutionconfigfile = "entity_resolution.json"
# LLM-TASKS-010 (2026-10-03, Philippe's decision): gpt-6-sol, switched without a Sol bench of
# this task (GPT-6-004 measured Luna only, a HOLD). gpt-4o stays selectable per request.
strentityextractionmodeldefault = "gpt-6-sol"

# Populated synchronously by data_watcher.register() below and refreshed
# automatically whenever the underlying files change on disk.
entity_extraction_prompt_template: str = ""
ENTITY_RESOLUTION_CONFIG: list[dict] = []
ENTITY_EXTRACTION_METADATA_KEYS = frozenset({"question", "query_mode", "error", "raw_content"})
QUERY_MODES = frozenset({
    "named_entity_query", "descriptive_identification", "ordinary_filter_query",
})

BKTREE_ENABLED = os.getenv("BKTREE_ENABLED", "1").strip().lower() in {"1", "true", "yes", "on"}
_BKTREE_CACHE: dict[tuple[str, str, str], rapidfuzz_query.BKTreeIndex] = {}

# Concurrency for BK-tree construction (FASTAPI-TEXT2SQL-145): the background warm-up
# thread and the lazy build path in resolve_entities() may both need the same tree.
# Per-key locks ensure each tree is built exactly once while different keys still build
# in parallel. BKTREES_READY flips True when the eager warm-up finishes (readiness probe).
_BKTREE_LOCKS_META = threading.Lock()
_BKTREE_LOCKS: dict[tuple[str, str, str], threading.Lock] = {}
BKTREES_READY = False


def _bktree_lock_for(cache_key: tuple[str, str, str]) -> threading.Lock:
    with _BKTREE_LOCKS_META:
        lock = _BKTREE_LOCKS.get(cache_key)
        if lock is None:
            lock = threading.Lock()
            _BKTREE_LOCKS[cache_key] = lock
        return lock


def get_or_build_bktree(cache_key, build_fn):
    """Return the cached BK-tree for ``cache_key``, building it once if absent.

    Thread-safe: concurrent callers for the SAME key serialize on a per-key lock so the
    (potentially multi-minute) build runs once; callers for DIFFERENT keys proceed in
    parallel. ``build_fn`` is a no-arg callable returning a BKTreeIndex. Used by both the
    background warm-up (prebuild_bktrees) and the on-demand lazy path in resolve_entities.
    """
    idx = _BKTREE_CACHE.get(cache_key)
    if idx is not None:
        return idx
    with _bktree_lock_for(cache_key):
        idx = _BKTREE_CACHE.get(cache_key)
        if idx is None:
            idx = build_fn()
            _BKTREE_CACHE[cache_key] = idx
            _BKTREE_BUILT_AT[cache_key] = time.time()
        return idx


# When each cached BK-tree was built, and the trees being rebuilt right now.
_BKTREE_BUILT_AT: dict[tuple[str, str, str], float] = {}
_BKTREE_REFRESHING: set = set()
# An empty tree is rebuilt sooner: it was built before the table was first filled.
_BKTREE_EMPTY_RETRY_SECONDS = 600


def refresh_bktree_in_background(cache_key, max_age_seconds: float):
    """Rebuild a cached BK-tree in a thread once it is older than `max_age_seconds`.

    A tree is otherwise built once and kept for the life of the process, which suits a table
    that only grows (the persons). The character alias table is rewritten whole by a nightly
    job: a tree built at startup would miss every name added since, and a tree built while
    the table was still empty would stay empty until the next restart. A strategy that
    declares `bktree_refresh_hours` gets its tree rebuilt here. The request that notices the
    age keeps the tree it has; the new one replaces it when ready. The rebuild opens its own
    connection (LEXICON_CONNECTION_FACTORY, set by main.py); without one, nothing is done.

    Returns the thread started, or None.
    """
    built_at = _BKTREE_BUILT_AT.get(cache_key)
    current = _BKTREE_CACHE.get(cache_key)
    if built_at is None or current is None or LEXICON_CONNECTION_FACTORY is None:
        return None
    if current.size == 0:
        max_age_seconds = min(max_age_seconds, _BKTREE_EMPTY_RETRY_SECONDS)
    if time.time() - built_at < max_age_seconds:
        return None
    with _BKTREE_LOCKS_META:
        if cache_key in _BKTREE_REFRESHING:
            return None
        _BKTREE_REFRESHING.add(cache_key)

    def _rebuild():
        strtablename, strtableid, strcolumndescnorm = cache_key
        try:
            connection = LEXICON_CONNECTION_FACTORY()
            try:
                cursor = connection.cursor()
                try:
                    idx = rapidfuzz_query.build_bktree_for_config(
                        cursor, {"table": strtablename, "id": strtableid, "norm": strcolumndescnorm})
                finally:
                    cursor.close()
            finally:
                connection.close()
            _BKTREE_CACHE[cache_key] = idx
            print(f"[entity] BK-tree rebuilt for {strtablename}.{strcolumndescnorm}: {idx.size} entries")
        except Exception as exc:
            print(f"[entity] BK-tree rebuild failed for {strtablename}.{strcolumndescnorm}: {exc}; the previous tree stays")
        finally:
            # Stamped on failure too, so a table that cannot be read is not retried on every request.
            _BKTREE_BUILT_AT[cache_key] = time.time()
            with _BKTREE_LOCKS_META:
                _BKTREE_REFRESHING.discard(cache_key)

    thread = threading.Thread(target=_rebuild, name=f"bktree-refresh-{cache_key[0]}", daemon=True)
    thread.start()
    return thread


def _estimate_table_rows(cursor, strtablename: str) -> int:
    """Approximate row count for ``strtablename`` from ``information_schema``.

    Used only to order the BK-tree warm-up (shortest tables first); the optimizer
    estimate is more than precise enough for ordering by magnitude and costs no
    table scan. Returns a large sentinel when the count is unavailable so unknown
    tables build last rather than delaying the confirmed-short ones.
    """
    try:
        cursor.execute(
            "SELECT TABLE_ROWS FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
            (strtablename,),
        )
        row = cursor.fetchone()
    except Exception:
        return 1 << 62
    if not row:
        return 1 << 62
    value = row.get("TABLE_ROWS") if isinstance(row, dict) else row[0]
    try:
        return int(value)
    except (TypeError, ValueError):
        return 1 << 62


# FASTAPI-TEXT2SQL-360: how a lexicon (re)build gets its own DB connection. Set by main.py at
# startup; while None (offline checks), a lexicon strategy only uses a lexicon already built.
LEXICON_CONNECTION_FACTORY = None

# FASTAPI-TEXT2SQL-360 step 3, trial before deletion (2026-11-10). After a lexicon miss on a movie
# or series title, the ChromaDB fallback found no right title the lexicon had missed in the
# replay of 2026-11-10 and accepted a wrong one ("The Visitors" for "The Visitors 2"). It is
# OFF by default: the title falls to the raw words, 0 rows, and the stronger model retries.
# TITLE_EMBEDDINGS_FALLBACK=on in the colour's .env brings it back without a code change.
# The collections stay in ChromaDB, and embedding-update keeps them fresh, until the decision.
TITLE_EMBEDDINGS_FALLBACK = os.getenv("TITLE_EMBEDDINGS_FALLBACK", "off").strip().lower() in ("1", "on", "true", "yes")
_TITLE_FALLBACK_COLLECTIONS = frozenset({"movies", "series"})


def prebuild_bktrees(connection) -> None:
    """Eagerly build a BK-tree for every RapidFuzz table in ENTITY_RESOLUTION_CONFIG.

    Run in a BACKGROUND thread at startup (FASTAPI-TEXT2SQL-145) so uvicorn serves
    immediately: this warm-up only primes the same cache the lazy path in
    resolve_entities() fills on demand. Each tree is keyed by (table, id, norm_col) —
    the same key used at query time — and built through get_or_build_bktree so a
    concurrent lazy build of the same table does not double-build.

    Build order is **shortest table first** (by approximate row count): the smallest
    trees finish almost immediately, so the entities they back (e.g. collections)
    become resolvable within seconds of warm-up start while the large person tables
    are still building — instead of waiting behind them.

    Failures on individual tables are logged and skipped so a single broken table does
    not block the warm-up. Sets BKTREES_READY when the pass finishes (readiness probe).
    """
    global BKTREES_READY
    if not BKTREE_ENABLED:
        print("[entity] BKTREE_ENABLED=0, skipping BK-tree prebuild")
        BKTREES_READY = True
        return

    seen: set[tuple[str, str, str]] = set()
    cursor = connection.cursor()
    try:
        # Gather the distinct rapidfuzz build tasks declared in the config.
        tasks: list[tuple[str, str, str]] = []
        for entry in ENTITY_RESOLUTION_CONFIG:
            for search_cfg in entry.get("search_list") or []:
                if (search_cfg.get("search_mode") or "").strip().lower() != "rapidfuzz":
                    continue

                strtablename = search_cfg.get("strtablename")
                strtableid = search_cfg.get("strtableid")
                strcolumndesc = search_cfg.get("default_field")
                strcolumndescnorm = search_cfg.get("rapidfuzz_col_norm") or (f"{strcolumndesc}_NORM" if strcolumndesc else None)
                if not strtablename or not strtableid or not strcolumndescnorm:
                    continue

                cache_key = (strtablename, strtableid, strcolumndescnorm)
                if cache_key in seen or cache_key in _BKTREE_CACHE:
                    continue
                seen.add(cache_key)
                tasks.append(cache_key)

        # Order shortest-first so the quickest trees are ready soonest. Ties keep
        # config order (Python's sort is stable). Row-count probing happens up
        # front, before any (slow) build, and reuses the same cursor sequentially.
        row_counts = {cache_key: _estimate_table_rows(cursor, cache_key[0]) for cache_key in tasks}
        tasks.sort(key=lambda cache_key: row_counts[cache_key])
        if tasks:
            order_preview = ", ".join(f"{cache_key[0]}(~{row_counts[cache_key]})" for cache_key in tasks)
            print(f"[entity] BK-tree warm-up order (shortest first): {order_preview}")

        for cache_key in tasks:
            strtablename, strtableid, strcolumndescnorm = cache_key
            t0 = time.perf_counter()
            try:
                bktree_idx = get_or_build_bktree(
                    cache_key,
                    lambda c=cursor, t=strtablename, i=strtableid, n=strcolumndescnorm:
                        rapidfuzz_query.build_bktree_for_config(c, {"table": t, "id": i, "norm": n}),
                )
                print(f"[entity] BK-tree ready for {strtablename}.{strcolumndescnorm}: {bktree_idx.size} entries in {time.perf_counter() - t0:.1f}s")
            except Exception as e:
                print(f"[entity] BK-tree prebuild failed for {strtablename}.{strcolumndescnorm}: {e}")
    finally:
        cursor.close()
        BKTREES_READY = True


_SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _validate_entity_resolution_config(config: Any) -> list[dict]:
    if not isinstance(config, list):
        raise ValueError("ENTITY_RESOLUTION_CONFIG must be a list of objects.")
    for config_item in config:
        if not isinstance(config_item, dict):
            raise ValueError("Each entity resolution config entry must be an object.")
        if not isinstance(config_item.get("search_list"), list):
            raise ValueError("Each entity resolution config entry must contain a search_list array.")
        # FASTAPI-TEXT2SQL-309. Checked here, at load, so that a misspelt normaliser keeps the
        # previous configuration with a message, instead of reaching a request.
        for search_cfg in config_item["search_list"]:
            # Table and column names of `no_fuzzy_when_value_in` are written into a query, so
            # they are checked here: a name that is not a plain identifier keeps the previous
            # configuration instead of reaching a request.
            sources = (search_cfg or {}).get("no_fuzzy_when_value_in")
            if sources is not None:
                if not isinstance(sources, list):
                    raise ValueError("no_fuzzy_when_value_in must be a list of {table, column, equals}.")
                for source in sources:
                    names_used = [source.get("table"), source.get("column")] if isinstance(source, dict) else [None]
                    if isinstance(source, dict) and isinstance(source.get("equals"), dict):
                        names_used += list(source["equals"].keys())
                    if not all(isinstance(n, str) and _SQL_IDENTIFIER_RE.match(n) for n in names_used):
                        raise ValueError(f"no_fuzzy_when_value_in holds a table or column name that is not a plain identifier: {source}")
            names = (search_cfg or {}).get("rescue_normalizations")
            if names is None:
                continue
            if not isinstance(names, list):
                raise ValueError("rescue_normalizations must be a list of normaliser names.")
            unknown = [n for n in names if n not in rapidfuzz_query.RESCUE_NORMALIZERS]
            if unknown:
                raise ValueError(
                    f"rescue_normalizations names unknown normaliser(s) {unknown}; "
                    f"known: {sorted(rapidfuzz_query.RESCUE_NORMALIZERS)}"
                )
    return config


def _on_entity_extraction_prompt_change(content: str) -> None:
    global entity_extraction_prompt_template
    entity_extraction_prompt_template = content


def _on_entity_resolution_config_change(content: str) -> None:
    global ENTITY_RESOLUTION_CONFIG
    try:
        parsed = json.loads(content)
        ENTITY_RESOLUTION_CONFIG = _validate_entity_resolution_config(parsed)
    except Exception as e:
        # Keep the previous valid config rather than crashing the running app.
        print(f"[entity] Failed to reload entity_resolution.json, keeping previous config: {e}")


data_watcher.register(strentityextractionprompttemplate, _on_entity_extraction_prompt_change)
data_watcher.register(strentityresolutionconfigfile, _on_entity_resolution_config_change)


def _run_extraction_prompt(prompt_template: str, user_question: str, model_to_use: str, cache_label: str):
    """Run one extraction prompt and return its parsed JSON payload.

    Shared by the single-prompt path and by both halves of the split path
    (FASTAPI-TEXT2SQL-200), which differ only by the template they feed in.

    Args:
        prompt_template: Hot-reloaded template carrying a ``{user_question}`` slot.
        user_question: The raw, non-anonymized question.
        model_to_use: Already-normalized LLM model name.
        cache_label: Pipeline step name, used to tag prompt-cache observations.

    Returns:
        The parsed payload (``{"question": ..., "<Key>": value}``) or an
        ``{"error": ...}`` dict, which every caller already knows how to handle.
    """
    try:
        try:
            formatted_prompt = prompt_template.replace("{user_question}", user_question)
        except Exception as format_error:
            print(f"Error formatting prompt template: {str(format_error)}")
            print(f"User question: '{user_question}'")
            return {"error": f"Prompt formatting failed: {str(format_error)}"}

        try:
            json_content = t2s._call_chat_llm(
                model=model_to_use,
                system_prompt="You are a powerful entity extraction tool. Respond only with the JSON content, no explanations.",
                user_prompt=formatted_prompt,
                temperature=0,
                cache_label=cache_label,
            ).strip()
        except Exception as api_error:
            print(f"LLM API call failed: {str(api_error)}")
            print(f"API error type: {type(api_error)}")
            return {"error": f"LLM API call failed: {str(api_error)}"}

        if json_content.startswith("```json"):
            json_content = json_content[7:].strip()
        if json_content.endswith("```"):
            json_content = json_content[:-3].strip()

        print(f"Raw API response: '{json_content}'")
        print(f"Response length: {len(json_content)}")
        print(f"Response type: {type(json_content)}")

        cleaned_content = json_content.strip().strip("\n").strip("\r").strip("\n")
        if not cleaned_content.startswith("{") or not cleaned_content.endswith("}"):
            print("WARNING: Response doesn't look like complete JSON")
            if cleaned_content.startswith('"question"'):
                cleaned_content = "{" + cleaned_content + "}"
                print(f"Attempting to fix malformed JSON: {cleaned_content}")
            else:
                return {"error": "Incomplete JSON response from API", "raw_content": json_content}

        try:
            entity_extraction = json.loads(cleaned_content)
            print(f"Successfully parsed JSON: {entity_extraction}")
            # JSON guardrail (FASTAPI-TEXT2SQL-038): validate the output shape.
            ok, guard_error = json_guardrails.validate_llm_json(entity_extraction, "entity_extraction")
            if not ok:
                print(f"JSON guardrail failed in entity extraction: {guard_error}")
                return {"error": f"JSON guardrail: {guard_error}", "raw_content": json_content}
            return entity_extraction
        except json.JSONDecodeError as json_error:
            print(f"JSON parsing error in entity extraction: {str(json_error)}")
            print(f"Raw response content: '{json_content}'")
            print(f"Cleaned content: '{cleaned_content}'")
            return {"error": f"JSON parsing failed: {str(json_error)}", "raw_content": json_content}

    except Exception as e:
        print(f"Error in entity extraction: {str(e)}")
        return {"error": str(e)}


def f_entity_extraction(user_question: str, strentityextractionmodel: str = "default"):
    """Extract placeholders and an anonymized question from the raw user question."""
    print("Entity extraction")
    print("User question:", user_question)
    model_to_use = t2s._normalize_llm_model(strentityextractionmodel, strentityextractionmodeldefault)
    print("Entity extraction LLM model:", model_to_use)
    return _run_extraction_prompt(entity_extraction_prompt_template, user_question, model_to_use, "entity_extraction")


def extracted_entity_items(entity_extraction) -> list[tuple[str, Any]]:
    """Return only placeholder/value pairs, excluding extraction metadata."""
    if not isinstance(entity_extraction, dict):
        return []
    return [
        (str(key), value)
        for key, value in entity_extraction.items()
        if key not in ENTITY_EXTRACTION_METADATA_KEYS
    ]


def _find_entity_config(placeholder_key: str):
    """Return the first resolution config whose placeholder prefix matches the key."""
    for cfg in ENTITY_RESOLUTION_CONFIG:
        if isinstance(placeholder_key, str) and placeholder_key.startswith(cfg.get("placeholder_prefix", "")):
            return cfg
    return None



def _iter_entity_searches(cfg: dict):
    """Return the validated list of search configurations for a placeholder config."""
    searches = cfg.get("search_list")
    if not isinstance(searches, list):
        return []
    return [search for search in searches if isinstance(search, dict)]


def apply_value_rewrites(rules, value: str):
    """The value an entity entry's `value_rewrites` turn `value` into, or None.

    Each rule is {"pattern", "replace"}: a Python regular expression matched against the
    whole value (case ignored, curly apostrophe read as a straight one), and its replacement
    (`\\1` for a group). The first rule that matches wins. Awards declare them because the
    everyday name of a family is not the name the base stores: "Oscar" is no AWARD_NAME, so
    the exact lexicon missed and ChromaDB picked the nearest spelling, "Osgar" (an unrelated
    prize), and the SQL answered a red "No" to "Has a child actor ever won an Oscar?"
    (judge campaign of 2026-12-13). A bad rule is skipped, never fatal."""
    if not isinstance(rules, list) or not value:
        return None
    text = value.strip().replace("’", "'")
    for rule in rules:
        if not isinstance(rule, dict) or not rule.get("pattern"):
            continue
        try:
            m = re.fullmatch(rule["pattern"], text, flags=re.IGNORECASE)
            if m:
                return m.expand(rule.get("replace") or "").strip() or None
        except (re.error, IndexError):
            continue
    return None


# ---- Literal-equality rescue (FASTAPI-TEXT2SQL-244) --------------------------------------
#
# When extraction returns no entity, the text-to-SQL prompt still writes the user's words as
# a literal equality on a canonical column ("MOVIE_TITLE = 'Pour le plaisir'"), and nothing
# downstream ever looks at that literal: the planner iterates over extracted keys, of which
# there are none, so no ChromaDB lookup runs and the language-aware OR expansion of
# _substitute_entity_row never fires. On 2026-09-09 that compared a French title to the
# English column, returned 0 rows, and sent the question to the stronger model, which then
# added a release year from memory. The three helpers below let main.py put the literal back
# into placeholder form and run the ordinary resolver on it, so the rescue costs no LLM call
# and reuses every strategy, threshold and language rule already configured.


def rescue_columns() -> dict[str, str]:
    """Map a canonical column name to the placeholder prefix whose resolver targets it.

    Derived from the FIRST strategy of every resolver: its ``default_field`` is the column
    the text-to-SQL prompt compares a title or a name against. A column claimed by two
    different prefixes is dropped as ambiguous rather than guessed.
    """
    mapping: dict[str, str] = {}
    ambiguous: set = set()
    for cfg in ENTITY_RESOLUTION_CONFIG:
        prefix = cfg.get("placeholder_prefix")
        searches = _iter_entity_searches(cfg)
        if not prefix or not searches:
            continue
        column = str(searches[0].get("default_field") or "").strip().upper()
        if not column:
            continue
        if column in mapping and mapping[column] != prefix:
            ambiguous.add(column)
            continue
        mapping[column] = prefix
    for column in ambiguous:
        mapping.pop(column, None)
    return mapping


def find_literal_equalities(sql_query: str) -> list:
    """List the literal equalities on resolvable columns found in a SQL without placeholders.

    One dict per distinct (column, value), in SQL order: ``column``, ``value_sql`` (as
    written, quotes doubled), ``value`` (unescaped), ``prefix`` and ``placeholder``
    (``{{Prefix1}}``, numbered per prefix). A value that is itself a placeholder, or empty,
    is ignored.
    """
    columns = rescue_columns()
    if not columns or not sql_query:
        return []
    pattern = re.compile(
        r"\b(?P<col>" + "|".join(re.escape(c) for c in sorted(columns, key=len, reverse=True)) + r")\s*=\s*'(?P<val>(?:[^']|'')*)'",
        re.IGNORECASE,
    )
    found: list = []
    counters: dict[str, int] = {}
    seen: set = set()
    for match in pattern.finditer(sql_query):
        column = match.group("col").upper()
        value_sql = match.group("val")
        if value_sql.strip() == "" or value_sql.lstrip().startswith("{{"):
            continue
        key = (column, value_sql)
        if key in seen:
            continue
        seen.add(key)
        prefix = columns[column]
        counters[prefix] = counters.get(prefix, 0) + 1
        found.append({
            "column": column,
            "value_sql": value_sql,
            "value": value_sql.replace("''", "'"),
            "prefix": prefix,
            "placeholder": "{{" + f"{prefix}{counters[prefix]}" + "}}",
        })
    return found


def find_unbacked_entity_literals(
    sql_query: str,
    original_question: str,
    entity_extraction,
) -> list:
    """Return entity literals that came from neither the user nor extraction.

    A literal is grounded when its normalized value occurs as a complete phrase in
    the original question or equals an extracted entity value. This deliberately
    preserves a raw title such as ``Pour le plaisir`` when extraction missed it,
    while rejecting a recalled title such as ``The Conversation`` inferred from a
    plot description.

    The comparison is deliberately loose on surface form (case, diacritics,
    punctuation) and strict on words: folding ``2001: A Space Odyssey`` onto
    ``2001 A space odyssey`` costs nothing, since a title recalled from a plot
    description shares no words with the question at all (FASTAPI-TEXT2SQL-259).
    """
    def normalize(value) -> str:
        """Casefold, drop diacritics, and turn punctuation into a word separator.

        FASTAPI-TEXT2SQL-259. Comparing raw casefolded strings let a single colon
        separate the canonical title from the user's own wording, so a literal the
        user had plainly supplied was declared unbacked. Punctuation becomes a space
        rather than nothing, so ``Blow-Up`` and ``Blow Up`` both fold to ``blow up``
        instead of to ``blowup``.
        """
        folded = unicodedata.normalize("NFKD", str(value or "").casefold())
        folded = "".join(c for c in folded if not unicodedata.combining(c))
        return " ".join(re.sub(r"[^\w\s]", " ", folded).split())

    question = normalize(original_question)
    extracted_values = {
        normalize(value) for _, value in extracted_entity_items(entity_extraction)
        if normalize(value)
    }
    unbacked = []
    for item in find_literal_equalities(sql_query):
        value = normalize(item.get("value"))
        if not value:
            continue
        appears_in_question = bool(re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", question))
        if not appears_in_question and value not in extracted_values:
            unbacked.append(item)
    return unbacked


def placeholderize_literals(sql_query: str, literals: list) -> str:
    """Put each literal back into placeholder form, so the resolver can substitute it.

    ``MOVIE_TITLE = 'Pour le plaisir'`` becomes ``MOVIE_TITLE = '{{Movie_title1}}'``, the
    exact shape _substitute_entity_row expects (the optional table qualifier is left alone).
    """
    out = sql_query or ""
    for item in literals or []:
        pattern = re.compile(
            r"(\b" + re.escape(item["column"]) + r"\s*=\s*)'" + re.escape(item["value_sql"]) + "'",
            re.IGNORECASE,
        )
        out = pattern.sub(lambda m, ph=item["placeholder"]: m.group(1) + "'" + ph + "'", out)
    return out



def _sql_escape_literal(v: str) -> str:
    """Escape a string literal for safe inlined SQL replacement."""
    return str(v).replace("'", "''")


# Genre canonical maps live in closed_vocab and are loaded from the prompt at
# startup (see closed_vocab.init). Status_name and Serie_type canonicals are
# loaded from the database at startup. Aliases for all three live in
# data/closed_vocabularies.json and hot-reload via data_watcher.


# Regex-validated placeholders (numeric or string ID literals).
# Each entry: (placeholder_prefix, regex_pattern, is_numeric).
#   is_numeric=True  -> substitute as bare number (works for INT columns)
#   is_numeric=False -> substitute as a quoted SQL string literal (VARCHAR columns)
# More specific prefixes must come before less specific ones because dispatch
# uses startswith() on the placeholder key (e.g. IMDb_person_ID before IMDb_ID).
_REGEX_PLACEHOLDER_RULES: list[tuple[str, str, bool]] = [
    ("Release_year",         r"\d{4}", True),
    ("First_air_year",       r"\d{4}", True),
    ("Birth_year",           r"\d{4}", True),
    ("Death_year",           r"\d{4}", True),
    ("IMDb_person_ID",       r"nm\d+", False),
    ("IMDb_ID",              r"tt\d+", False),
    ("Wikidata_property_ID", r"P\d+",  False),
    ("Wikidata_ID",          r"Q\d+",  False),
    ("TMDb_ID",              r"\d+",   True),
    ("Criterion_spine_ID",   r"\d+",   True),
]


def _match_regex_placeholder_rule(key: str) -> tuple[str, str, bool] | None:
    """Return the first regex rule whose prefix matches the placeholder key."""
    if not isinstance(key, str):
        return None
    for prefix, pattern, is_numeric in _REGEX_PLACEHOLDER_RULES:
        if key.startswith(prefix):
            return prefix, pattern, is_numeric
    return None



class _PlannedEntity:
    """One extracted entity, resolved as far as the SQL is not needed.

    Produced by :func:`plan_entity_resolutions` (the expensive half: regex checks,
    closed-vocabulary lookups, ChromaDB, RapidFuzz, row lookups) and consumed by
    :func:`apply_entity_resolutions` (the cheap half: string substitution into the
    SQL, the justification and the answer). Keeping the two apart is what lets the
    resolution run while the text-to-SQL call is still in flight
    (FASTAPI-TEXT2SQL-201).

    Attributes:
        key: The extracted placeholder key, e.g. ``Person_name1``.
        placeholder: The literal ``{{key}}`` token.
        messages: Diagnostics recorded while deciding, replayed in order at apply time.
        substitution: ``fn(sql, justification, answer) -> (sql, justification, answer)``,
            or None when nothing could be resolved.
        final_message: Diagnostic emitted right after a successful substitution.
        require_present: When True, the substitution and its ``final_message`` only
            apply if the placeholder actually occurs in one of the three texts.
    """

    __slots__ = ("key", "placeholder", "messages", "substitution", "final_message", "require_present", "is_raw_fallback", "is_unmatchable_raw_fallback", "is_generic")

    def __init__(self, key: str, placeholder: str):
        self.key = key
        self.placeholder = placeholder
        self.messages = []
        self.substitution = None
        self.final_message = None
        self.require_present = False
        # True when every configured strategy failed and the user's own words were
        # substituted instead. FASTAPI-TEXT2SQL-156 needs this: substituting the raw value
        # REMOVES the placeholder, so ambiguous_question_for_text2sql drops back to 0 at the
        # exact moment resolution failed, and the caller loses the only signal it had.
        self.is_raw_fallback = False
        # True when that raw fallback carries no Latin letter, so the equality it produces
        # against a canonical name column cannot match anything (FASTAPI-TEXT2SQL-226).
        self.is_unmatchable_raw_fallback = False
        # True when the raw value was substituted without being a failed resolution: the
        # entity type has no entry in entity_resolution.json, or its entry declares
        # `miss_is_generic` (a character name with no character entity). The value was not
        # checked against the base, so an empty result proves nothing (FASTAPI-TEXT2SQL-371 step 4).
        self.is_generic = False

    def note(self, text: str) -> None:
        """Record a diagnostic to be replayed when the plan is applied."""
        self.messages.append(text)

    def resolve_with(self, substitution, final_message=None, require_present: bool = False, is_raw_fallback: bool = False, is_unmatchable_raw_fallback: bool = False, is_generic: bool = False) -> None:
        """Attach the substitution that resolves this placeholder."""
        self.substitution = substitution
        self.final_message = final_message
        self.require_present = require_present
        self.is_raw_fallback = is_raw_fallback
        self.is_unmatchable_raw_fallback = is_unmatchable_raw_fallback
        self.is_generic = is_generic


# FASTAPI-TEXT2SQL-225 / -226: a Latin letter anywhere means the value can plausibly match a
# canonical TMDb name column; none means it cannot.
_LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
_INNER_WHITESPACE_RE = re.compile(r"\s+")


def fold_for_exactness(value: str) -> str:
    """Fold typographic variants so two spellings of the SAME name compare equal.

    FASTAPI-TEXT2SQL-225. `fuzz.ratio` on two strings of length `n` differing by `k`
    characters is `(n-k)/n`, so a single difference caps at 66.7 on a three-character name
    against a gate of 87.8. A name in Han characters is two to four characters long and a
    name in Hangul is three, which makes the fuzzy gate strict equality in disguise exactly
    where variant spellings are the rule.

    **The obvious fix is refused, and the data says why.** A length-scaled edit-distance
    tolerance would accept any one-character difference on a short name. But 黑澤明 (Akira
    Kurosawa) and 黑澤清 (Kiyoshi Kurosawa) are both directors, both in this database, and
    differ by exactly one character. Any such tolerance merges them.

    So this folding is wired into the EXACTNESS test only, never into the score. It can turn
    a near-miss into an exact match; it can never soften a partial one, and it cannot bring
    two genuinely different characters together. What it covers, measured:

    - a space inside a Han name, "宮崎 駿" against "宮崎駿", where the space carries no meaning
    - the full-width Latin forms, "ＡＫＩＲＡ" against "akira"
    - the CJK compatibility ideographs that carry an NFKC decomposition

    Two classes are NOT covered, both deliberately, and both measured rather than assumed:

    - the simplified/traditional and shinjitai/traditional pairs, 黒 (U+9ED2) against 黑
      (U+9ED1), 张艺谋 against 張藝謀, which are distinct unified ideographs
    - the compatibility ideographs Unicode left WITHOUT a decomposition, 﨑 (U+FA11) among
      them, which NFKC therefore leaves untouched

    Both would need a Unihan-derived table (kTraditionalVariant) or an OpenCC-class
    dependency. That is a decision to take deliberately, not a line to slip into this
    function, and the alias table already carries both spellings for many people, which may
    well make it moot.
    """
    if not value:
        return ""
    folded = unicodedata.normalize("NFKC", value).strip().lower()
    if not _LATIN_LETTER_RE.search(folded):
        folded = _INNER_WHITESPACE_RE.sub("", folded)
    return folded


def is_unmatchable_against_canonical(value: str) -> bool:
    """True when substituting `value` raw into a canonical Latin name column cannot match.

    FASTAPI-TEXT2SQL-226. When every configured strategy fails, the raw value is substituted
    as-is, which yields `WHERE T_WC_T2S_PERSON.PERSON_NAME = '<value>'`. That column holds the
    canonical TMDb name; the non-Latin spellings live in `T_WC_T2S_PERSON_ALSO_KNOWN_AS` by
    design. A value carrying no Latin letter at all therefore cannot match, and the execution
    that follows is a guaranteed empty round trip before the stronger-model retry.

    A single Latin letter is enough to keep the old behaviour: "宮崎 Hayao" stays executable,
    and so does every misspelt Latin name, whose raw fallback does sometimes hit.
    """
    return bool(value) and not _LATIN_LETTER_RE.search(value)


def strip_declared_descriptors(value: str, search_cfg: dict) -> str:
    """Neutralise the generic descriptor words this strategy declares, if it declares any.

    FASTAPI-TEXT2SQL-227. `Collection_name` asks its rapidfuzz SEARCH to neutralise
    "collection" (`strip_franchise_stopwords`), and the search obeys: it ranks on
    COLLECTION_NAME_NORM, a generated column that is itself franchise-stripped. The GATE then
    scored the untouched display column, so it judged a pair of strings the search had never
    compared. Measured 2026-08-28 on "Who directed both jaws and the Indiana jones movie?":

        fuzz.ratio('indiana jones', 'indiana jones collection') = 70.27  against a gate of 72
        the same pair, descriptors neutralised                   = 100.0

    The search found the right collection and the gate turned it away over 1.73 points, which
    sent a correct SQL query into a raw fallback, zero rows, and a stronger-model retry.

    Read from `score_stopwords`, exactly like the embeddings branch does, so one entity type
    cannot hold two meanings for the same word across its own strategies. Falls back to the
    default franchise set when a strategy declares only `strip_franchise_stopwords`, so a gate
    can never again lag behind the search that same strategy configured.
    """
    words = search_cfg.get("score_stopwords")
    if words:
        return rapidfuzz_query.strip_franchise_words(value, words)
    if search_cfg.get("strip_franchise_stopwords"):
        return rapidfuzz_query.strip_franchise_words(value)
    return value


def resolution_key(value: str, search_cfg: dict) -> str:
    """Descriptors first, then typography: the key the confidence escape compares.

    Order matters. `strip_declared_descriptors` splits on whitespace, so it has to run before
    a fold that may remove whitespace. Monotone with respect to `fold_for_exactness`: two
    values equal after folding are still equal here, so FASTAPI-TEXT2SQL-225 keeps its
    behaviour to the letter and this can only ever admit more.
    """
    return fold_for_exactness(strip_declared_descriptors(value, search_cfg))


def _substitute_literal(placeholder: str, sql_value: str, text_value: str):
    """Build a substitution replacing ``placeholder`` by a bare SQL literal.

    Two regex passes so a quoted placeholder (``'{{X}}'``) and a bare one both go,
    which is how an integer id lands unquoted in an INT comparison.
    """
    def _apply(sql_query: str, justification: str, answer: str):
        """Apply the literal substitution to the three texts."""
        sql_query = re.sub(rf"'{re.escape(placeholder)}'", sql_value, sql_query, flags=re.IGNORECASE)
        sql_query = re.sub(rf"{re.escape(placeholder)}", sql_value, sql_query, flags=re.IGNORECASE)
        return sql_query, justification.replace(placeholder, text_value), answer.replace(placeholder, text_value)

    return _apply


def _substitute_plain(placeholder: str, sql_value: str, text_value: str):
    """Build a substitution using plain string replacement (generic / raw fallback)."""
    def _apply(sql_query: str, justification: str, answer: str):
        """Apply the plain substitution to the three texts."""
        return (
            sql_query.replace(placeholder, sql_value),
            justification.replace(placeholder, text_value),
            answer.replace(placeholder, text_value),
        )

    return _apply


def _substitute_entity_row(placeholder: str, target_col: str, strfieldnamenew: str, multi_cols: list, record_value):
    """Build the substitution for a row matched by embeddings or RapidFuzz.

    Voie B: when ``multi_cols`` is set, rewrite "COL = 'X'" into a language-agnostic
    OR predicate across every title column, so a film whose match-language column
    differs from the typed language is still reached (e.g. Varda's "Le Bonheur" is
    stored as MOVIE_TITLE='Happiness', MOVIE_TITLE_FR='Le Bonheur'). The query's
    other constraints (director, year) then pick the right homonym. An optional
    table qualifier (e.g. "T_WC_T2S_MOVIE.") is captured and re-applied to each OR
    term. Otherwise the target column is swapped for the match-language one.
    """
    record_value_sql = _sql_escape_literal(record_value)

    def _apply(sql_query: str, justification: str, answer: str):
        """Apply the resolved row's value to the three texts."""
        if multi_cols:
            def _or_group(match):
                """Expand one column equality into an OR across every title column."""
                qual = match.group("qual") or ""
                terms = " OR ".join(
                    f"{qual}{col} = '{record_value_sql}'" for col in multi_cols
                )
                return f"({terms})"

            qual_re = r"(?P<qual>(?:\w+\s*\.\s*)?)"
            sql_query = re.sub(
                qual_re + rf"\b{re.escape(target_col)}\b\s*=\s*'{re.escape(placeholder)}'",
                _or_group,
                sql_query,
                flags=re.IGNORECASE,
            )
            sql_query = re.sub(
                qual_re + rf"\b{re.escape(target_col)}\b\s*=\s*{re.escape(placeholder)}",
                _or_group,
                sql_query,
                flags=re.IGNORECASE,
            )
        else:
            sql_query = re.sub(
                rf"\b{re.escape(target_col)}\b\s*=\s*'{re.escape(placeholder)}'",
                f"{strfieldnamenew} = '{record_value_sql}'",
                sql_query,
                flags=re.IGNORECASE,
            )
            sql_query = re.sub(
                rf"\b{re.escape(target_col)}\b\s*=\s*{re.escape(placeholder)}",
                f"{strfieldnamenew} = '{record_value_sql}'",
                sql_query,
                flags=re.IGNORECASE,
            )
        sql_query = re.sub(
            rf"'{re.escape(placeholder)}'",
            f"'{record_value_sql}'",
            sql_query,
            flags=re.IGNORECASE,
        )
        sql_query = re.sub(
            rf"{re.escape(placeholder)}",
            f"'{record_value_sql}'",
            sql_query,
            flags=re.IGNORECASE,
        )
        return (
            sql_query,
            justification.replace(placeholder, str(record_value)),
            answer.replace(placeholder, str(record_value)),
        )

    return _apply


def _strategy_applies_to_language(search_cfg: dict, language_family) -> bool:
    """Same language filter as the strategy loop of `resolve_entities`."""
    if search_cfg.get("enabled") is False:
        return False
    only_in = search_cfg.get("apply_when_language_family_in")
    if isinstance(only_in, list) and (language_family is None or language_family not in only_in):
        return False
    not_in = search_cfg.get("apply_when_language_family_not_in")
    if isinstance(not_in, list) and language_family is not None and language_family in not_in:
        return False
    return True


def _canonical_key_columns(search_cfg: dict):
    """The column `resolve_to_canonical` reads off a matched row, as a list for the SELECT."""
    canonical = search_cfg.get("resolve_to_canonical")
    if isinstance(canonical, dict) and canonical.get("from_column"):
        return [canonical["from_column"]]
    return None


def _known_spelling_table(cursor, sources: list, raw_value: str):
    """The first table of `no_fuzzy_when_value_in` that holds `raw_value` as it is spelled.

    A strategy declares the tables where a value typed by the user may already exist, each as
    `{"table", "column", "equals": {column: value}}`. The value is compared to `column` as the
    generated SQL compares it (`column = 'value'`, under the collation of the column), so the
    test answers one question: would the words as typed match a row? Returns the table name,
    or None when no table holds the value.

    Why. A fuzzy match corrects a misspelling. A value that already matches rows as typed is
    not a misspelling: "Anna" is the credited name of thousands of roles, and correcting it to
    the character "Hanna" (ratio 88.9) would answer another question. With this test a
    correction is only ever made where the literal words match nothing, so it cannot take
    rows away from an answer that had some.

    The column compared is the name itself, not a key stripped of spaces and punctuation: on
    such a key "Spiderman" is found in every credit of "Spider-Man" and would be declared a
    name that exists, while the SQL, which compares the literal, finds only stray credits.
    """
    key = (raw_value or "").strip()
    if not key:
        return None
    for source in sources or []:
        table = source.get("table")
        column = source.get("column")
        conditions = [f"`{column}` = %s"]
        params = [key]
        for name, value in (source.get("equals") or {}).items():
            conditions.append(f"`{name}` = %s")
            params.append(value)
        cursor.execute(f"SELECT 1 AS FOUND FROM `{table}` WHERE {' AND '.join(conditions)} LIMIT 1", params)
        if cursor.fetchone():
            return table
    return None


def _exact_match_in_later_strategy(cursor, searches: list, current_index: int, raw_value: str, language_family):
    """FASTAPI-TEXT2SQL-365: the first later strategy that declares `exact_beats_earlier_fuzzy`
    and holds `raw_value` exactly (its own exact-match channel, same normalization and same
    popularity ordering as `search_first_match`). Returns (strategy, row) or (None, None).

    Why. The strategies run in order and the first accepted match wins, so a FUZZY hit on the
    main names (T_WC_T2S_PERSON, gate 84.5) ended the search before the alias table was read,
    even when the alias table held the very form asked for: "Chu Kong" went to Chu Bong at 87.5
    while "Chu Kong" is an alias of Paul Chu Kong; "Charles Chaplin" went to Charles Champlin.
    """
    q_norm = rapidfuzz_query.normalize_name(raw_value or "")
    if not q_norm.strip():
        # A value normalized to nothing would match the punctuation-only aliases ("...").
        return None, None
    for later_cfg in searches[current_index + 1:]:
        if not isinstance(later_cfg, dict) or not later_cfg.get("exact_beats_earlier_fuzzy"):
            continue
        if (later_cfg.get("search_mode") or "").strip().lower() != "rapidfuzz":
            continue
        if not _strategy_applies_to_language(later_cfg, language_family):
            continue
        table = later_cfg.get("strtablename")
        table_id = later_cfg.get("strtableid")
        desc = later_cfg.get("default_field")
        desc_norm = later_cfg.get("rapidfuzz_col_norm") or (f"{desc}_NORM" if desc else None)
        popularity = later_cfg.get("rapidfuzz_col_popularity") or later_cfg.get("order_by") or "POPULARITY"
        if not table or not table_id or not desc or not desc_norm:
            continue
        row = rapidfuzz_query.exact_match(
            cursor, table, table_id, desc, desc_norm, popularity, q_norm,
            popularity_join=later_cfg.get("popularity_join"),
            extra_columns=_canonical_key_columns(later_cfg),
        )
        if isinstance(row, dict):
            return later_cfg, row
    return None, None


def _substitute_canonical(placeholder: str, target_col: str, canonical_value, justification_value: str):
    """Build the substitution for a RapidFuzz AKA match resolved to its canonical value."""
    canonical_value_sql = _sql_escape_literal(str(canonical_value))

    def _apply(sql_query: str, justification: str, answer: str):
        """Apply the canonical value to the SQL and the AKA wording to the prose."""
        sql_query = re.sub(
            rf"\b{re.escape(target_col)}\b\s*=\s*'{re.escape(placeholder)}'",
            f"{target_col} = '{canonical_value_sql}'",
            sql_query,
            flags=re.IGNORECASE,
        )
        sql_query = re.sub(
            rf"\b{re.escape(target_col)}\b\s*=\s*{re.escape(placeholder)}",
            f"{target_col} = '{canonical_value_sql}'",
            sql_query,
            flags=re.IGNORECASE,
        )
        sql_query = re.sub(rf"'{re.escape(placeholder)}'", f"'{canonical_value_sql}'", sql_query, flags=re.IGNORECASE)
        sql_query = re.sub(rf"{re.escape(placeholder)}", f"'{canonical_value_sql}'", sql_query, flags=re.IGNORECASE)
        try:
            justification = justification.replace(placeholder, justification_value)
            answer = answer.replace(placeholder, justification_value)
        except Exception:
            pass
        return sql_query, justification, answer

    return _apply


def _plan_entity_row_substitution(*, cursor, planned: _PlannedEntity, cfg: dict, docid, doclang: str, message: str) -> bool:
    """Load the row behind a resolved document id and attach its substitution.

    Returns True when the row exists and the substitution was recorded. A missing
    row means the embeddings collection has drifted from the SQL table; that is
    reported as a diagnostic and treated as unresolved, so the next strategy runs.
    """
    if docid is None:
        return False

    languages_map = cfg.get("languages", {}) or {}
    strfieldnamenew = languages_map.get(doclang) or languages_map.get("*") or cfg.get("default_field")

    strtablename = cfg.get("strtablename")
    strtableid = cfg.get("strtableid")
    if not strtablename or not strtableid:
        return False

    strsql_query = "SELECT * FROM " + strtablename + " WHERE " + strtableid + " = %s"
    cursor.execute(strsql_query, (docid,))
    sql_query_results = cursor.fetchall()
    if not sql_query_results:
        planned.note(
            f"Entity resolution: embeddings returned docid={docid} (lang={doclang}) for {planned.placeholder}, "
            f"but no row exists in table {strtablename}.{strtableid}. Embeddings collection may be out of sync with the underlying table."
        )
        return False

    first_record = sql_query_results[0]
    first_record_value = first_record.get(strfieldnamenew, "")

    target_col = cfg.get("default_field")
    if not target_col:
        return False

    multi_cols = []
    if cfg.get("multi_language_match"):
        seen = set()
        for col in languages_map.values():
            if col and col not in seen:
                seen.add(col)
                multi_cols.append(col)

    planned.resolve_with(
        _substitute_entity_row(planned.placeholder, target_col, strfieldnamenew, multi_cols, first_record_value),
        final_message=message.format(placeholder=planned.placeholder, resolved=first_record_value),
    )
    return True


def plan_entity_resolutions(
    *,
    connection,
    entity_extraction,
    chromadb_collections_by_name: dict,
) -> dict[str, Any]:
    """Resolve every extracted entity as far as the generated SQL is not needed.

    This is the whole expensive half of entity resolution: regex validation,
    closed-vocabulary lookups, ChromaDB shortlists, RapidFuzz matching and the row
    lookups behind them. None of it reads the SQL, the justification or the answer,
    so it can run while the text-to-SQL call is still in flight
    (FASTAPI-TEXT2SQL-201). The SQL only appears in
    :func:`apply_entity_resolutions`, which is pure string substitution.

    Args:
        connection: Open database connection used for the resolution lookups.
        entity_extraction: Extraction payload, ``{"question": ..., "<Key>": value}``.
        chromadb_collections_by_name: Embeddings collections, keyed by name.

    Returns:
        dict with ``entities`` (list of :class:`_PlannedEntity`, in extraction
        order) and ``planning_time`` (seconds spent here, for the timing breakdown).
    """
    planning_start_time = time.time()
    # Every candidate weighed by an embeddings or rapidfuzz strategy, accepted or not
    # (FASTAPI-TEXT2SQL-206). Only Collection_name carries a threshold today, so twelve of the
    # fourteen resolvers accept their nearest neighbour however far it sits. Calibrating a
    # threshold needs the distribution of those distances, which nothing recorded until now.
    match_scores: list = []
    planned_entities: list[_PlannedEntity] = []

    # ---- TRACE COMPLETE DES BRANCHEMENTS (2026-08-30) --------------------------------
    #
    # OBJECTIF : la trace doit permettre de REJOUER le traitement d'une question a
    # posteriori. Toute decision qui change le sort d'un placeholder laisse donc un
    # `planned.note`, y compris, et surtout, les echecs.
    #
    # CE QUI A MOTIVE CET AUDIT. Le 2026-08-30, la resolution de {{Collection_name1}}
    # tombait en repli brut sans qu'on puisse savoir pourquoi : la branche RapidFuzz
    # sortait par `except Exception: continue` et par `best n'est pas un dict: continue`,
    # toutes deux MUETTES, et son seul message d'entree etait conditionne a Person_name.
    # L'absence de message ne distinguait donc pas trois situations opposees : la
    # strategie n'a pas tourne, elle a plante, elle n'a rien trouve. Un diagnostic a ete
    # construit sur cette ambiguite, puis dementi. Une sortie muette ne coute pas un
    # silence, elle coute une fausse conclusion.
    #
    # CE QUI RESTE VOLONTAIREMENT SANS NOTE, et c'est un choix, pas un oubli. Huit
    # sorties de boucle qui ne decident rien du sort du placeholder : la cle "question"
    # qui n'est pas un placeholder, le rang 0 de la shortlist deja juge comme `best`, les
    # `break`/`continue` qui suivent `resolved = True` et dont le succes est trace par le
    # `final_message` de `resolve_with`, et le parcours de rerang dont seul le verdict est
    # publie. Les tracer noierait la trace utile sous de la mecanique, ce qui reviendrait
    # au meme resultat qu'un trou : une trace qu'on ne lit plus.
    # ----------------------------------------------------------------------------------

    if isinstance(entity_extraction, dict):
        with connection.cursor() as cursor:
            for key, value in extracted_entity_items(entity_extraction):

                placeholder = "{{" + str(key) + "}}"
                planned = _PlannedEntity(str(key), placeholder)
                planned_entities.append(planned)

                regex_rule = _match_regex_placeholder_rule(key)
                if regex_rule is not None:
                    prefix, pattern, is_numeric = regex_rule
                    raw_value = "" if value is None else str(value).strip()
                    if raw_value == "" or not re.fullmatch(pattern, raw_value):
                        planned.note(
                            f"Entity resolution: {placeholder} -> rejected '{raw_value}' "
                            f"(does not match expected pattern {pattern} for {prefix}); leaving placeholder unresolved"
                        )
                        continue

                    if is_numeric:
                        sub_sql = raw_value
                        kind = "numeric"
                    else:
                        sub_sql = f"'{_sql_escape_literal(raw_value)}'"
                        kind = "regex string"

                    planned.resolve_with(
                        _substitute_literal(placeholder, sub_sql, raw_value),
                        final_message=f"Entity resolution: {placeholder} -> {raw_value} ({kind})",
                    )
                    continue

                if isinstance(key, str) and (key.startswith("Movie_genre") or key.startswith("Serie_genre")):
                    raw_value = "" if value is None else str(value).strip()
                    if raw_value == "":
                        planned.note(f"Entity resolution: {placeholder} -> empty value from extraction; placeholder left unresolved")
                        continue

                    if key.startswith("Movie_genre"):
                        genre_id = closed_vocab.resolve_movie_genre(raw_value)
                        side = "movie genre"
                    else:
                        genre_id = closed_vocab.resolve_serie_genre(raw_value)
                        side = "serie genre"
                    if genre_id is None:
                        planned.note(f"Entity resolution: {placeholder} -> unknown {side} '{raw_value}'; leaving placeholder unresolved")
                        continue

                    genre_id_str = str(genre_id)
                    planned.resolve_with(
                        _substitute_literal(placeholder, genre_id_str, raw_value),
                        final_message=f"Entity resolution: {placeholder} -> {genre_id_str} ({raw_value}) ({side})",
                    )
                    continue

                if isinstance(key, str) and key.startswith("Technical_format"):
                    raw_value = "" if value is None else str(value).strip()
                    if raw_value == "":
                        continue

                    technical_id = closed_vocab.resolve_technical(raw_value)
                    if technical_id is None:
                        planned.note(f"Entity resolution: {placeholder} -> unknown technical format '{raw_value}'; leaving placeholder unresolved")
                        continue

                    technical_id_str = str(technical_id)
                    planned.resolve_with(
                        _substitute_literal(placeholder, technical_id_str, raw_value),
                        final_message=f"Entity resolution: {placeholder} -> {technical_id_str} ({raw_value}) (technical_format)",
                    )
                    continue

                _fact_family = next((f for f in closed_vocab.WIKIPEDIA_FACT_ENTITIES if isinstance(key, str) and key.startswith(f)), None)
                if _fact_family:
                    raw_value = "" if value is None else str(value).strip()
                    if raw_value == "":
                        continue

                    fact_id = closed_vocab.resolve_wikipedia_fact(_fact_family, raw_value)
                    if fact_id is None:
                        planned.note(f"Entity resolution: {placeholder} -> unknown {_fact_family} '{raw_value}'; leaving placeholder unresolved")
                        continue

                    fact_id_str = str(fact_id)
                    planned.resolve_with(
                        _substitute_literal(placeholder, fact_id_str, raw_value),
                        final_message=f"Entity resolution: {placeholder} -> {fact_id_str} ({raw_value}) ({_fact_family.lower()})",
                    )
                    continue

                if isinstance(key, str) and key.startswith("Reception_label"):
                    raw_value = "" if value is None else str(value).strip()
                    if raw_value == "":
                        continue

                    label_id = closed_vocab.resolve_reception_label(raw_value)
                    if label_id is None:
                        planned.note(f"Entity resolution: {placeholder} -> unknown reception label '{raw_value}'; leaving placeholder unresolved")
                        continue

                    label_id_str = str(label_id)
                    planned.resolve_with(
                        _substitute_literal(placeholder, label_id_str, raw_value),
                        final_message=f"Entity resolution: {placeholder} -> {label_id_str} ({raw_value}) (reception_label)",
                    )
                    continue

                if isinstance(key, str) and (
                    key.startswith("Status_name")
                    or key.startswith("Serie_type")
                    or key.startswith("Department_name")
                ):
                    raw_value = "" if value is None else str(value).strip()
                    if raw_value == "":
                        planned.note(f"Entity resolution: {placeholder} -> empty value from extraction; placeholder left unresolved")
                        continue

                    if key.startswith("Status_name"):
                        entity_name = "Status_name"
                    elif key.startswith("Serie_type"):
                        entity_name = "Serie_type"
                    else:
                        entity_name = "Department_name"
                    canonical = closed_vocab.resolve(entity_name, raw_value)
                    if canonical is None:
                        planned.note(
                            f"Entity resolution: {placeholder} -> unknown {entity_name} value '{raw_value}'; "
                            "leaving placeholder unresolved"
                        )
                        continue

                    canonical_sql = _sql_escape_literal(str(canonical))
                    # The SQL takes the stored department, the sentence takes the user's own word.
                    # A department names a field of work ("Directing"), not the people in it: put
                    # in the sentence it gave "Here are the Directing who starred in their own
                    # movies" (2026-12-26). The word of the question also keeps its number and its
                    # language ("director", "directors", "réalisateurs"). Status and series type
                    # keep the stored label, which reads well in a sentence.
                    text_value = raw_value if entity_name == "Department_name" else str(canonical)
                    planned.resolve_with(
                        _substitute_literal(placeholder, f"'{canonical_sql}'", text_value),
                        final_message=f"Entity resolution: {placeholder} -> {canonical} ({raw_value}) ({entity_name})",
                    )
                    continue

                cfg = _find_entity_config(key)
                if cfg is None:
                    planned.note(f"Entity resolution: {placeholder} has no strategy in entity_resolution.json; substituting the raw value")
                    raw_value = "" if value is None else str(value)
                    if raw_value.strip() == "":
                        planned.note(f"Entity resolution: {placeholder} -> empty value from extraction; placeholder left unresolved")
                        continue
                    raw_value_sql = _sql_escape_literal(raw_value)
                    planned.resolve_with(
                        _substitute_plain(placeholder, raw_value_sql, raw_value),
                        final_message=f"Entity resolution: {placeholder} -> {raw_value} (generic)",
                        require_present=True,
                        is_generic=True,
                    )
                    continue

                raw_value = "" if value is None else str(value)
                if raw_value.strip() == "":
                    planned.note(f"Entity resolution: {placeholder} -> empty value from extraction; placeholder left unresolved")
                    continue

                # A known everyday name ("Oscar") becomes the stored one ("Academy Awards")
                # before any strategy runs, so the exact lexicon finds it and, while that
                # lexicon is not built yet, the raw fallback still writes the right name.
                _rewritten_from = None
                _rewritten = apply_value_rewrites(cfg.get("value_rewrites"), raw_value)
                if _rewritten and _rewritten != raw_value:
                    planned.note(f"Entity resolution: {placeholder} '{raw_value}' is a known alias, searched as '{_rewritten}'")
                    _rewritten_from, raw_value = raw_value, _rewritten

                raw_value_sql = _sql_escape_literal(raw_value)
                searches = _iter_entity_searches(cfg)
                resolved = False
                language_family = None
                if isinstance(key, str) and key.startswith("Person_name"):
                    try:
                        language_family = guess_language_family(raw_value)
                    except Exception as _exc:
                        planned.note(f"Entity resolution: {placeholder} language-family guess raised {type(_exc).__name__}: {_exc}; treating as unknown")
                        language_family = None
                    planned.note(f"Entity resolution: {placeholder} guessed language family = {language_family or 'unknown'}")

                _lexicon_missed = False
                for _search_index, search_cfg in enumerate(searches):
                    # FASTAPI-TEXT2SQL-360: a strategy can ship switched off ("enabled": false)
                    # and be switched on by hot reload, without a restart.
                    if search_cfg.get("enabled") is False:
                        continue
                    apply_when_language_family_in = search_cfg.get("apply_when_language_family_in")
                    if isinstance(apply_when_language_family_in, list):
                        if language_family is None or language_family not in apply_when_language_family_in:
                            continue

                    apply_when_language_family_not_in = search_cfg.get("apply_when_language_family_not_in")
                    if isinstance(apply_when_language_family_not_in, list):
                        if language_family is not None and language_family in apply_when_language_family_not_in:
                            continue

                    search_mode = (search_cfg.get("search_mode") or "").strip().lower()

                    if search_mode == "rapidfuzz":
                        strtablename = search_cfg.get("strtablename")
                        strtableid = search_cfg.get("strtableid")
                        if not strtablename or not strtableid:
                            planned.note(f"Entity resolution: {placeholder} skipped a RapidFuzz strategy declaring no strtablename/strtableid; check entity_resolution.json")
                            continue

                        strcolumndesc = search_cfg.get("default_field")
                        strcolumndescnorm = search_cfg.get("rapidfuzz_col_norm") or (f"{strcolumndesc}_NORM" if strcolumndesc else None)
                        strcolumndesckey = search_cfg.get("rapidfuzz_col_key") or (f"{strcolumndesc}_KEY" if strcolumndesc else None)
                        strcolumnpopularity = search_cfg.get("rapidfuzz_col_popularity") or search_cfg.get("order_by") or "POPULARITY"
                        if not strcolumndesc or not strcolumndescnorm or not strcolumndesckey:
                            planned.note(f"Entity resolution: {placeholder} skipped the RapidFuzz strategy on {strtablename}: missing default_field / _NORM / _KEY column names")
                            continue

                        if isinstance(key, str) and key.startswith("Person_name"):
                            planned.note(f"Entity resolution: {placeholder} searching with RapidFuzz in table {strtablename} (language family: {language_family or 'unknown'})")

                        try:
                            has_fulltext = rapidfuzz_query.db_has_fulltext(cursor, strtablename, strcolumndescnorm)
                            bktree_idx = None
                            if BKTREE_ENABLED:
                                cache_key = (strtablename, strtableid, strcolumndescnorm)
                                was_cached = cache_key in _BKTREE_CACHE
                                try:
                                    bktree_idx = get_or_build_bktree(
                                        cache_key,
                                        lambda: rapidfuzz_query.build_bktree_for_config(
                                            cursor,
                                            {
                                                "table": strtablename,
                                                "id": strtableid,
                                                "norm": strcolumndescnorm,
                                            },
                                        ),
                                    )
                                    if not was_cached and bktree_idx is not None:
                                        print(f"[entity] BK-tree loaded on-demand for RapidFuzz search on {strtablename}.{strcolumndescnorm}: {bktree_idx.size} entries")
                                    # A table rewritten by a nightly job declares how long its
                                    # tree may be kept; this request goes on with the one it has.
                                    if search_cfg.get("bktree_refresh_hours"):
                                        refresh_bktree_in_background(cache_key, float(search_cfg["bktree_refresh_hours"]) * 3600)
                                except Exception as _exc:
                                    planned.note(f"Entity resolution: {placeholder} BK-tree unavailable for {strtablename}.{strcolumndescnorm} ({type(_exc).__name__}: {_exc}); the lexical search runs without it")
                                    bktree_idx = None
                            _rf_args = (
                                cursor,
                                strtablename,
                                strtableid,
                                strcolumndesc,
                                strcolumndescnorm,
                                strcolumndesckey,
                                strcolumnpopularity,
                            )
                            # The key `resolve_to_canonical` reads off the matched row must be
                            # selected with it. The person alias table gets it through its
                            # popularity join; the character alias table has its popularity in a
                            # column of its own, so nothing else would bring ID_CHARACTER along
                            # and every hit would keep the alias spelling.
                            _rf_extra_columns = _canonical_key_columns(search_cfg)
                            rapidfuzz_result = rapidfuzz_query.search_first_match(
                                *_rf_args,
                                raw=raw_value,
                                has_fulltext=has_fulltext,
                                timings_enabled=False,
                                bktree=bktree_idx,
                                # FASTAPI-TEXT2SQL-214 / -218: the metric is declared by the
                                # entity, and the SAME one is used to rank here and to judge
                                # below. Absent from a strategy, it falls back to `ratio`, so
                                # every strategy that says nothing keeps its old behaviour.
                                score_metric=search_cfg.get("score_metric"),
                                max_extra_tokens=int(
                                    search_cfg.get("max_extra_tokens", rapidfuzz_query.DEFAULT_MAX_EXTRA_TOKENS)
                                ),
                                # FASTAPI-TEXT2SQL-218, Do #3. Declared only by strategies whose
                                # table has no popularity of its own (the alias table), so a tie
                                # is broken by the person's real popularity instead of by their
                                # TMDb id, which ranked the most recently added first.
                                popularity_join=search_cfg.get("popularity_join"),
                                extra_columns=_rf_extra_columns,
                                # With a tree that is refreshed, the rows are read by name:
                                # the ids of a rebuilt table are not those the tree holds.
                                bktree_fetch_by_norm=bool(search_cfg.get("bktree_refresh_hours")),
                                # Neutralize generic franchise words (collections): "Star Wars
                                # universe" ~ "Star Wars Collection". Applied to the query and,
                                # in-memory, to each candidate NORM, so no stored-column backfill
                                # is required. Opt-in per strategy in entity_resolution.json.
                                strip_stopwords=bool(search_cfg.get("strip_franchise_stopwords")),
                            )
                        except Exception as _exc:
                            planned.note(f"Entity resolution: {placeholder} RapidFuzz search on {strtablename} RAISED {type(_exc).__name__}: {_exc}; falling through to the next strategy")
                            continue

                        # Le repli A (2026-08-30) a ete RETIRE le 2026-08-31, et la raison
                        # merite d'etre gardee. Il rejouait la recherche avec
                        # strip_stopwords=False quand la premiere revenait vide, sur l'idee que
                        # le descripteur aiderait a TROUVER. La lecture de fetch_candidates dit
                        # le contraire sur cette implementation : le plein texte est CONJONCTIF
                        # (+token* sur chacun des trois tokens les plus longs) et le LIKE de
                        # dernier recours ne garde que tokens[0], le mot le plus LONG. Rejouer
                        # sans neutralisation EXIGE donc un mot de plus et, sur « collection
                        # criterion », deplace le LIKE de '%criterion%' vers '%collection%'.
                        # Le repli ne pouvait pas elargir, il ne pouvait que nuire.
                        #
                        # Ce que le repli visait vraiment est traite en amont desormais : la
                        # correspondance exacte et la cle de prefixe lisent la forme complete
                        # (rapidfuzz_query.py, -236), et le garde empty_query teste cette meme
                        # forme, si bien qu'une valeur faite uniquement de descripteurs garde
                        # ses canaux au lieu de ne rien rendre.
                        best = (rapidfuzz_result or {}).get("best")
                        if not isinstance(best, dict):
                            planned.note(f"Entity resolution: {placeholder} -> no RapidFuzz candidate at all in {strtablename} for '{raw_value}'; falling through to the next strategy")
                            continue

                        # `compact_key_is_exact` (declared by the character names): a candidate
                        # that differs from the value only by spaces, punctuation and the accents
                        # of Latin letters is the same name, not a near miss. "Ant Man" is
                        # "Ant-Man", "C3PO" is "C-3PO", "Spiderman" is "Spider-Man", "Cleopatre"
                        # is "Cléopâtre". Such a candidate is taken wherever it sits in the
                        # shortlist, passes the gate whatever its ratio (85.7 for "Ant Man",
                        # 77.8 for "Cleopatre", under the gate of 88) and is not a correction.
                        # Accents count in the ratio, one wrong letter each, so before
                        # FASTAPI-TEXT2SQL-447 "Cleopatre" fell to the generic substitution and
                        # returned 11 films of 73 (2026-12-13). The fold is in this equality only,
                        # never in the score (see to_key_unaccented).
                        _sought_compact = ""
                        if search_cfg.get("compact_key_is_exact") and strcolumndesc:
                            _sought_compact = rapidfuzz_query.to_key_unaccented(raw_value)
                            if _sought_compact and rapidfuzz_query.to_key_unaccented(str(best.get(strcolumndesc) or "")) != _sought_compact:
                                # Two passes: a spelling with the same accents first ("René" is not
                                # taken as "Rene" when both are in the shortlist), then accents apart.
                                _ranked = [c for c in (rapidfuzz_result or {}).get("ranked") or [] if isinstance(c, dict)]
                                _with_accents = rapidfuzz_query.to_key(raw_value)
                                _ordered = ([c for c in _ranked if rapidfuzz_query.to_key(str(c.get(strcolumndesc) or "")) == _with_accents]
                                            + _ranked)
                                for _cand in _ordered:
                                    if rapidfuzz_query.to_key_unaccented(str(_cand.get(strcolumndesc) or "")) == _sought_compact:
                                        planned.note(
                                            f"Entity resolution: {placeholder} -> '{_cand.get(strcolumndesc)}' is '{raw_value}' "
                                            f"spaces, punctuation and accents apart; taken ahead of the top candidate '{best.get(strcolumndesc)}'"
                                        )
                                        best = _cand
                                        break

                        # Same measurement as the embeddings path (FASTAPI-TEXT2SQL-206), and
                        # deliberately the same metric: fuzz.ratio between the sought value and
                        # the matched text, which is exactly what min_fuzz_ratio gates on. Using
                        # rapidfuzz's own internal score instead would produce two scales that
                        # cannot be compared when calibrating.
                        #
                        # FASTAPI-TEXT2SQL-218 completes that reasoning. It was right about the
                        # SCALE and silent about the CHOICE: ranking still ran on WRatio, so the
                        # gate measured, correctly, a candidate that had been selected by another
                        # rule. `rank_candidates` now ranks with this same metric, and the
                        # strategy declares which one. The strings compared are deliberately
                        # unchanged (raw value against the display column, both lowercased, not
                        # the NORM column the ranker uses), so the thresholds calibrated by -206
                        # keep the meaning they were measured with.
                        # Initialises avant le try : le garde ci-dessous les lit, et un echec
                        # precoce du bloc les laisserait indefinis.
                        _matched_text = ""
                        _sought_norm = ""
                        _matched_norm = ""
                        _sought_fold = ""
                        _matched_fold = ""
                        _sought_key = ""
                        _matched_key = ""
                        _rf_ratio = None
                        try:
                            _matched_text = str(best.get(strcolumndesc) or "") if strcolumndesc else ""
                            _sought_norm = raw_value.strip().lower()
                            _matched_norm = _matched_text.strip().lower()
                            # FASTAPI-TEXT2SQL-225: exactness only, never the score.
                            _sought_fold = fold_for_exactness(_sought_norm)
                            _matched_fold = fold_for_exactness(_matched_norm)
                            # FASTAPI-TEXT2SQL-227: same escape, one step wider.
                            _sought_key = resolution_key(_sought_norm, search_cfg)
                            _matched_key = resolution_key(_matched_norm, search_cfg)
                            _rf_metric = rapidfuzz_query.resolve_score_metric(search_cfg.get("score_metric"))
                            _rf_max_extra = int(
                                search_cfg.get("max_extra_tokens", rapidfuzz_query.DEFAULT_MAX_EXTRA_TOKENS)
                            )
                            # FASTAPI-TEXT2SQL-236, volet 1. La garde notait les colonnes
                            # d'AFFICHAGE pendant que le classement comparait des chaines
                            # neutralisees : elle jugeait un couple que la recherche n'avait
                            # jamais compare. Mesure du 2026-08-30 sur Criterion :
                            # ratio('collection criterion', 'the criterion collection') = 54,5
                            # contre une garde a 72, alors que le meme couple neutralise vaut
                            # 81,8. Le candidat etait le BON et il partait en repli brut.
                            #
                            # Le sens du deplacement est connu et va dans le bon sens : un vrai
                            # positif MONTE (54,5 vers 81,8) et un faux positif DESCEND
                            # ("wagonlit collection" contre "life collection" tombe de 76,5 a
                            # 33,3, mesure du 2026-08-24). La garde devient donc plus
                            # discriminante, pas plus laxiste. C'est aussi pourquoi les seuils
                            # doivent etre recalibres au banc plutot que deduits de deux points.
                            _rf_ratio = (
                                _rf_metric(
                                    strip_declared_descriptors(_sought_norm, search_cfg),
                                    strip_declared_descriptors(_matched_norm, search_cfg),
                                    max_extra_tokens=_rf_max_extra,
                                )
                                if _matched_norm
                                else 0.0
                            )
                            match_scores.append({
                                "placeholder": placeholder,
                                "search_mode": "rapidfuzz",
                                "collection": search_cfg.get("collection"),
                                # La table, et pas seulement la collection : les deux strategies
                                # Person_name declarent toutes deux `persons`, seule la table les
                                # distingue (T_WC_T2S_PERSON contre la table des alias). Sans elle
                                # on ne peut pas savoir laquelle a produit un score, ce qui est
                                # indispensable pour calibrer la seconde (FASTAPI-TEXT2SQL-206).
                                "table": search_cfg.get("strtablename"),
                                "sought": raw_value,
                                "candidate": _matched_text,
                                "distance": None,
                                "fuzz_ratio": round(float(_rf_ratio), 1),
                                "exact_match": _sought_norm == _matched_norm,
                                # Same test after typographic folding, recorded separately so the
                                # bench can weigh what the folding admits (FASTAPI-TEXT2SQL-225).
                                "exact_match_folded": _sought_fold == _matched_fold,
                                # And once the declared descriptors are neutralised too, which
                                # is what the escape actually tests (FASTAPI-TEXT2SQL-227).
                                "exact_match_descriptors": _sought_key == _matched_key,
                                "rejected": False,
                                "auto": bool((rapidfuzz_result or {}).get("auto")),
                                "min_fuzz_ratio": search_cfg.get("min_fuzz_ratio"),
                                # FASTAPI-TEXT2SQL-214: the bench compares distributions, and two
                                # metrics produce two distributions. A score without the name of
                                # the rule that produced it cannot be calibrated against anything.
                                "score_metric": (search_cfg.get("score_metric") or rapidfuzz_query.DEFAULT_SCORE_METRIC),
                            })
                        except Exception as _exc:
                            planned.note(f"Entity resolution: {placeholder} could not score the RapidFuzz candidate ({type(_exc).__name__}: {_exc}); confidence judged without a ratio")
                            _rf_ratio = None

                        # Confidence gate, rapidfuzz side (FASTAPI-TEXT2SQL-206). `min_fuzz_ratio`
                        # existed but was read ONLY in the embeddings branch, so declaring it on a
                        # rapidfuzz strategy did strictly nothing. That is why Person_name, which
                        # is rapidfuzz-only, could never fail: it always returned its best match
                        # however far, and invented names resolved to real people
                        # ("Zamboni-Trask" -> "Massimo Zamboni" at 50.0).
                        #
                        # Same semantics as the embeddings gate, to the letter: an exact
                        # normalized match always passes, a rejection falls through to the next
                        # strategy and, failing that, to the raw fallback the entity identification
                        # retry then catches.
                        # FASTAPI-TEXT2SQL-225 and -227: the exactness escape runs on a key that
                        # neutralises the descriptors this strategy declares, then folds
                        # typographic variants. **The score itself is deliberately untouched.**
                        # The comment above is right that -206 calibrated every threshold on the
                        # raw display column, and moving that scale would invalidate all of them
                        # at once. Widening the ESCAPE costs the calibration nothing, because an
                        # escape admits equality and never a near miss. It is also what keeps
                        # 黑澤明 and 黑澤清 apart: neither folding nor stripping ever turns one
                        # character into another.
                        if (
                            _sought_key
                            and _sought_key == _matched_key
                            and _sought_norm != _matched_norm
                        ):
                            planned.note(
                                f"Entity resolution: {placeholder} -> exact once descriptors and "
                                f"typography are neutralised ('{raw_value}' = '{_matched_text}'), "
                                f"confidence gate skipped"
                            )
                        _same_compact = bool(_sought_compact) and _sought_compact == rapidfuzz_query.to_key_unaccented(_matched_text)
                        if _same_compact and _sought_norm != _matched_norm:
                            planned.note(
                                f"Entity resolution: {placeholder} -> same name, spaces, punctuation and accents apart "
                                f"('{raw_value}' = '{_matched_text}'), confidence gate skipped"
                            )
                        _rf_min = search_cfg.get("min_fuzz_ratio")
                        _rf_rejected = (
                            _rf_min is not None
                            and _rf_ratio is not None
                            and _sought_key != _matched_key
                            and not _same_compact
                            and _rf_ratio < _rf_min
                        )
                        # FASTAPI-TEXT2SQL-224. The gate read `ranked[0]` and gave up, while
                        # `search_first_match` returns a shortlist of ten. Walking it changes
                        # nothing about WHAT the gate accepts, every candidate facing the same
                        # threshold and the same folding escape of -225; it changes how many
                        # candidates the gate is allowed to see. Rank order is preserved, so the
                        # first that passes wins, exactly as if it had been ranked first.
                        if _rf_rejected:
                            for _rank, _cand in enumerate((rapidfuzz_result or {}).get("ranked") or []):
                                if _rank == 0 or not isinstance(_cand, dict):
                                    continue
                                try:
                                    _cand_text = str(_cand.get(strcolumndesc) or "") if strcolumndesc else ""
                                    _cand_norm = _cand_text.strip().lower()
                                    if not _cand_norm:
                                        planned.note(f"Entity resolution: {placeholder} shortlist rank {_rank + 1} carries no comparable text; candidate skipped")
                                        continue
                                    _cand_fold = fold_for_exactness(_cand_norm)
                                    # FASTAPI-TEXT2SQL-227: the shortlist walk judges by the same
                                    # rule as the first entry, descriptors included, otherwise a
                                    # candidate could be accepted at rank 1 and refused at rank 4
                                    # on a difference the strategy itself declared meaningless.
                                    _cand_key = resolution_key(_cand_norm, search_cfg)
                                    # Meme echelle que la garde ci-dessus (-236) : sans cela un
                                    # candidat serait accepte au rang 1 et refuse au rang 4 sur
                                    # une difference que la strategie declare non identifiante.
                                    _cand_ratio = float(_rf_metric(
                                        strip_declared_descriptors(_sought_norm, search_cfg),
                                        strip_declared_descriptors(_cand_norm, search_cfg),
                                        max_extra_tokens=_rf_max_extra))
                                except Exception as _exc:
                                    planned.note(f"Entity resolution: {placeholder} could not score shortlist rank {_rank + 1} ({type(_exc).__name__}: {_exc}); candidate skipped")
                                    continue
                                if (_sought_key and _sought_key == _cand_key) or _cand_ratio >= _rf_min:
                                    best = _cand
                                    _matched_text, _matched_norm, _matched_fold = _cand_text, _cand_norm, _cand_fold
                                    _matched_key = _cand_key
                                    _rf_ratio = _cand_ratio
                                    _rf_rejected = False
                                    if match_scores and match_scores[-1].get("search_mode") == "rapidfuzz":
                                        match_scores[-1].update({
                                            "candidate": _cand_text,
                                            "fuzz_ratio": round(_cand_ratio, 1),
                                            "rescued_rank": _rank,
                                        })
                                    planned.note(
                                        f"Entity resolution: {placeholder} -> top RapidFuzz candidate refused, "
                                        f"accepted '{_cand_text}' found at rank {_rank + 1} of the shortlist "
                                        f"(fuzz_ratio={_cand_ratio:.0f}, min_fuzz_ratio={_rf_min}) in {strtablename}"
                                    )
                                    break
                        if _rf_rejected:
                            if match_scores and match_scores[-1].get("search_mode") == "rapidfuzz":
                                match_scores[-1]["rejected"] = True
                            planned.note(
                                f"Entity resolution: {placeholder} -> rejected best RapidFuzz candidate "
                                f"'{_matched_text}' (fuzz_ratio={_rf_ratio:.0f}) below confidence "
                                f"threshold (min_fuzz_ratio={_rf_min}) in {strtablename}"
                            )
                            continue

                        # Confidence gate (FASTAPI-TEXT2SQL-062): when `require_confident`
                        # is set, only accept an exact / high-confidence auto-correct
                        # (rapidfuzz `auto` True) so a low-confidence lexical guess falls
                        # through to the next strategy (e.g. embeddings) instead of
                        # substituting a wrong entity. Off by default so existing
                        # Person_name strategies keep their always-resolve behaviour.
                        if search_cfg.get("require_confident") and not (rapidfuzz_result or {}).get("auto"):
                            planned.note(
                                f"Entity resolution: {placeholder} -> RapidFuzz best match not confident "
                                f"({(rapidfuzz_result or {}).get('reason')}); falling through to next strategy"
                            )
                            continue

                        # A strategy may refuse to CORRECT a value the base already holds as
                        # typed (`no_fuzzy_when_value_in`, declared by the character names).
                        # Only the same name passes untested: an exact hit, or one that differs
                        # by spaces, punctuation and accents (the same key as the gate above:
                        # "Cleopatre" exists as typed in the credits, the collation ignoring
                        # accents, and must still reach "Cléopâtre"). A hit that is equal once the article is
                        # dropped is tested like a misspelling, because the article can be the
                        # whole difference between two characters: "The Thing" is not resolvable
                        # and "Thing", of another family, is. If the test cannot run, the
                        # correction is refused too: the raw value is what the question said.
                        _known_sources = search_cfg.get("no_fuzzy_when_value_in")
                        _same_compact = bool(_sought_compact) and _sought_compact == rapidfuzz_query.to_key_unaccented(_matched_text)
                        if (
                            _known_sources
                            and not _same_compact
                            and _sought_norm != _matched_norm
                            and not (
                                (rapidfuzz_result or {}).get("reason") == "exact"
                                and best is (rapidfuzz_result or {}).get("best")
                            )
                        ):
                            try:
                                _known_table = _known_spelling_table(cursor, _known_sources, raw_value)
                            except Exception as _exc:
                                planned.note(f"Entity resolution: {placeholder} could not check whether '{raw_value}' exists as typed ({type(_exc).__name__}: {_exc}); the fuzzy match '{_matched_text}' is refused")
                                _known_table = "(check failed)"
                            if _known_table:
                                if match_scores and match_scores[-1].get("search_mode") == "rapidfuzz":
                                    match_scores[-1]["rejected"] = True
                                    match_scores[-1]["blocked_by_known_value"] = _known_table
                                planned.note(
                                    f"Entity resolution: {placeholder} -> fuzzy match '{_matched_text}' "
                                    f"(fuzz_ratio={(_rf_ratio or 0):.0f}) refused: '{raw_value}' exists as typed "
                                    f"in {_known_table}, so it is a name and not a misspelling"
                                )
                                continue

                        # FASTAPI-TEXT2SQL-365 (voie 1). The match accepted above may be fuzzy.
                        # Before it ends the search, a later strategy that declares
                        # `exact_beats_earlier_fuzzy` (the person alias table) is asked whether it
                        # holds the value EXACTLY; if so, and if that row's person is at least as
                        # popular as the fuzzy candidate, the exact alias wins. The popularity
                        # guard is what keeps "john voigt" on Jon Voight, a typo, rather than on
                        # Wolfgang Zilzer, an obscure actor once credited as "John Voigt".
                        # Measured on the 2,131 executions of the 1.1.20 campaigns: 61 fuzzy
                        # person hits, 4 with an exact alias of another person
                        # (text2sql-eval/check-exact-alias-over-fuzzy-name-20261105.txt).
                        _fuzzy_hit = (
                            (rapidfuzz_result or {}).get("reason") != "exact"
                            and _sought_norm != _matched_norm
                            and _sought_key != _matched_key
                        )
                        if _fuzzy_hit:
                            try:
                                _exact_cfg, _exact_row = _exact_match_in_later_strategy(
                                    cursor, searches, _search_index, raw_value, language_family
                                )
                            except Exception as _exc:
                                planned.note(f"Entity resolution: {placeholder} exact probe of the later strategies raised {type(_exc).__name__}: {_exc}; the fuzzy match stands")
                                _exact_cfg, _exact_row = None, None
                            if _exact_cfg is not None:
                                _exact_pop_col = _exact_cfg.get("rapidfuzz_col_popularity") or _exact_cfg.get("order_by") or "POPULARITY"
                                try:
                                    _exact_pop = float(_exact_row.get(_exact_pop_col) or 0)
                                    _fuzzy_pop = float(best.get(strcolumnpopularity) or 0)
                                except (TypeError, ValueError):
                                    _exact_pop, _fuzzy_pop = 0.0, 0.0
                                _exact_text = str(_exact_row.get(_exact_cfg.get("default_field")) or "")
                                if _exact_pop >= _fuzzy_pop:
                                    planned.note(
                                        f"Entity resolution: {placeholder} -> fuzzy match '{_matched_text}' in {strtablename} "
                                        f"(popularity {_fuzzy_pop:.1f}) yields to the exact form '{_exact_text}' in "
                                        f"{_exact_cfg.get('strtablename')} (popularity {_exact_pop:.1f})"
                                    )
                                    if match_scores and match_scores[-1].get("search_mode") == "rapidfuzz":
                                        match_scores[-1]["yielded_to_exact"] = _exact_cfg.get("strtablename")
                                    match_scores.append({
                                        "placeholder": placeholder,
                                        "search_mode": "rapidfuzz",
                                        "collection": _exact_cfg.get("collection"),
                                        "table": _exact_cfg.get("strtablename"),
                                        "sought": raw_value,
                                        "candidate": _exact_text,
                                        "distance": None,
                                        "fuzz_ratio": 100.0,
                                        "exact_match": True,
                                        "exact_match_folded": True,
                                        "exact_match_descriptors": True,
                                        "rejected": False,
                                        "auto": True,
                                        "min_fuzz_ratio": _exact_cfg.get("min_fuzz_ratio"),
                                        "score_metric": (_exact_cfg.get("score_metric") or rapidfuzz_query.DEFAULT_SCORE_METRIC),
                                        "preempted_fuzzy": strtablename,
                                    })
                                    search_cfg = _exact_cfg
                                    best = _exact_row
                                    strtablename = _exact_cfg.get("strtablename")
                                    strtableid = _exact_cfg.get("strtableid")
                                    strcolumndesc = _exact_cfg.get("default_field")
                                else:
                                    planned.note(
                                        f"Entity resolution: {placeholder} -> exact form '{_exact_text}' in "
                                        f"{_exact_cfg.get('strtablename')} (popularity {_exact_pop:.1f}) is less popular "
                                        f"than the fuzzy match '{_matched_text}' (popularity {_fuzzy_pop:.1f}); the fuzzy match stands"
                                    )

                        docid = best.get(strtableid)
                        if docid is None:
                            continue

                        resolve_to_canonical = search_cfg.get("resolve_to_canonical")
                        if isinstance(resolve_to_canonical, dict):
                            aka_value = best.get(strcolumndesc) if strcolumndesc else None
                            if aka_value is None:
                                aka_value = raw_value

                            canonical_value = None
                            try:
                                from_col = resolve_to_canonical.get("from_column")
                                canonical_table = resolve_to_canonical.get("table")
                                canonical_id_col = resolve_to_canonical.get("id_column")
                                canonical_value_col = resolve_to_canonical.get("value_column")
                                canonical_id_val = best.get(from_col) if from_col else None
                                if canonical_id_val is not None and canonical_table and canonical_id_col and canonical_value_col:
                                    cursor.execute(
                                        f"SELECT `{canonical_value_col}` FROM `{canonical_table}` WHERE `{canonical_id_col}` = %s LIMIT 1",
                                        (canonical_id_val,),
                                    )
                                    row = cursor.fetchone()
                                    if isinstance(row, dict):
                                        canonical_value = row.get(canonical_value_col)
                            except Exception as _exc:
                                planned.note(f"Entity resolution: {placeholder} canonical lookup raised {type(_exc).__name__}: {_exc}")
                                canonical_value = None

                            if canonical_value is None or str(canonical_value).strip() == "":
                                planned.note(f"Entity resolution: {placeholder} -> {aka_value} (rapidfuzz; canonical lookup failed, using AKA value)")
                                canonical_value = aka_value

                            target_col = search_cfg.get("default_field") or strcolumndesc
                            if target_col:
                                justification_value = str(aka_value)
                                if str(canonical_value) != str(aka_value):
                                    justification_value = f"{aka_value} ({canonical_value})"
                                    final_message = f"Entity resolution: {placeholder} -> {canonical_value} (SQL canonical), {aka_value} ({canonical_value}) (justification AKA + canonical) (rapidfuzz, source table: {strtablename})"
                                else:
                                    final_message = f"Entity resolution: {placeholder} -> {canonical_value} (SQL canonical and justification) (rapidfuzz, source table: {strtablename})"
                                planned.resolve_with(
                                    _substitute_canonical(placeholder, target_col, canonical_value, justification_value),
                                    final_message=final_message,
                                )
                                resolved = True
                                break
                            continue

                        if _plan_entity_row_substitution(
                            cursor=cursor,
                            planned=planned,
                            cfg=search_cfg,
                            docid=docid,
                            doclang="*",
                            message=f"Entity resolution: {{placeholder}} -> {{resolved}} (rapidfuzz, source table: {strtablename})",
                        ):
                            resolved = True
                            break
                        continue

                    if search_mode == "lexicon":
                        # FASTAPI-TEXT2SQL-360: in-memory index of every title form (EN, FR,
                        # original), exact / prefix / fuzzy, ranked year then votes. A miss, or a
                        # lexicon not built yet, falls through to the next strategy (ChromaDB
                        # for titles and collections), and that fallback is logged. Companies and
                        # networks have no next strategy since 2026-11-07: a miss leaves them unresolved.
                        if LEXICON_CONNECTION_FACTORY is not None:
                            lex = title_lexicon.ensure(
                                LEXICON_CONNECTION_FACTORY, search_cfg,
                                float(search_cfg.get("lexicon_refresh_hours") or 24))
                        else:
                            lex = title_lexicon.get(search_cfg)
                        if lex is None:
                            planned.note(f"Entity resolution: {placeholder} lexicon for {search_cfg.get('strtablename')} not built yet; falling through to the next strategy")
                            _lexicon_missed = True
                            continue
                        _year_ctx = _extract_year_context(entity_extraction, placeholder)
                        _min = search_cfg.get("min_fuzz_ratio")
                        # Second tier (Wikidata labels and aliases, read like
                        # T_WC_T2S_PERSON_ALSO_KNOWN_AS after T_WC_T2S_PERSON): named in the logs.
                        _tier = (search_cfg.get("lexicon_aliases") or {}).get("table")
                        _tier_txt = f" via {_tier}" if _tier else ""
                        try:
                            # FASTAPI-TEXT2SQL-374: "lexicon_stages" (["exact"] for awards)
                            # restricts the search to the listed stages; absent, all of them run.
                            # FASTAPI-TEXT2SQL-446: "lexicon_fuzzy_min_chars" keeps a short mention
                            # out of the fuzzy stage, where one changed letter of four still scores
                            # 75 ("Bond" became "Boon Collection" at the floor of 73.5).
                            # FASTAPI-TEXT2SQL-450: "lexicon_brands" maps a brand word alone
                            # ("disney") to the studio it means (title_lexicon._brand).
                            lres = lex.lookup(raw_value, _year_ctx, float(_min) if _min is not None else 85.85,
                                              search_cfg.get("lexicon_stages"),
                                              int(search_cfg.get("lexicon_fuzzy_min_chars") or 0),
                                              search_cfg.get("lexicon_brands"))
                        except Exception as _exc:
                            planned.note(f"Entity resolution: {placeholder} lexicon search raised {type(_exc).__name__}: {_exc}; falling through")
                            _lexicon_missed = True
                            continue
                        _lm = lres.get("matches") or []
                        match_scores.append({
                            "placeholder": placeholder,
                            "search_mode": "lexicon",
                            "collection": search_cfg.get("collection"),
                            "table": search_cfg.get("strtablename"),
                            "sought": raw_value,
                            "candidate": lres.get("form") or "",
                            "candidate_id": (f"{_lm[0][0]}_{_lm[0][1]}" if _lm else ""),
                            "distance": None,
                            "fuzz_ratio": round(float(lres.get("score") or 0.0), 1),
                            "exact_match": lres.get("stage") in ("exact", "brand"),
                            "lexicon_stage": lres.get("stage"),
                            "lexicon_tier": _tier or "tmdb",
                            "lexicon_candidates": lres.get("n_candidates", 0),
                            "year_context": _year_ctx,
                            "year_rejected": lres.get("year_rejected") or [],
                            "rejected": not _lm,
                            "min_fuzz_ratio": _min,
                        })
                        if not _lm:
                            _yrej = lres.get("year_rejected") or []
                            _yrej_txt = ("; " + ", ".join(f"{r['stage']} hit id={r['id']} (year {r['year']})" for r in _yrej)
                                         + f" rejected: year {_year_ctx} extracted (FASTAPI-TEXT2SQL-363)") if _yrej else ""
                            planned.note(f"Entity resolution: {placeholder} lexicon miss for '{raw_value}' in {search_cfg.get('strtablename')}{_tier_txt}{_yrej_txt}; falling through to the next strategy")
                            _lexicon_missed = True
                            continue
                        _docid, _col = _lm[0][0], _lm[0][1]
                        _doclang = next((k for k, v in (search_cfg.get("languages") or {}).items() if v == _col), "*")
                        _others = ", ".join(f"{m[0]}({m[2] or '?'})" for m in _lm[1:4])
                        if _plan_entity_row_substitution(
                            cursor=cursor,
                            planned=planned,
                            cfg=search_cfg,
                            docid=_docid,
                            doclang=_doclang,
                            message=(f"Entity resolution: {{placeholder}} -> {{resolved}} (lexicon{_tier_txt} {lres.get('stage')}, "
                                     f"id={_docid}, column={_col}, year={_year_ctx or '-'}, "
                                     f"{lres.get('n_candidates', 0)} candidate(s){'; next: ' + _others if _others else ''})"),
                        ):
                            resolved = True
                            break
                        _lexicon_missed = True
                        continue

                    if search_mode != "embeddings":
                        planned.note(f"Entity resolution: {placeholder} skipped a strategy declaring an unknown search_mode '{search_mode}'; check entity_resolution.json")
                        continue

                    # The alias named the entity: a nearest neighbour in ChromaDB would only be
                    # another spelling of it ("Osgar", "Ophir" for "Oscar"), so none is accepted.
                    if _rewritten_from is not None:
                        planned.note(f"Entity resolution: {placeholder} '{_rewritten_from}' is a known alias; "
                                     f"no embeddings neighbour accepted for '{raw_value}'")
                        continue

                    collection_name = search_cfg.get("collection")
                    if collection_name in _TITLE_FALLBACK_COLLECTIONS and not TITLE_EMBEDDINGS_FALLBACK:
                        planned.note(f"Entity resolution: {placeholder} skipped the ChromaDB fallback on '{collection_name}' "
                                     f"(TITLE_EMBEDDINGS_FALLBACK off, FASTAPI-TEXT2SQL-360 step 3)")
                        continue
                    current_collection = chromadb_collections_by_name.get(collection_name)
                    if current_collection is None:
                        planned.note(f"Entity resolution: {placeholder} skipped the embeddings strategy: ChromaDB collection '{collection_name}' is not loaded")
                        continue

                    # Hybrid (voie B): when this entity carries year metadata and a
                    # sibling year is present (Release_year for a movie, First_air_year
                    # for a series), tighten the shortlist with a
                    # ChromaDB metadata filter. Falls back to an unfiltered search if
                    # the filter yields nothing (e.g. before the year backfill has run,
                    # or for movies whose RELEASE_YEAR is NULL) so behaviour never regresses.
                    results = None
                    if search_cfg.get("year_metadata_filter"):
                        _year_ctx = _extract_year_context(entity_extraction, placeholder)
                        if _year_ctx is not None:
                            try:
                                with logs.chroma_call():  # FASTAPI-TEXT2SQL-338
                                    _filtered = current_collection.query(
                                        query_texts=[raw_value],
                                        n_results=10,
                                        # FASTAPI-TEXT2SQL-245: two bounds on one field MUST be
                                        # wrapped in $and. ChromaDB refuses a single operator dict
                                        # carrying both ("Expected operator expression to have exactly
                                        # one operator"), so until 2026-09-15 this filter raised on
                                        # every dated question and the search silently ran unfiltered.
                                        where={"$and": [
                                            {"year": {"$gte": _year_ctx - 1}},
                                            {"year": {"$lte": _year_ctx + 1}},
                                        ]},
                                    )
                                if (_filtered.get("documents", [[]]) or [[]])[0] or []:
                                    results = _filtered
                            except Exception as _exc:
                                planned.note(f"Entity resolution: {placeholder} year-filtered search raised {type(_exc).__name__}: {_exc}; falling back to the unfiltered search")
                                results = None
                    if results is None:
                        with logs.chroma_call():  # FASTAPI-TEXT2SQL-338
                            results = current_collection.query(query_texts=[raw_value], n_results=10)
                    documents = (results.get("documents", [[]]) or [[]])[0] or []
                    ids = (results.get("ids", [[]]) or [[]])[0] or []
                    distances = (results.get("distances", [[]]) or [[]])[0] or []
                    if not documents or not ids:
                        planned.note(f"Entity resolution: {placeholder} -> ChromaDB collection '{collection_name}' returned no candidate for '{raw_value}'; falling through to the next strategy")
                        continue

                    matched_result_position = 0
                    found_match = False
                    # FASTAPI-TEXT2SQL-228. Ce que le rerang a compare, garde pour la trace.
                    # Initialise ici et pas dans la branche qui le remplit : la trace se lit
                    # apres, et une liste absente y ferait une NameError, exactement le defaut
                    # de 2026-08-29 ou une variable deplacee avait laisse son lecteur derriere.
                    _rerank_scores = []
                    _rerank_cut = False
                    try:
                        target_value_norm = raw_value.strip().lower()
                    except Exception as _exc:
                        planned.note(f"Entity resolution: {placeholder} could not normalise the sought value ({type(_exc).__name__}: {_exc}); exact-match pass disabled")
                        target_value_norm = ""

                    for i, document in enumerate(documents):
                        if isinstance(document, str) and document.strip().lower() == target_value_norm:
                            matched_result_position = i
                            found_match = True
                            break
                    if not found_match and target_value_norm:
                        # Typo-tolerant rerank of the shortlist (voie B): pick the
                        # candidate whose title is lexically closest to the typed value
                        # (e.g. "le bonnheur" -> "Le Bonheur"). Falls back to the
                        # embedding top-1 if nothing scores.
                        # FASTAPI-TEXT2SQL-224: coupe au meme separateur que le garde. Ce rerang
                        # est une comparaison LEXICALE, et l'argument de -206 vaut ici mot pour
                        # mot : la description a sa place dans l'espace vectoriel et rien a faire
                        # dans une mesure d'edition. Mesure du 2026-08-29 sur « flamenco trilogy »,
                        # le document indexe etant « The Flamenco Trilogy: One of Spanish cinema's
                        # great auteurs... » : sur le document entier il note 90, a egalite avec
                        # « Carlos Saura's Flamenco trilogy », donc le premier rencontre gagnait ;
                        # sur le nom seul il note 95 et gagne. Sans separateur declare, rien ne
                        # change, la coupe etant opt-in par entite.
                        _rerank_sep = search_cfg.get("document_name_separator")
                        best_score = -1.0
                        for i, document in enumerate(documents):
                            if not isinstance(document, str):
                                planned.note(f"Entity resolution: {placeholder} rerank skipped rank {i + 1}: the ChromaDB document is not text")
                                continue
                            _doc_cmp = document.strip().lower()
                            if _rerank_sep and _rerank_sep in _doc_cmp:
                                _doc_cmp = _doc_cmp.split(_rerank_sep, 1)[0].strip()
                                _rerank_cut = True
                            score = fuzz.WRatio(target_value_norm, _doc_cmp)
                            _rerank_scores.append((i, _doc_cmp, float(score)))
                            if score > best_score:
                                best_score = score
                                matched_result_position = i

                    # FASTAPI-TEXT2SQL-228. Dire COMMENT le candidat a ete choisi, pas seulement
                    # lequel. Trois etages decident sur cette voie, la correspondance exacte, le
                    # rerang lexical et le garde, et jusqu'ici seul le dernier parlait. Le cas
                    # « flamenco trilogy » du 2026-08-29 a ete repare par le DEUXIEME, invisible :
                    # la trace montrait la bonne reponse sans montrer qui l'avait choisie, ce qui
                    # rend un correctif indistinguable d'un autre au moment de lire un journal.
                    def _doc_short(_t, _n=48):
                        _t = str(_t or "")
                        return _t if len(_t) <= _n else _t[: _n - 1] + "…"

                    if found_match:
                        planned.note(
                            f"Entity resolution: {placeholder} -> embeddings shortlist of "
                            f"{len(documents)} candidates, exact document match at rank "
                            f"{matched_result_position + 1} "
                            f"('{_doc_short(documents[matched_result_position])}'); gate skipped"
                        )
                    elif _rerank_scores:
                        _ranked = sorted(_rerank_scores, key=lambda t: (-t[2], t[0]))
                        _win = next((t for t in _rerank_scores if t[0] == matched_result_position), None)
                        _runner = next((t for t in _ranked if t[0] != matched_result_position), None)
                        _msg = (
                            f"Entity resolution: {placeholder} -> embeddings returned "
                            f"{len(documents)} candidates ordered by vector distance; lexical "
                            f"rerank picked rank {matched_result_position + 1} "
                            f"'{_doc_short(_win[1]) if _win else ''}' (WRatio={_win[2]:.0f})"
                            if _win else
                            f"Entity resolution: {placeholder} -> embeddings returned "
                            f"{len(documents)} candidates"
                        )
                        if _runner and _win:
                            _msg += (
                                f", ahead of rank {_runner[0] + 1} '{_doc_short(_runner[1])}' "
                                f"(WRatio={_runner[2]:.0f})"
                            )
                        if _rerank_cut:
                            # Sans cette mention, un document coupe et un document court se
                            # ressemblent dans le journal, alors que la coupe est justement ce
                            # qui a change le classement le 2026-08-29.
                            _msg += (
                                f"; documents cut at '{search_cfg.get('document_name_separator')}' "
                                f"before scoring"
                            )
                        planned.note(_msg)

                    # Confidence gate (FASTAPI-TEXT2SQL-062): when the chosen
                    # candidate is not an exact normalized match, optionally reject
                    # it so a degraded / near-miss shortlist yields "unresolved"
                    # (safe) rather than a confidently wrong entity. Opt-in per
                    # strategy via `max_distance` and/or `min_fuzz_ratio`; an exact
                    # match always passes. `fuzz.ratio` (edit distance) is used, not
                    # WRatio, because titles sharing a common suffix (e.g.
                    # "... Collection") inflate WRatio's token_set component and let
                    # unrelated entries through (observed: "Mad Max collection" ->
                    # "Max und die Wilde 7 Collection", WRatio=85 but ratio=62).
                    max_distance = search_cfg.get("max_distance")
                    min_fuzz_ratio = _embedding_min_fuzz_ratio(search_cfg)
                    # Measured unconditionally now, where it used to be computed only when a
                    # threshold was configured. Without a threshold there was no gate, so no
                    # reason to score; but that is exactly why no distribution existed to set
                    # one from. The gate below keeps its former semantics to the letter: with
                    # both thresholds absent, distance_ok and ratio_ok stay True and nothing is
                    # ever rejected, as before.
                    # Lu une seule fois, au niveau exterieur, parce que DEUX endroits en ont
                    # besoin : la closure ci-dessous pour scorer, et `match_scores` plus bas pour
                    # tracer `stopwords_applied`. Le refactor de -224 l'avait deplace dans la
                    # closure sous le nom `_stop` en laissant la trace pointer sur l'ancien nom,
                    # d'ou une NameError sur toute resolution par embeddings, donc un 500 sur
                    # chaque question atteignant cette branche. Une seule source, deux lecteurs.
                    _score_stopwords = search_cfg.get("score_stopwords")

                    # FASTAPI-TEXT2SQL-224. Scoring moved into a function because it is now
                    # applied to more than one candidate. Same computation as before, to the
                    # letter; only the number of candidates it is called on changes.
                    def _score_candidate(pos, normalizers=None):
                        _doc = documents[pos] if pos < len(documents) else ""
                        _doc_norm = _doc.strip().lower() if isinstance(_doc, str) else ""
                        # Certaines collections indexent "nom<sep>description", ce qui aide beaucoup
                        # la recherche semantique et ruine la comparaison lexicale : mesure du
                        # 2026-08-25, "Blaxploitation" contre "Blaxploitation: Here is the list of..."
                        # note 2,3 alors que c'est une correspondance PARFAITE. La description a sa
                        # place dans l'espace vectoriel et rien a faire dans un ratio d'edition.
                        # Declare par entite, jamais globalement : un nom peut legitimement contenir
                        # le separateur ("Star Trek: The Next Generation"), et decouper a l'aveugle le
                        # tronquerait. Le nom nu sert AUSSI de candidat rapporte, pour que le banc et
                        # les journaux montrent ce qui a reellement ete compare.
                        _sep = search_cfg.get("document_name_separator")
                        _doc_shown = _doc
                        if _sep and _doc_norm and _sep in _doc_norm:
                            _doc_norm = _doc_norm.split(_sep, 1)[0].strip()
                            if isinstance(_doc_shown, str) and _sep in _doc_shown:
                                _doc_shown = _doc_shown.split(_sep, 1)[0].strip()
                        _dist = None
                        if pos < len(distances):
                            try:
                                _dist = float(distances[pos])
                            except (TypeError, ValueError) as _exc:
                                planned.note(f"Entity resolution: {placeholder} unreadable ChromaDB distance at rank {pos + 1} ({type(_exc).__name__}); scored without it")
                                _dist = None
                        # Neutralize the entity's own descriptor words on BOTH sides before scoring
                        # (FASTAPI-TEXT2SQL-206). A word shared by the sought value and the candidate
                        # inflates the similarity without carrying any identifying signal: measured
                        # 2026-08-24, "wagonlit collection" against "life collection" scores 76.5 and
                        # cleared the threshold of 72, where "wagonlit" against "life" scores 33.3.
                        # Moving from WRatio to fuzz.ratio had already been tried against this family
                        # of defect and was not enough: the descriptor survives the change of metric,
                        # only removing it works. Per-entity list, since what is generic for a
                        # collection is identifying for an award ("Academy Award for Best Picture"
                        # minus "award" and "best" is not the same name any more).
                        _stop = _score_stopwords
                        _sought_s, _cand_s = target_value_norm, _doc_norm
                        if _stop:
                            try:
                                _sought_s = rapidfuzz_query.strip_franchise_words(target_value_norm, _stop)
                                _cand_s = rapidfuzz_query.strip_franchise_words(_doc_norm, _stop)
                            except Exception as _exc:
                                planned.note(f"Entity resolution: {placeholder} descriptor neutralisation failed at rank {pos + 1} ({type(_exc).__name__}: {_exc}); scored on the raw strings, which INFLATES a shared descriptor")
                                _sought_s, _cand_s = target_value_norm, _doc_norm
                        # FASTAPI-TEXT2SQL-309. Only the second pass passes normalisers, so the
                        # first pass computes exactly what it computed before, to the letter.
                        if normalizers:
                            _sought_s = rapidfuzz_query.apply_rescue_normalizers(_sought_s, normalizers)
                            _cand_s = rapidfuzz_query.apply_rescue_normalizers(_cand_s, normalizers)
                        _ratio = fuzz.ratio(_sought_s, _cand_s) if _cand_s else 0.0
                        # Kept for calibration: what the score would have been without stripping, so
                        # the bench can weigh the two and the effect stays auditable.
                        _ratio_raw = fuzz.ratio(target_value_norm, _doc_norm) if _doc_norm else 0.0
                        _dist_ok = (max_distance is None) or (_dist is None) or (_dist <= max_distance)
                        _ratio_ok = (min_fuzz_ratio is None) or (_ratio >= min_fuzz_ratio)
                        return {
                            "pos": pos, "doc": _doc_shown, "doc_norm": _doc_norm, "distance": _dist,
                            "ratio": _ratio, "ratio_raw": _ratio_raw,
                            "passes": bool(_dist_ok and _ratio_ok),
                        }

                    _top = _score_candidate(matched_result_position)
                    _chosen = _top
                    _rescued_rank = None
                    if not found_match and not _top["passes"]:
                        # FASTAPI-TEXT2SQL-224. The gate used to read the first candidate and give
                        # up. Measured 2026-08-28 on "Movies in the flamenco trilogy": the vector
                        # search ranked "Carlos Saura's Flamenco trilogy" first (d=0.360, ratio 52,
                        # refused) and "The Flamenco Trilogy" second (d=0.516, ratio 80), which
                        # would have passed the same threshold of 72. The right answer was in the
                        # shortlist, one row down, and nobody looked.
                        #
                        # Walking the rest of the shortlist cannot loosen anything: every candidate
                        # is judged by the SAME thresholds, so this only turns rejections into
                        # acceptances that the gate itself approves. What changes is how many
                        # candidates the gate is allowed to see, not what it accepts.
                        for _pos in range(len(documents)):
                            if _pos == matched_result_position:
                                continue
                            _try = _score_candidate(_pos)
                            if _try["passes"]:
                                _chosen, _rescued_rank = _try, _pos
                                matched_result_position = _pos
                                break

                    # FASTAPI-TEXT2SQL-309. Typographic rescue: a SECOND pass over the same
                    # shortlist, reached only when the gate has refused every candidate, so a value
                    # that resolves today never gets here and no current answer can change. Same
                    # thresholds; only the strings compared are normalised (apostrophe forms and the
                    # spaces around them), on both sides. Measured on eval 475: "Bell' Antonio"
                    # against the rank-1 "Il bell'Antonio" scored 85.7 for a threshold of 85.85, and
                    # 88.9 once the space typed after the elision is removed. What is written into
                    # the SQL stays the stored document, never the normalised form. Every candidate
                    # is scored; the best passing score wins, ties going to the walk order (rerank
                    # pick first, then rank order, like the shortlist walk above).
                    _rescue_norms = search_cfg.get("rescue_normalizations") or []
                    _rescue_first_pass = None
                    if not found_match and not _chosen["passes"] and _rescue_norms:
                        _order = [matched_result_position] + [
                            _p for _p in range(len(documents)) if _p != matched_result_position
                        ]
                        # The BEST normalised score wins, not the first passing candidate; a tie
                        # keeps the walk order. Measured by eval-309 on 2026-10-04: "Prete a tout"
                        # (accents dropped) took "Prêt à tout" at rank order, 95.7, while "Prête à
                        # tout", further down, scored 100. Normalising brings near-homonyms closer
                        # together, so the walk must compare them instead of stopping at the first.
                        _best = None
                        for _pos in _order:
                            _try = _score_candidate(_pos, _rescue_norms)
                            if _try["passes"] and (_best is None or _try["ratio"] > _best["ratio"]):
                                _best = _try
                        if _best is not None:
                            # The first-pass score of the same candidate, kept for the trace:
                            # the gap between the two IS the effect of the normalisation.
                            _rescue_first_pass = _score_candidate(_best["pos"])
                            _chosen = _best
                            matched_result_position = _best["pos"]

                    chosen_doc = _chosen["doc"]
                    chosen_distance = _chosen["distance"]
                    chosen_ratio = _chosen["ratio"]
                    chosen_ratio_raw = _chosen["ratio_raw"]
                    distance_ok = (max_distance is None) or (chosen_distance is None) or (chosen_distance <= max_distance)
                    ratio_ok = (min_fuzz_ratio is None) or (chosen_ratio >= min_fuzz_ratio)
                    rejected = (not found_match) and not (distance_ok and ratio_ok)
                    match_scores.append({
                        "placeholder": placeholder,
                        "search_mode": "embeddings",
                        "collection": collection_name,
                        "table": search_cfg.get("strtablename"),
                        "sought": raw_value,
                        "candidate": chosen_doc if isinstance(chosen_doc, str) else "",
                        # FASTAPI-TEXT2SQL-309: the ChromaDB id of that candidate
                        # (`movieid_76157_it`), so an evaluation can say right or wrong by
                        # identifier instead of comparing titles, which homonyms defeat.
                        "candidate_id": (
                            str(ids[matched_result_position]) if matched_result_position < len(ids) else None
                        ),
                        "distance": chosen_distance,
                        "fuzz_ratio": round(float(chosen_ratio), 1),
                        "fuzz_ratio_raw": round(float(chosen_ratio_raw), 1),
                        "stopwords_applied": bool(_score_stopwords),
                        "exact_match": bool(found_match),
                        "rejected": bool(rejected),
                        "max_distance": max_distance,
                        "min_fuzz_ratio": min_fuzz_ratio,
                        # FASTAPI-TEXT2SQL-224: rank at which the accepted candidate was found,
                        # None when it was the first. The bench needs it to answer the only
                        # question that matters here, how often the right answer was NOT first.
                        "rescued_rank": _rescued_rank,
                        # FASTAPI-TEXT2SQL-309: the normalisers that made the accepted candidate
                        # pass, empty when the first pass decided. With `fuzz_ratio_first_pass`, the
                        # score the same candidate had without them, so bench and logs can count
                        # the rescues and audit each one.
                        "rescue_normalizations": list(_rescue_norms) if _rescue_first_pass else [],
                        "fuzz_ratio_first_pass": (
                            round(float(_rescue_first_pass["ratio"]), 1) if _rescue_first_pass else None
                        ),
                    })

                    if _rescue_first_pass is not None:
                        planned.note(
                            f"Entity resolution: {placeholder} -> every candidate refused by the gate; "
                            f"typographic rescue ({', '.join(_rescue_norms)}) accepted rank "
                            f"{matched_result_position + 1} '{_doc_short(chosen_doc)}' "
                            f"(fuzz_ratio={chosen_ratio:.1f} after normalisation, "
                            f"{_rescue_first_pass['ratio']:.1f} before, min_fuzz_ratio={min_fuzz_ratio}, "
                            f"distance={chosen_distance})"
                        )

                    if _rescued_rank is not None:
                        planned.note(
                            f"Entity resolution: {placeholder} -> top embeddings candidate refused, "
                            f"accepted '{chosen_doc}' found at rank {_rescued_rank + 1} of the shortlist "
                            f"(distance={chosen_distance}, fuzz_ratio={chosen_ratio:.0f}, "
                            f"min_fuzz_ratio={min_fuzz_ratio})"
                        )

                    # FASTAPI-TEXT2SQL-228. L'acceptation etait muette sur ses chiffres, et c'est
                    # l'asymetrie qui coute : un refus disait pourquoi, une acceptation ne disait
                    # rien. Or la question « de combien est-on passe » se pose autant dans un cas
                    # que dans l'autre, et c'est elle qui permet de regler un seuil sans deviner.
                    if _rescued_rank is None and _rescue_first_pass is None and not rejected and not found_match:
                        _bits = [f"fuzz_ratio={chosen_ratio:.0f}"]
                        if min_fuzz_ratio is not None:
                            _bits.append(f"min={min_fuzz_ratio}")
                        if chosen_distance is not None:
                            _bits.append(f"distance={chosen_distance:.3f}")
                        if max_distance is not None:
                            _bits.append(f"max_distance={max_distance}")
                        if _score_stopwords:
                            # Le score brut vaut d'etre montre a cote du score retenu : l'ecart
                            # entre les deux EST l'effet du retrait des descripteurs, mesurable
                            # au lieu d'etre suppose.
                            _bits.append(f"before_stopwords={chosen_ratio_raw:.0f}")
                        planned.note(
                            f"Entity resolution: {placeholder} -> gate accepted rank "
                            f"{matched_result_position + 1} '{_doc_short(chosen_doc)}' "
                            f"({', '.join(_bits)})"
                        )

                    if rejected:
                        shortlist_parts = []
                        for j in range(min(len(ids), 5)):
                            dtxt = ""
                            if j < len(distances):
                                try:
                                    dtxt = f" d={float(distances[j]):.3f}"
                                except (TypeError, ValueError):
                                    dtxt = ""
                            # FASTAPI-TEXT2SQL-224: the TEXT that was compared, not only its id.
                            # The shortlist listed ids and distances, so a rejection could not be
                            # re-derived from the trace: reading it required guessing what the
                            # collection had indexed. On 2026-08-29 that guess was wrong, the
                            # documents turned out not to be the bare names, and a whole diagnosis
                            # rested on it. An id says which row, the document says what the gate
                            # actually scored, and only the second explains a refusal.
                            _dj = documents[j] if j < len(documents) else ""
                            _dj = _dj.strip() if isinstance(_dj, str) else ""
                            if len(_dj) > 60:
                                _dj = _dj[:57] + "..."
                            shortlist_parts.append(f"{ids[j]}{dtxt} '{_dj}'")
                        planned.note(
                            f"Entity resolution: {placeholder} -> rejected best embeddings candidate "
                            f"'{chosen_doc}' (distance={chosen_distance}, fuzz_ratio={chosen_ratio:.0f}) "
                            f"below confidence threshold (max_distance={max_distance}, min_fuzz_ratio={min_fuzz_ratio}); "
                            f"shortlist: {', '.join(shortlist_parts)}"
                        )
                        continue

                    # The guard of the RapidFuzz branch, carried over (FASTAPI-TEXT2SQL-453). A
                    # strategy that declares `no_fuzzy_when_value_in` refuses to CORRECT a value
                    # the base already holds as typed: "Anna" is the credited name of thousands of
                    # roles, and the character "Hanna" scores 88.9 against it, above the gate of
                    # 88. The RapidFuzz strategy refuses that correction and falls through, so
                    # without this test the embeddings strategy after it (t2scharacters, switched
                    # on 2026-12-19) would make it anyway. Only the same name passes untested: an
                    # exact document, or a name equal once spaces, punctuation and accents are
                    # folded ("Cleopatre" must still reach "Cléopâtre"). If the test cannot run,
                    # the correction is refused: the raw value is what the question said.
                    _known_sources = search_cfg.get("no_fuzzy_when_value_in")
                    if _known_sources and not found_match:
                        _sought_key = rapidfuzz_query.to_key_unaccented(raw_value) if isinstance(raw_value, str) else ""
                        _chosen_key = rapidfuzz_query.to_key_unaccented(chosen_doc) if isinstance(chosen_doc, str) else ""
                        if not _sought_key or _sought_key != _chosen_key:
                            try:
                                _known_table = _known_spelling_table(cursor, _known_sources, raw_value)
                            except Exception as _exc:
                                planned.note(f"Entity resolution: {placeholder} could not check whether '{raw_value}' exists as typed ({type(_exc).__name__}: {_exc}); the embeddings match '{chosen_doc}' is refused")
                                _known_table = "(check failed)"
                            if _known_table:
                                if match_scores and match_scores[-1].get("search_mode") == "embeddings":
                                    match_scores[-1]["rejected"] = True
                                    match_scores[-1]["blocked_by_known_value"] = _known_table
                                planned.note(
                                    f"Entity resolution: {placeholder} -> embeddings match '{chosen_doc}' "
                                    f"(fuzz_ratio={chosen_ratio:.0f}) refused: '{raw_value}' exists as typed "
                                    f"in {_known_table}, so it is a name and not a misspelling"
                                )
                                continue

                    first_record_id = ids[matched_result_position]
                    parts = str(first_record_id).split("_")
                    docid = parts[1] if len(parts) > 1 else None
                    doclang = parts[2] if len(parts) > 2 else "*"
                    if docid is None:
                        continue

                    if _plan_entity_row_substitution(
                        cursor=cursor,
                        planned=planned,
                        cfg=search_cfg,
                        docid=docid,
                        doclang=doclang,
                        message=(f"Entity resolution: {{placeholder}} -> {{resolved}} (lang={doclang})"
                                 # FASTAPI-TEXT2SQL-360: the trial counts what only ChromaDB found.
                                 + (" (embeddings fallback after a lexicon miss)" if _lexicon_missed else "")),
                    ):
                        if _lexicon_missed:
                            for _ms in reversed(match_scores):
                                if _ms.get("placeholder") == placeholder and _ms.get("search_mode") == "embeddings":
                                    _ms["after_lexicon_miss"] = True
                                    break
                        resolved = True
                        break

                if resolved:
                    continue

                # An entity whose resolver is expected to miss (`miss_is_generic`, declared by
                # the character names). A character entity exists for the characters Wikidata
                # knows; "a character named Philippe" or "Nurse" has none, and the SQL reads
                # the cast credits spelled as the name beside the entity. So a miss is not a
                # failed resolution: the value is substituted and flagged generic, exactly as
                # when the type had no resolver, and an empty result still opens the retry.
                if cfg.get("miss_is_generic"):
                    planned.note(f"Entity resolution: {placeholder} matched no entity; the name is read as it is spelled")
                    planned.resolve_with(
                        _substitute_plain(placeholder, raw_value_sql, raw_value),
                        final_message=f"Entity resolution: {placeholder} -> {raw_value} (generic)",
                        require_present=True,
                        is_generic=True,
                    )
                    continue

                # FASTAPI-TEXT2SQL-226. Only reached when a resolver WAS configured for this
                # key and every one of its strategies failed; an unconfigured key takes the
                # 'generic' path above and never lands here. So the target really is a
                # canonical name column, and a value with no Latin letter cannot match it.
                _unmatchable = is_unmatchable_against_canonical(raw_value)
                planned.resolve_with(
                    _substitute_plain(placeholder, raw_value_sql, raw_value),
                    final_message=(
                        f"Entity resolution: {placeholder} -> {raw_value} (raw fallback"
                        + (", unmatchable against a canonical Latin name column)" if _unmatchable else ")")
                    ),
                    require_present=True,
                    is_raw_fallback=True,
                    is_unmatchable_raw_fallback=_unmatchable,
                )

    return {
        "entities": planned_entities,
        "planning_time": time.time() - planning_start_time,
        "match_scores": match_scores,
    }


def apply_entity_resolutions(
    *,
    plan: dict,
    sql_query,
    justification,
    answer="",
    position_counter: int,
    text_message_cls,
    messages: list,
) -> dict[str, Any]:
    """Apply a resolution plan to the SQL, the justification and the answer.

    The cheap half of entity resolution: string substitution plus the diagnostics
    recorded while planning. Microseconds of work, which is why the expensive half
    can be started before the SQL even exists (FASTAPI-TEXT2SQL-201).

    Args:
        plan: The dict returned by :func:`plan_entity_resolutions`.
        sql_query: Generated SQL still carrying ``{{Placeholder}}`` tokens.
        justification: Justification text carrying the same tokens.
        answer: Answer template carrying the same tokens.
        position_counter: Next free position in the response ``messages`` array.
        text_message_cls: The ``TextMessage`` model used to append diagnostics.
        messages: The response message list, appended to in place.

    Returns:
        The resolved texts, the advanced ``position_counter``, the message list and
        ``ambiguous_question_for_text2sql`` (1 when placeholders survive in the SQL).
    """
    sql_query = sql_query or ""
    justification = justification or ""
    answer = answer or ""

    def add_message(text: str):
        """Append a positional diagnostic message to the response message list."""
        nonlocal position_counter
        messages.append(text_message_cls(position=position_counter, text=text))
        position_counter += 1

    ambiguous_question_for_text2sql = 0
    raw_fallback_count = 0
    raw_fallback_unmatchable_count = 0
    generic_count = 0

    for planned in (plan or {}).get("entities", []) or []:
        for text in planned.messages:
            add_message(text)

        if planned.substitution is None:
            continue

        if planned.require_present:
            placeholder = planned.placeholder
            if placeholder not in sql_query and placeholder not in justification and placeholder not in answer:
                continue

        sql_query, justification, answer = planned.substitution(sql_query, justification, answer)
        if planned.is_raw_fallback:
            raw_fallback_count += 1
            if planned.is_unmatchable_raw_fallback:
                raw_fallback_unmatchable_count += 1
        if planned.is_generic:
            generic_count += 1
        if planned.final_message:
            add_message(planned.final_message)

    unresolved_placeholders = re.findall(r"{{[^}]+}}", sql_query or "")
    if unresolved_placeholders:
        ambiguous_question_for_text2sql = 1
        unresolved_preview = ", ".join(unresolved_placeholders[:10])
        if len(unresolved_placeholders) > 10:
            unresolved_preview += ", ..."
        add_message(f"Unresolved placeholders remain in SQL after entity resolution: {unresolved_preview}")

    # NOTE: the repeated-descriptor collapse (_collapse_repeated_descriptor) is applied
    # once in main.py at response assembly, so it also covers the exact-question cache-hit
    # path that bypasses this function. Not applied here to avoid a second, redundant pass.
    return {
        "sql_query": sql_query,
        "justification": justification,
        "answer": answer,
        "position_counter": position_counter,
        "messages": messages,
        "ambiguous_question_for_text2sql": ambiguous_question_for_text2sql,
        # How many entities ended up with their raw words substituted because no configured
        # strategy matched. A non-zero count means the empty result that may follow is a
        # resolution failure, not a fact about the data (FASTAPI-TEXT2SQL-156).
        "raw_fallback_count": raw_fallback_count,
        # Of those, how many carry no Latin letter at all, so the equality they produce
        # against a canonical name column is a guaranteed empty round trip
        # (FASTAPI-TEXT2SQL-226).
        "raw_fallback_unmatchable_count": raw_fallback_unmatchable_count,
        # How many entities were substituted raw without a failed resolution ("generic": a type
        # with no resolver, or a character name with no character entity). Their value was
        # never checked against the base, so an empty result may mean the value was not
        # literal, not that the data has no answer (FASTAPI-TEXT2SQL-371 step 4).
        "generic_count": generic_count,
    }


def resolve_entities(
    *,
    connection,
    entity_extraction,
    sql_query,
    justification,
    answer="",
    position_counter: int,
    text_message_cls,
    messages: list,
    chromadb_collections_by_name: dict,
) -> dict[str, Any]:
    """Resolve extracted entities into concrete SQL, justification and answer substitutions.

    Sequential form: plan, then apply, back to back. Callers able to overlap the
    planning with another call (the text-to-SQL step) use the two halves directly.
    """
    plan = plan_entity_resolutions(
        connection=connection,
        entity_extraction=entity_extraction,
        chromadb_collections_by_name=chromadb_collections_by_name,
    )
    return apply_entity_resolutions(
        plan=plan,
        sql_query=sql_query,
        justification=justification,
        answer=answer,
        position_counter=position_counter,
        text_message_cls=text_message_cls,
        messages=messages,
    )


# ---- Co-constrained title rescue (FASTAPI-TEXT2SQL-369) ----------------------------------
#
# "Film Raid avec Dany Boon": every placeholder resolves, each one ALONE. "Raid" lands on the
# exact homonym 503838 (17 exact or near candidates), Dany Boon on his person row, and the
# conjunction is empty because the film meant is "RAID Dingue" (382597), a title the user only
# gave in part. The 0-rows gate then read "every placeholder resolved" as "the empty result is
# true". The rescue below runs on that empty page 1, before the gate: it takes the persons the
# question names, reads the works they are ALL credited on (tens to a few hundred titles, not
# the whole catalogue), and scores the title the user gave against every title form of those
# works. On a pool that small a partial title is enough, which is why the bar here is lower
# than the 85.85 / 87.85 gates of the global lexicon: the person already did most of the
# disambiguation. Measured pools (doc/sql/check-369-partial-title-person-20261108.txt): 41
# credits for Samy Naceri, 88 for Dany Boon, 275 for Gerard Depardieu. Zero LLM call.

# Target table of the placeholder -> FROM clause reaching it from a person credit row `c`,
# with the target aliased `t`. Collections are reached through the films they hold: "Film
# Astérix avec Dany Boon" is read as Collection_name1 = "Astérix" (FR on every call, EN on one
# call in three, 2026-11-08 logs), the collection lexicon then picks the Animation collection
# by prefix out of two, and only the Live Action one holds a Dany Boon film.
_CO_CONSTRAINT_FROM = {
    "T_WC_T2S_MOVIE": "`T_WC_T2S_PERSON_MOVIE` c JOIN `T_WC_T2S_MOVIE` t ON t.`ID_MOVIE` = c.`ID_MOVIE`",
    "T_WC_T2S_SERIE": "`T_WC_T2S_PERSON_SERIE` c JOIN `T_WC_T2S_SERIE` t ON t.`ID_SERIE` = c.`ID_SERIE`",
    "T_WC_T2S_COLLECTION": ("`T_WC_T2S_PERSON_MOVIE` c "
                            "JOIN `T_WC_T2S_MOVIE_COLLECTION` mc ON mc.`ID_MOVIE` = c.`ID_MOVIE` "
                            "JOIN `T_WC_T2S_COLLECTION` t ON t.`ID_T2S_COLLECTION` = mc.`ID_T2S_COLLECTION`"),
}
# token_set_ratio on folded forms: a title whose words are all in the work's title scores 100.
CO_CONSTRAINT_MIN_SCORE = 80.0
# Works within this many points of the best score are kept together (a saga: "Rings" with
# Viggo Mortensen is the three Lord of the Rings films, all at 100).
CO_CONSTRAINT_TIE_MARGIN = 0.5
CO_CONSTRAINT_MAX_WINNERS = 12
_CO_TOKEN_RE = re.compile(r"[^0-9a-z]+")


def fold_title_for_co_constraint(value) -> str:
    """Lowercase, strip accents, turn every non-alphanumeric run into one space."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return _CO_TOKEN_RE.sub(" ", text).strip()


def score_partial_title(sought, form) -> float:
    """Score how well a (possibly partial) title the user gave fits one title form of a work.

    ``token_set_ratio`` gives 100 when every word of ``sought`` is a word of ``form`` ("raid" in
    "raid dingue", "ch tis" in "bienvenue chez les ch tis"). A word given as the start of a
    longer word ("intouch" for "intouchables", at least four letters) counts as that word.
    """
    a = fold_title_for_co_constraint(sought)
    b = fold_title_for_co_constraint(form)
    if not a or not b:
        return 0.0
    score = float(fuzz.token_set_ratio(a, b))
    if score < 100.0:
        form_words = b.split()
        sought_words = a.split()
        if sought_words and all(
            any(fw == sw or (len(sw) >= 4 and fw.startswith(sw)) for fw in form_words)
            for sw in sought_words
        ):
            score = max(score, 95.0)
    return score


def _co_constraint_literal(planned, column: str):
    """Return the SQL value a resolved placeholder substitutes for ``column``, or None."""
    if planned is None or planned.substitution is None or planned.is_raw_fallback:
        return None
    probe = f"{column} = '{planned.placeholder}'"
    try:
        sql_text, _j, _a = planned.substitution(probe, "", "")
    except Exception:
        return None
    m = re.search(r"=\s*'((?:[^']|'')*)'", sql_text or "")
    if not m:
        return None
    value = m.group(1).replace("''", "'")
    return value if value and "{{" not in value else None


def _substitute_title_by_ids(placeholder: str, cfg: dict, ids: list, label: str):
    """Build the substitution that pins a title placeholder to the works chosen by id.

    Every equality of a title column (default and per-language) on the placeholder becomes
    ``<qual>ID IN (...)``; any other use of the placeholder (a LIKE, a CONCAT) gets the first
    winner's title as a literal, so nothing is left unresolved.
    """
    strtableid = cfg.get("strtableid")
    cols = []
    for col in [cfg.get("default_field")] + list((cfg.get("languages") or {}).values()):
        if col and col not in cols:
            cols.append(col)
    id_list = ", ".join(str(int(i)) for i in ids)
    label_sql = _sql_escape_literal(label)

    def _apply(sql_query: str, justification: str, answer: str):
        """Apply the id pin to the SQL and the completed title to the prose."""
        for col in cols:
            sql_query = re.sub(
                rf"(?P<qual>(?:\w+\s*\.\s*)?)\b{re.escape(col)}\b\s*=\s*'?{re.escape(placeholder)}'?",
                lambda m: f"{m.group('qual')}{strtableid} IN ({id_list})",
                sql_query,
                flags=re.IGNORECASE,
            )
        sql_query = re.sub(rf"'{re.escape(placeholder)}'", lambda _m: f"'{label_sql}'", sql_query, flags=re.IGNORECASE)
        sql_query = sql_query.replace(placeholder, f"'{label_sql}'")
        return sql_query, justification.replace(placeholder, label), answer.replace(placeholder, label)

    return _apply


def plan_co_constrained_title_rescue(*, connection, entity_extraction, plan) -> dict[str, Any]:
    """Complete a partial title within the credits of the persons the question names.

    Args:
        connection: Open MariaDB connection (dict cursor).
        entity_extraction: The extraction dict of the current pass.
        plan: The resolution plan already applied to this pass (its persons are reused).

    Returns:
        ``{"outcome": <code>, "detail": <text>}`` where ``outcome`` is ``not_applicable``,
        ``no_person``, ``no_match`` or ``planned``. When planned, ``plan`` is a new plan to
        apply to the anonymized SQL, ``placeholder`` the title placeholder and ``winners`` the
        chosen works as ``(id, title, year, score)``.
    """
    items = extracted_entity_items(entity_extraction)
    title_keys, person_keys = [], []
    title_cfgs = {}
    for key, _value in items:
        if key.startswith("Person_name"):
            person_keys.append(key)
            continue
        cfg = _find_entity_config(key)
        # The strategy that knows the most title columns (EN, FR, original) gives the forms.
        candidates = [s for s in _iter_entity_searches(cfg or {})
                      if s.get("strtablename") in _CO_CONSTRAINT_FROM and s.get("strtableid")]
        if candidates:
            title_keys.append(key)
            title_cfgs[key] = max(candidates, key=lambda s: len(set((s.get("languages") or {}).values())))
    if len(title_keys) != 1 or not person_keys:
        return {"outcome": "not_applicable",
                "detail": f"{len(title_keys)} movie/series title or collection placeholder(s) and {len(person_keys)} person placeholder(s); the rescue needs exactly one title and at least one person"}
    title_key = title_keys[0]
    cfg = title_cfgs[title_key]
    raw_title = str(dict(items).get(title_key) or "").strip()
    if len(fold_title_for_co_constraint(raw_title).replace(" ", "")) < 2:
        return {"outcome": "not_applicable", "detail": f"title '{raw_title}' too short to complete"}

    planned_by_key = {p.key: p for p in (plan or {}).get("entities", []) or []}
    person_names = []
    for key in person_keys:
        name = _co_constraint_literal(planned_by_key.get(key), "PERSON_NAME")
        if name is None:
            return {"outcome": "no_person", "detail": f"{key} did not resolve to a person row (unresolved or raw fallback)"}
        person_names.append(name)

    title_table = cfg["strtablename"]
    title_id = cfg["strtableid"]
    form_cols = []
    for col in [cfg.get("default_field")] + list((cfg.get("languages") or {}).values()):
        if col and col not in form_cols:
            form_cols.append(col)
    year_col = cfg.get("lexicon_year_column")
    votes_col = cfg.get("lexicon_votes_column")
    select_cols = ", ".join(f"t.`{c}`" for c in form_cols)
    # Collections: no votes column, so rank by how many of the person's films they hold.
    extra = (f", t.`{year_col}` AS _YEAR" if year_col else ", NULL AS _YEAR") + (
        f", t.`{votes_col}` AS _VOTES" if votes_col else ", COUNT(DISTINCT c.`ID_MOVIE`) AS _VOTES"
        if title_table == "T_WC_T2S_COLLECTION" else ", NULL AS _VOTES")
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ID_PERSON, PERSON_NAME FROM T_WC_T2S_PERSON WHERE PERSON_NAME IN ("
            + ", ".join(["%s"] * len(person_names)) + ")",
            tuple(person_names),
        )
        ids_by_name = {}
        for row in cursor.fetchall() or []:
            ids_by_name.setdefault(row["PERSON_NAME"], []).append(int(row["ID_PERSON"]))
        # The collation folds case and accents, so match the returned names the same way.
        folded = {fold_title_for_co_constraint(k): v for k, v in ids_by_name.items()}
        person_ids = []
        for name in person_names:
            ids = ids_by_name.get(name) or folded.get(fold_title_for_co_constraint(name))
            if not ids:
                return {"outcome": "no_person", "detail": f"no T_WC_T2S_PERSON row for {name}"}
            person_ids.append(ids)
        # A work counts when EVERY named person is credited on it (any of the homonymous
        # person rows of each name).
        all_ids = sorted({i for ids in person_ids for i in ids})
        name_case = "CASE " + " ".join(
            f"WHEN c.ID_PERSON IN ({', '.join(str(i) for i in ids)}) THEN {k}"
            for k, ids in enumerate(person_ids)
        ) + " END"
        cursor.execute(
            f"SELECT t.`{title_id}` AS _ID, {select_cols}{extra} FROM {_CO_CONSTRAINT_FROM[title_table]} "
            f"WHERE c.ID_PERSON IN ({', '.join(str(i) for i in all_ids)}) "
            f"GROUP BY t.`{title_id}` HAVING COUNT(DISTINCT {name_case}) = {len(person_ids)}"
        )
        pool = cursor.fetchall() or []
    if not pool:
        return {"outcome": "no_match", "detail": f"no {title_table} row credits {', '.join(person_names)} together"}

    scored = []
    for row in pool:
        best_form, best_score = "", 0.0
        for col in form_cols:
            form = row.get(col)
            if not form:
                continue
            s = score_partial_title(raw_title, form)
            if s > best_score:
                best_form, best_score = str(form), s
        scored.append((best_score, int(row.get("_VOTES") or 0), int(row["_ID"]), best_form, row.get("_YEAR")))
    scored.sort(key=lambda r: (-r[0], -r[1]))
    top = scored[0][0]
    if top < CO_CONSTRAINT_MIN_SCORE:
        near = ", ".join(f"{r[3]} ({r[0]:.0f})" for r in scored[:3])
        return {"outcome": "no_match",
                "detail": f"best of {len(pool)} credited work(s) scores {top:.0f} < {CO_CONSTRAINT_MIN_SCORE:.0f} for '{raw_title}' (closest: {near})"}
    winners = [r for r in scored if r[0] >= top - CO_CONSTRAINT_TIE_MARGIN]
    # Inside the top tier, a work whose title IS the sought title beats the works that merely
    # contain it ("Taxi" with Samy Naceri is Taxi, not Taxi 2 to 4).
    _sought = fold_title_for_co_constraint(raw_title)
    _exact = [r for r in winners if fold_title_for_co_constraint(r[3]) == _sought]
    winners = (_exact or winners)[:CO_CONSTRAINT_MAX_WINNERS]
    label = winners[0][3]
    placeholder = "{{" + title_key + "}}"
    new_title = _PlannedEntity(title_key, placeholder)
    new_title.resolve_with(_substitute_title_by_ids(placeholder, cfg, [w[2] for w in winners], label))
    new_entities = []
    for p in (plan or {}).get("entities", []) or []:
        if p.key == title_key:
            new_entities.append(new_title)
            continue
        # Same substitution, without the diagnostics already replayed on the first pass.
        q = _PlannedEntity(p.key, p.placeholder)
        q.substitution = p.substitution
        q.require_present = p.require_present
        q.is_raw_fallback = p.is_raw_fallback
        q.is_unmatchable_raw_fallback = p.is_unmatchable_raw_fallback
        q.is_generic = p.is_generic
        new_entities.append(q)
    if title_key not in planned_by_key:
        new_entities.append(new_title)
    return {
        "outcome": "planned",
        "placeholder": placeholder,
        "raw_title": raw_title,
        "persons": person_names,
        "pool_size": len(pool),
        "winners": [(w[2], w[3], w[4], w[0]) for w in winners],
        "plan": {"entities": new_entities, "match_scores": []},
        "detail": (f"'{raw_title}' completed within the {len(pool)} {title_table} row(s) crediting "
                   f"{', '.join(person_names)}: "
                   + ", ".join(f"{w[3]} ({w[4] or '?'}, id={w[2]}, score {w[0]:.0f})" for w in winners)),
    }



# ---- Co-constrained person rescue (FASTAPI-TEXT2SQL-371) ---------------------------------
#
# The reverse of -369. "Movie Gladiator with Phoenix": the title resolves exact (98), the bare
# surname does not pass the person gate (Phoenix Ly 82 < 84.5), and the alias table then hands
# it to an unrelated person (Christian Mazzalai, alias "Phoenix"). Every placeholder counts as
# resolved, the conjunction is empty, and the gate takes the empty as the answer. Measured on
# 2026-11-08 (evaluations 2674 to 2678): Grant, Phoenix and Jackson fail that way in both
# languages; Foster and Clavier fall to raw fallback and only pass through the stronger model,
# which drops the person from the question. The rescue reads the cast and crew of the work(s)
# the title resolved to (tens to a few hundred names) and completes the name the user gave
# within them. Zero LLM call.

_CO_PERSON_FROM = {
    "T_WC_T2S_MOVIE": ("T_WC_T2S_PERSON_MOVIE", "ID_MOVIE"),
    "T_WC_T2S_SERIE": ("T_WC_T2S_PERSON_SERIE", "ID_SERIE"),
}
_CO_PERSON_CFG = {"strtableid": "ID_PERSON", "default_field": "PERSON_NAME", "languages": {}}


def score_partial_person(sought, name) -> float:
    """Score how well a (possibly partial) person name fits a full name.

    A single word equal to the last word of the name (a surname) scores 100, equal to another
    word of it (a first name) 90; otherwise ``token_set_ratio`` on folded forms, which gives
    100 when every word given is a word of the name.
    """
    a = fold_title_for_co_constraint(sought)
    b = fold_title_for_co_constraint(name)
    if not a or not b:
        return 0.0
    sought_words, name_words = a.split(), b.split()
    if len(sought_words) == 1:
        if sought_words[0] == name_words[-1]:
            return 100.0
        if sought_words[0] in name_words:
            return 90.0
    return float(fuzz.token_set_ratio(a, b))


def plan_co_constrained_person_rescue(*, connection, entity_extraction, plan) -> dict[str, Any]:
    """Complete a partial person name within the cast and crew of the work(s) the question names.

    Applies when exactly one person placeholder is in the question and at least one movie or
    series title placeholder resolved to a title (not a raw fallback). The person may have
    resolved to anyone, or not at all: the rescue only runs on an empty first page, where the
    resolved person is by construction not credited on the work.

    Returns the same shape as :func:`plan_co_constrained_title_rescue`, with ``kind`` set to
    ``person``, ``raw_name`` the name the user gave, ``works`` the work titles and
    ``winners`` as ``(id_person, name, popularity, score)``.
    """
    items = extracted_entity_items(entity_extraction)
    values = dict(items)
    person_keys = [k for k, _v in items if k.startswith("Person_name")]
    work_keys, work_cfgs = [], {}
    for key, _value in items:
        if key.startswith("Person_name"):
            continue
        cfg = _find_entity_config(key)
        candidates = [s for s in _iter_entity_searches(cfg or {})
                      if s.get("strtablename") in _CO_PERSON_FROM and s.get("strtableid")]
        if candidates:
            work_keys.append(key)
            work_cfgs[key] = max(candidates, key=lambda s: len(set((s.get("languages") or {}).values())))
    if len(person_keys) != 1 or not work_keys:
        return {"outcome": "not_applicable", "kind": "person",
                "detail": f"{len(person_keys)} person placeholder(s) and {len(work_keys)} movie/series title placeholder(s); the person rescue needs exactly one person and at least one title"}
    person_key = person_keys[0]
    raw_name = str(values.get(person_key) or "").strip()
    if len(fold_title_for_co_constraint(raw_name).replace(" ", "")) < 3:
        return {"outcome": "not_applicable", "kind": "person", "detail": f"name '{raw_name}' too short to complete"}

    planned_by_key = {p.key: p for p in (plan or {}).get("entities", []) or []}
    with connection.cursor() as cursor:
        # The works each title placeholder stands for: every row whose title forms hold the
        # resolved title, the set the first-pass OR predicate reaches (homonyms included; the
        # title predicate stays in the SQL, so only the person is pinned here).
        work_sets, work_labels = [], []
        for key in work_keys:
            cfg = work_cfgs[key]
            cols = []
            for col in [cfg.get("default_field")] + list((cfg.get("languages") or {}).values()):
                if col and col not in cols:
                    cols.append(col)
            title = _co_constraint_literal(planned_by_key.get(key), cfg.get("default_field"))
            if title is None:
                return {"outcome": "no_work", "kind": "person", "detail": f"{key} did not resolve to a title (unresolved or raw fallback)"}
            cursor.execute(
                f"SELECT `{cfg['strtableid']}` AS _ID FROM `{cfg['strtablename']}` WHERE "
                + " OR ".join(f"`{c}` = %s" for c in cols),
                tuple([title] * len(cols)),
            )
            ids = sorted({int(r["_ID"]) for r in cursor.fetchall() or []})
            if not ids:
                return {"outcome": "no_work", "kind": "person", "detail": f"no {cfg['strtablename']} row titled '{title}'"}
            work_sets.append((cfg["strtablename"], ids))
            work_labels.append(title)
        # A person counts when credited on (one homonym of) EVERY named work.
        selects = []
        for k, (table, ids) in enumerate(work_sets):
            link, link_id = _CO_PERSON_FROM[table]
            selects.append(
                f"SELECT c.ID_PERSON, {k} AS _W, MAX(c.CREDIT_TYPE = 'cast') AS _CAST FROM `{link}` c "
                f"WHERE c.`{link_id}` IN ({', '.join(str(i) for i in ids)}) GROUP BY c.ID_PERSON"
            )
        cursor.execute(
            "SELECT p.ID_PERSON AS _ID, p.PERSON_NAME, p.POPULARITY AS _POP, MAX(x._CAST) AS _CAST "
            f"FROM ({' UNION ALL '.join(selects)}) x JOIN T_WC_T2S_PERSON p ON p.ID_PERSON = x.ID_PERSON "
            f"GROUP BY p.ID_PERSON, p.PERSON_NAME, p.POPULARITY HAVING COUNT(DISTINCT x._W) = {len(work_sets)}"
        )
        pool = cursor.fetchall() or []
    if not pool:
        return {"outcome": "no_match", "kind": "person", "detail": f"no person credited on {', '.join(work_labels)}"}

    scored = []
    for row in pool:
        scored.append((score_partial_person(raw_name, row.get("PERSON_NAME")), int(row.get("_CAST") or 0),
                       float(row.get("_POP") or 0.0), int(row["_ID"]), str(row.get("PERSON_NAME") or "")))
    scored.sort(key=lambda r: (-r[0], -r[1], -r[2]))
    top = scored[0][0]
    if top < CO_CONSTRAINT_MIN_SCORE:
        near = ", ".join(f"{r[4]} ({r[0]:.0f})" for r in scored[:3])
        return {"outcome": "no_match", "kind": "person",
                "detail": f"best of {len(pool)} person(s) credited on {', '.join(work_labels)} scores {top:.0f} < {CO_CONSTRAINT_MIN_SCORE:.0f} for '{raw_name}' (closest: {near})"}
    winners = [r for r in scored if r[0] >= top - CO_CONSTRAINT_TIE_MARGIN]
    # A cast credit beats a crew credit at the same score ("Foster" on Taxi Driver is Jodie
    # Foster, cast, not Connie Foster, crew).
    winners = ([r for r in winners if r[1]] or winners)[:CO_CONSTRAINT_MAX_WINNERS]
    label = winners[0][4]
    placeholder = "{{" + person_key + "}}"
    new_person = _PlannedEntity(person_key, placeholder)
    new_person.resolve_with(_substitute_title_by_ids(placeholder, _CO_PERSON_CFG, [w[3] for w in winners], label))
    new_entities = []
    for p in (plan or {}).get("entities", []) or []:
        if p.key == person_key:
            new_entities.append(new_person)
            continue
        q = _PlannedEntity(p.key, p.placeholder)
        q.substitution = p.substitution
        q.require_present = p.require_present
        q.is_raw_fallback = p.is_raw_fallback
        q.is_unmatchable_raw_fallback = p.is_unmatchable_raw_fallback
        q.is_generic = p.is_generic
        new_entities.append(q)
    if person_key not in planned_by_key:
        new_entities.append(new_person)
    names = ", ".join(w[4] for w in winners[:3]) + (", ..." if len(winners) > 3 else "")
    return {
        "outcome": "planned",
        "kind": "person",
        "placeholder": placeholder,
        "raw_name": raw_name,
        "works": work_labels,
        "pool_size": len(pool),
        "winners": [(w[3], w[4], w[2], w[0]) for w in winners],
        "plan": {"entities": new_entities, "match_scores": []},
        "justification_note": f"Name '{raw_name}' completed from the credits of {', '.join(work_labels)}: {names}.",
        "detail": (f"'{raw_name}' completed within the {len(pool)} person(s) credited on {', '.join(work_labels)}: "
                   + ", ".join(f"{w[4]} (id={w[3]}, {'cast' if w[1] else 'crew'}, score {w[0]:.0f})" for w in winners)),
    }


def plan_co_constrained_rescue(*, connection, entity_extraction, plan) -> dict[str, Any]:
    """Try the title rescue (-369), then the person rescue (-371) when the title one cannot help.

    Returns the planned result of whichever applies, with ``kind``, ``label`` (for messages)
    and ``justification_note``; when neither plans, the more informative result with both
    details.
    """
    title = plan_co_constrained_title_rescue(connection=connection, entity_extraction=entity_extraction, plan=plan)
    title.setdefault("kind", "title")
    title["label"] = "Co-constrained title rescue (FASTAPI-TEXT2SQL-369)"
    if title.get("outcome") == "planned":
        titles = ", ".join(w[1] for w in title["winners"][:3]) + (", ..." if len(title["winners"]) > 3 else "")
        title["justification_note"] = f"Title '{title['raw_title']}' completed from the credits of {', '.join(title['persons'])}: {titles}."
        return title
    person = plan_co_constrained_person_rescue(connection=connection, entity_extraction=entity_extraction, plan=plan)
    person["label"] = "Co-constrained person rescue (FASTAPI-TEXT2SQL-371)"
    if person.get("outcome") == "planned":
        return person
    # The title rescue never reached a pool (no title, or no resolved person): the person
    # rescue's outcome is the informative one.
    if title.get("outcome") in ("not_applicable", "no_person") and person.get("outcome") != "not_applicable":
        person["detail"] = f"{person.get('detail', '')} (title rescue: {title.get('detail', '')})"
        return person
    if person.get("outcome") != "not_applicable":
        title["detail"] = f"{title.get('detail', '')}; person rescue (FASTAPI-TEXT2SQL-371): {person.get('outcome')}, {person.get('detail', '')}"
    return title
