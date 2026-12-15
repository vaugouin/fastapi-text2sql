"""Closed-vocabulary entity resolution.

Loads canonical values from the database, loads aliases from a hot-reloaded
JSON config in ``data/closed_vocabularies.json`` plus (for genres) from a
multilingual DB table, and exposes a typo-tolerant matcher built on RapidFuzz.

Design:
- Canonical values come from the database (Status, Serie_type, Genre) so the
  source code never hard-codes a list. Genre id<->name uses T_WC_T2S_GENRE,
  split into Movie_genre / Serie_genre via APPLIES_TO_MOVIE / APPLIES_TO_SERIE
  flags so a query against the movie junction cannot resolve to a TV-only
  genre and vice versa.
- Multilingual genre aliases come from T_WC_T2S_GENRE_LANG (currently French;
  extensible to any LANG code by adding rows), filtered by the same flags.
- Additional English colloquialisms and per-entity synonyms come from a JSON
  file watched by ``data_watcher`` so editors can add aliases ("annule" ->
  "Canceled", "rom-com" -> "Romance") without restarting the API.
- Every entity goes through the same ``_resolve_closed_vocab`` matcher so
  alias resolution and typo tolerance are uniform across all entities.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from rapidfuzz import fuzz, process

import data_watcher


SCORE_CUTOFF = 85
SCORE_MARGIN = 5

# In-memory canonical maps. Keys are normalized (lowercase, accent-stripped,
# whitespace-collapsed). Values are the canonical form to substitute into
# SQL: a string for textual columns, an integer for ID columns (Genre).
_CANONICAL: dict[str, dict[str, Any]] = {}

# Readable value of each id-keyed canonical, for the placeholder notes (FASTAPI-TEXT2SQL-450):
# {entity: {id: label}}. The matching maps above fold several names onto one id (English,
# French, code); a note needs one stable name, the code where the table has one.
_LABELS: dict[str, dict[int, str]] = {}

# Aliases loaded from data/closed_vocabularies.json. Outer key is the entity
# name; the inner dict has shape {"aliases": {"alias text": "canonical name"}}.
_ALIASES_RAW: dict[str, dict[str, Any]] = {}


def _normalize(value: Any) -> str:
    """Return a normalized matching key (lower, accent-stripped, whitespace-collapsed)."""
    if value is None:
        return ""
    s = str(value).strip().lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = " ".join(s.split())
    return s


def _resolve_closed_vocab(
    raw: Any,
    canonical: dict[str, Any],
    aliases: dict[str, Any] | None = None,
    score_cutoff: int = SCORE_CUTOFF,
    margin: int = SCORE_MARGIN,
) -> Any:
    """Resolve a raw value to its canonical form, with alias and typo tolerance."""
    norm = _normalize(raw)
    if not norm or not canonical:
        return None
    if norm in canonical:
        return canonical[norm]
    if aliases and norm in aliases:
        return aliases[norm]
    keys = list(canonical.keys()) + list((aliases or {}).keys())
    if not keys:
        return None
    matches = process.extract(norm, keys, scorer=fuzz.WRatio, limit=2)
    if not matches:
        return None
    best_key, best_score, _ = matches[0]
    if best_score < score_cutoff:
        return None
    if len(matches) > 1 and (best_score - matches[1][1]) < margin:
        return None
    if aliases and best_key in aliases:
        return aliases[best_key]
    return canonical.get(best_key)


def _load_distinct(connection, query: str) -> dict[str, str]:
    """Run a SELECT DISTINCT-style query and return {normalized: canonical_value}."""
    result: dict[str, str] = {}
    with connection.cursor() as cursor:
        cursor.execute(query)
        for row in cursor.fetchall():
            if isinstance(row, dict):
                value = next(iter(row.values()), None)
            else:
                value = row[0] if row else None
            if value is None:
                continue
            value_str = str(value).strip()
            if not value_str:
                continue
            result[_normalize(value_str)] = value_str
    return result


def _load_genre_id_map(connection, query: str) -> dict[str, int]:
    """Run a query returning (id, name) rows and produce {normalized_name: id}."""
    result: dict[str, int] = {}
    with connection.cursor() as cursor:
        cursor.execute(query)
        for row in cursor.fetchall():
            if isinstance(row, dict):
                gid = row.get("id")
                name = row.get("name")
            else:
                gid = row[0] if len(row) > 0 else None
                name = row[1] if len(row) > 1 else None
            if gid is None or name is None:
                continue
            name_str = str(name).strip()
            if not name_str:
                continue
            try:
                result[_normalize(name_str)] = int(gid)
            except (TypeError, ValueError):
                continue
    return result


def _on_aliases_change(content: str) -> None:
    """Hot-reload callback for data/closed_vocabularies.json."""
    global _ALIASES_RAW
    try:
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise ValueError("closed_vocabularies.json must be a JSON object")
        _ALIASES_RAW = parsed
    except Exception as e:
        print(f"[closed_vocab] Failed to reload closed_vocabularies.json, keeping previous: {e}")


# Aliases hot-reload via data_watcher; canonicals are loaded once by init().
data_watcher.register("closed_vocabularies.json", _on_aliases_change)


_STATUS_QUERY = (
    "SELECT STATUS AS V FROM T_WC_T2S_MOVIE WHERE STATUS IS NOT NULL "
    "UNION SELECT STATUS AS V FROM T_WC_T2S_SERIE WHERE STATUS IS NOT NULL"
)
_SERIE_TYPE_QUERY = (
    "SELECT DISTINCT SERIE_TYPE AS V FROM T_WC_T2S_SERIE WHERE SERIE_TYPE IS NOT NULL"
)
_DEPARTMENT_QUERY = (
    "SELECT DISTINCT CREW_DEPARTMENT AS V FROM T_WC_T2S_PERSON_MOVIE "
    "WHERE CREW_DEPARTMENT IS NOT NULL AND CREW_DEPARTMENT NOT IN ('Actors', 'Acting') "
    "UNION SELECT DISTINCT CREW_DEPARTMENT AS V FROM T_WC_T2S_PERSON_SERIE "
    "WHERE CREW_DEPARTMENT IS NOT NULL AND CREW_DEPARTMENT NOT IN ('Actors', 'Acting') "
    "UNION SELECT DISTINCT KNOWN_FOR_DEPARTMENT AS V FROM T_WC_T2S_PERSON "
    "WHERE KNOWN_FOR_DEPARTMENT IS NOT NULL AND KNOWN_FOR_DEPARTMENT NOT IN ('Actors', 'Acting')"
)
_MOVIE_GENRE_CANONICALS_QUERY = (
    "SELECT ID_GENRE AS id, GENRE_NAME AS name FROM T_WC_T2S_GENRE "
    "WHERE GENRE_NAME IS NOT NULL AND APPLIES_TO_MOVIE = 1"
)
_SERIE_GENRE_CANONICALS_QUERY = (
    "SELECT ID_GENRE AS id, GENRE_NAME AS name FROM T_WC_T2S_GENRE "
    "WHERE GENRE_NAME IS NOT NULL AND APPLIES_TO_SERIE = 1"
)
_MOVIE_GENRE_DB_ALIASES_QUERY = (
    "SELECT l.ID_GENRE AS id, l.GENRE_NAME AS name FROM T_WC_T2S_GENRE_LANG l "
    "JOIN T_WC_T2S_GENRE g ON g.ID_GENRE = l.ID_GENRE "
    "WHERE l.GENRE_NAME IS NOT NULL AND g.APPLIES_TO_MOVIE = 1"
)
_SERIE_GENRE_DB_ALIASES_QUERY = (
    "SELECT l.ID_GENRE AS id, l.GENRE_NAME AS name FROM T_WC_T2S_GENRE_LANG l "
    "JOIN T_WC_T2S_GENRE g ON g.ID_GENRE = l.ID_GENRE "
    "WHERE l.GENRE_NAME IS NOT NULL AND g.APPLIES_TO_SERIE = 1"
)
_TECHNICAL_CANONICALS_QUERY = (
    "SELECT ID_TECHNICAL AS id, DESCRIPTION AS name FROM T_WC_T2S_TECHNICAL "
    "WHERE DESCRIPTION IS NOT NULL AND (DELETED = 0 OR DELETED IS NULL)"
)

# Critical reception labels (T_WC_T2S_RECEPTION_LABEL, 15 rows written by the wikipedia-crawler
# migration): every label answers to its English name, its French name and its code with spaces
# ("box office bomb"), all mapped to the same integer id. The colloquial forms ("flop", "bide",
# "navet", "films cultes") are aliases in data/closed_vocabularies.json under Reception_label.
_RECEPTION_LABEL_CANONICALS_QUERY = (
    "SELECT ID_RECEPTION_LABEL AS id, LABEL_NAME AS name FROM T_WC_T2S_RECEPTION_LABEL "
    "WHERE LABEL_NAME IS NOT NULL AND COALESCE(DELETED, 0) = 0 "
    "UNION SELECT ID_RECEPTION_LABEL AS id, LABEL_NAME_FR AS name FROM T_WC_T2S_RECEPTION_LABEL "
    "WHERE LABEL_NAME_FR IS NOT NULL AND COALESCE(DELETED, 0) = 0 "
    "UNION SELECT ID_RECEPTION_LABEL AS id, REPLACE(LABEL_CODE, '_', ' ') AS name FROM T_WC_T2S_RECEPTION_LABEL "
    "WHERE LABEL_CODE IS NOT NULL AND COALESCE(DELETED, 0) = 0"
)


# Wikipedia facts read by Claude (wikipedia-crawler, WIKIPEDIA-CRAWLER-032 to -035): four small
# dictionaries, each answering to its English name, its French name and its code with spaces
# ("director replaced", "alternate ending"), all mapped to the integer id. The everyday wordings
# ("turned down", "fired", "reshot", "remontage") are aliases in data/closed_vocabularies.json
# under the entity name. entity -> (table, id column, code column, English name, French name).
_WIKIPEDIA_FACT_DICTIONARIES = {
    "Casting_status": ("T_WC_T2S_CASTING_STATUS", "ID_CASTING_STATUS", "STATUS_CODE", "STATUS_NAME", "STATUS_NAME_FR"),
    "Production_label": ("T_WC_T2S_PRODUCTION_LABEL", "ID_PRODUCTION_LABEL", "LABEL_CODE", "LABEL_NAME", "LABEL_NAME_FR"),
    "Influence_relation": ("T_WC_T2S_INFLUENCE_RELATION", "ID_INFLUENCE_RELATION", "RELATION_CODE", "RELATION_NAME", "RELATION_NAME_FR"),
    "Version_type": ("T_WC_T2S_VERSION_TYPE", "ID_VERSION_TYPE", "TYPE_CODE", "TYPE_NAME", "TYPE_NAME_FR"),
}
WIKIPEDIA_FACT_ENTITIES = tuple(_WIKIPEDIA_FACT_DICTIONARIES)


def _dictionary_canonicals_query(table: str, idcol: str, codecol: str, namecol: str, namefrcol: str) -> str:
    live = "COALESCE(DELETED, 0) = 0"
    return (
        f"SELECT {idcol} AS id, {namecol} AS name FROM {table} WHERE {namecol} IS NOT NULL AND {live} "
        f"UNION SELECT {idcol} AS id, {namefrcol} AS name FROM {table} WHERE {namefrcol} IS NOT NULL AND {live} "
        f"UNION SELECT {idcol} AS id, REPLACE({codecol}, '_', ' ') AS name FROM {table} WHERE {codecol} IS NOT NULL AND {live}"
    )


def _label_queries() -> dict[str, str]:
    """One (id, label) query per id-keyed vocabulary: the code where the table has one."""
    live = "COALESCE(DELETED, 0) = 0"
    queries = {
        "Technical_format": f"SELECT ID_TECHNICAL AS id, DESCRIPTION AS name FROM T_WC_T2S_TECHNICAL WHERE DESCRIPTION IS NOT NULL AND {live}",
        "Movie_genre": "SELECT ID_GENRE AS id, GENRE_NAME AS name FROM T_WC_T2S_GENRE WHERE GENRE_NAME IS NOT NULL",
        "Serie_genre": "SELECT ID_GENRE AS id, GENRE_NAME AS name FROM T_WC_T2S_GENRE WHERE GENRE_NAME IS NOT NULL",
        "Reception_label": f"SELECT ID_RECEPTION_LABEL AS id, LABEL_CODE AS name FROM T_WC_T2S_RECEPTION_LABEL WHERE LABEL_CODE IS NOT NULL AND {live}",
    }
    for _entity, (table, idcol, codecol, _name, _namefr) in _WIKIPEDIA_FACT_DICTIONARIES.items():
        queries[_entity] = f"SELECT {idcol} AS id, {codecol} AS name FROM {table} WHERE {codecol} IS NOT NULL AND {live}"
    return queries


def _load_id_label_map(connection, query: str) -> dict[str, int]:
    """{label: id}, the label kept as written (not normalized), for the notes."""
    result: dict[str, int] = {}
    with connection.cursor() as cursor:
        cursor.execute(query)
        for row in cursor.fetchall():
            gid = row.get("id") if isinstance(row, dict) else (row[0] if row else None)
            name = row.get("name") if isinstance(row, dict) else (row[1] if len(row) > 1 else None)
            if gid is None or name is None or not str(name).strip():
                continue
            try:
                result[str(name).strip()] = int(gid)
            except (TypeError, ValueError):
                continue
    return result


def init(connection) -> None:
    """Load canonical maps from the database; called once at startup."""
    global _CANONICAL
    loaded: dict[str, dict[str, Any]] = {}

    try:
        loaded["Status_name"] = _load_distinct(connection, _STATUS_QUERY)
    except Exception as e:
        print(f"[closed_vocab] Failed to load Status_name canonicals: {e}")
        loaded["Status_name"] = {}

    try:
        loaded["Serie_type"] = _load_distinct(connection, _SERIE_TYPE_QUERY)
    except Exception as e:
        print(f"[closed_vocab] Failed to load Serie_type canonicals: {e}")
        loaded["Serie_type"] = {}

    try:
        loaded["Department_name"] = _load_distinct(connection, _DEPARTMENT_QUERY)
    except Exception as e:
        print(f"[closed_vocab] Failed to load Department_name canonicals: {e}")
        loaded["Department_name"] = {}

    try:
        loaded["Movie_genre"] = _load_genre_id_map(connection, _MOVIE_GENRE_CANONICALS_QUERY)
    except Exception as e:
        print(f"[closed_vocab] Failed to load Movie_genre canonicals: {e}")
        loaded["Movie_genre"] = {}

    try:
        loaded["Movie_genre_db_aliases"] = _load_genre_id_map(connection, _MOVIE_GENRE_DB_ALIASES_QUERY)
    except Exception as e:
        print(f"[closed_vocab] Failed to load Movie_genre DB aliases: {e}")
        loaded["Movie_genre_db_aliases"] = {}

    try:
        loaded["Serie_genre"] = _load_genre_id_map(connection, _SERIE_GENRE_CANONICALS_QUERY)
    except Exception as e:
        print(f"[closed_vocab] Failed to load Serie_genre canonicals: {e}")
        loaded["Serie_genre"] = {}

    try:
        loaded["Serie_genre_db_aliases"] = _load_genre_id_map(connection, _SERIE_GENRE_DB_ALIASES_QUERY)
    except Exception as e:
        print(f"[closed_vocab] Failed to load Serie_genre DB aliases: {e}")
        loaded["Serie_genre_db_aliases"] = {}

    try:
        loaded["Technical_format"] = _load_genre_id_map(connection, _TECHNICAL_CANONICALS_QUERY)
    except Exception as e:
        print(f"[closed_vocab] Failed to load Technical_format canonicals: {e}")
        loaded["Technical_format"] = {}

    try:
        loaded["Reception_label"] = _load_genre_id_map(connection, _RECEPTION_LABEL_CANONICALS_QUERY)
    except Exception as e:
        print(f"[closed_vocab] Failed to load Reception_label canonicals: {e}")
        loaded["Reception_label"] = {}

    for _entity, _spec in _WIKIPEDIA_FACT_DICTIONARIES.items():
        try:
            loaded[_entity] = _load_genre_id_map(connection, _dictionary_canonicals_query(*_spec))
        except Exception as e:
            print(f"[closed_vocab] Failed to load {_entity} canonicals: {e}")
            loaded[_entity] = {}

    labels: dict[str, dict[int, str]] = {}
    for _entity, _query in _label_queries().items():
        try:
            labels[_entity] = {v: k for k, v in _load_id_label_map(connection, _query).items()}
        except Exception as e:
            print(f"[closed_vocab] Failed to load {_entity} labels: {e}")
            labels[_entity] = {}

    _CANONICAL = loaded
    _LABELS.clear()
    _LABELS.update(labels)
    summary = ", ".join(f"{k}={len(v)}" for k, v in _CANONICAL.items())
    print(f"[closed_vocab] Loaded canonical maps: {summary}")


def refresh(connection) -> None:
    """Reload canonical maps from the database and prompt without restarting."""
    init(connection)


def _aliases_for(entity: str, target_canonical: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return normalized {alias_norm: canonical_value} for an entity.

    The JSON config maps alias text -> canonical NAME (a string the user would
    expect to see). When ``target_canonical`` is provided (Genre case), the
    canonical NAME is looked up in that map to produce an integer ID; otherwise
    the canonical name is returned as-is (Status, Serie_type).
    """
    raw = (_ALIASES_RAW.get(entity) or {}).get("aliases") or {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for alias_text, canonical_name in raw.items():
        if alias_text is None or canonical_name is None:
            continue
        alias_key = _normalize(alias_text)
        if not alias_key:
            continue
        if target_canonical is None:
            out[alias_key] = str(canonical_name)
        else:
            canonical_id = target_canonical.get(_normalize(canonical_name))
            if canonical_id is not None:
                out[alias_key] = canonical_id
    return out


def resolve(entity: str, raw_value: Any) -> Any:
    """Resolve a string-canonical value (Status_name / Serie_type / Department_name)
    to its canonical form, applying alias and typo tolerance."""
    canonical = _CANONICAL.get(entity, {})
    aliases = _aliases_for(entity)
    return _resolve_closed_vocab(raw_value, canonical, aliases)


def _singularize(value: Any) -> str:
    """Best-effort singularization of the LAST word of a genre surface form
    ("thrillers" -> "thriller", "comedies" -> "comedy", "documentaries" ->
    "documentary"). Used only as a fallback in genre resolution: the result is
    still matched against the closed canonical set, so an over-eager strip that
    yields a non-genre simply fails to match (no harm). Returns a normalized key.
    """
    s = _normalize(value)
    if not s:
        return ""
    words = s.split()
    w = words[-1]
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"          # comedies->comedy, mysteries->mystery, fantasies->fantasy
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]                # thrillers->thriller, dramas->drama, romances->romance, westerns->western
    words[-1] = w
    return " ".join(words)


def _resolve_genre_for(entity: str, raw_value: Any) -> int | None:
    """Resolve a genre name to its integer ID for a given side ("Movie_genre"
    or "Serie_genre"). The canonical map is filtered to the genres that apply
    to that side via APPLIES_TO_MOVIE / APPLIES_TO_SERIE on T_WC_T2S_GENRE,
    so a query against the movie junction cannot resolve to a TV-only genre
    and vice versa.

    Falls back to a singularized surface form on a miss so inflected values
    ("thrillers", "comedies", "animated"* via aliases) still resolve even when
    the extractor keeps the user's plural/adjective form (FASTAPI-TEXT2SQL-141).
    """
    canonical = _CANONICAL.get(entity, {})
    if not canonical:
        return None
    db_aliases = _CANONICAL.get(f"{entity}_db_aliases", {}) or {}
    json_aliases = _aliases_for(entity, target_canonical=canonical)
    aliases = {**db_aliases, **json_aliases}
    resolved = _resolve_closed_vocab(raw_value, canonical, aliases)
    if resolved is None:
        singular = _singularize(raw_value)
        if singular and singular != _normalize(raw_value):
            resolved = _resolve_closed_vocab(singular, canonical, aliases)
    return resolved


def resolve_movie_genre(raw_value: Any) -> int | None:
    """Resolve a genre name to its integer ID, restricted to movie-applicable
    genres (TMDb /genre/movie/list). Multilingual aliases come from
    T_WC_T2S_GENRE_LANG joined against APPLIES_TO_MOVIE; English colloquialisms
    ("scifi", "biopic", "rom-com", ...) live under "Movie_genre" in
    data/closed_vocabularies.json. DB and JSON aliases are merged (JSON wins on
    conflict) and run through the same RapidFuzz-backed resolver as the other
    closed vocabularies.
    """
    return _resolve_genre_for("Movie_genre", raw_value)


def resolve_serie_genre(raw_value: Any) -> int | None:
    """Resolve a genre name to its integer ID, restricted to series-applicable
    genres (TMDb /genre/tv/list). Same alias machinery as
    ``resolve_movie_genre`` but reads from "Serie_genre" canonicals, the
    APPLIES_TO_SERIE-filtered multilingual aliases, and the "Serie_genre" block
    in data/closed_vocabularies.json. This is what lets "scifi series" resolve
    to "Sci-Fi & Fantasy" (10765) instead of "Science Fiction" (878).
    """
    return _resolve_genre_for("Serie_genre", raw_value)


def resolve_technical(raw_value: Any) -> int | None:
    """Resolve a technical-format name (sound system, color tech, film tech, format) to its integer ID.

    Canonicals come from T_WC_T2S_TECHNICAL.DESCRIPTION (English / loanword
    surface forms such as "imax", "technicolor", "cinemascope", "35 mm").
    Aliases (typo / format / multilingual variants like "35mm", "scope",
    "dolby digital", "todd-ao") live in data/closed_vocabularies.json under
    the Technical_format key. The matcher merges JSON aliases with the
    canonical map and goes through the same RapidFuzz-backed resolver as
    Status_name / Serie_type / Movie_genre / Serie_genre.
    """
    canonical = _CANONICAL.get("Technical_format", {})
    if not canonical:
        return None
    json_aliases = _aliases_for("Technical_format", target_canonical=canonical)
    return _resolve_closed_vocab(raw_value, canonical, json_aliases)


def resolve_reception_label(raw_value: Any) -> int | None:
    """Resolve a critical-reception word to its T_WC_T2S_RECEPTION_LABEL id.

    Canonicals are the English and French label names and the code with spaces
    ("cult film", "film culte", "box office bomb"). Aliases ("flop", "bide",
    "navet", "acclaimed", "polémique") live in data/closed_vocabularies.json under
    Reception_label. A plural the aliases do not list ("bombs", "hits") is retried
    singularized, as for genres; the result is still matched against the closed
    set, so a wrong strip only fails to resolve.
    """
    canonical = _CANONICAL.get("Reception_label", {})
    if not canonical:
        return None
    json_aliases = _aliases_for("Reception_label", target_canonical=canonical)
    resolved = _resolve_closed_vocab(raw_value, canonical, json_aliases)
    if resolved is None:
        singular = _singularize(raw_value)
        if singular and singular != _normalize(raw_value):
            resolved = _resolve_closed_vocab(singular, canonical, json_aliases)
    return resolved


def resolve_wikipedia_fact(entity: str, raw_value: Any) -> int | None:
    """Resolve a word of one of the four Wikipedia fact dictionaries to its integer id.

    ``entity`` is the key family (``Casting_status``, ``Production_label``,
    ``Influence_relation``, ``Version_type``). Canonicals are the English and French
    names and the code with spaces; aliases live in data/closed_vocabularies.json. A
    plural the aliases do not list is retried singularized, as for reception labels.
    """
    canonical = _CANONICAL.get(entity, {})
    if not canonical:
        return None
    json_aliases = _aliases_for(entity, target_canonical=canonical)
    resolved = _resolve_closed_vocab(raw_value, canonical, json_aliases)
    if resolved is None:
        singular = _singularize(raw_value)
        if singular and singular != _normalize(raw_value):
            resolved = _resolve_closed_vocab(singular, canonical, json_aliases)
    if resolved is None:
        resolved = _resolve_by_contained_phrase(raw_value, canonical, json_aliases)
    return resolved


# Shortest phrase the containment fallback accepts, in characters after normalization. Below it,
# a bare word ("halted", "cut") could sit inside an unrelated phrase.
_MIN_CONTAINED_PHRASE = 6


def _resolve_by_contained_phrase(raw_value: Any, canonical: dict[str, Any], aliases: dict[str, Any]) -> int | None:
    """Last resort for a long span: the longest known name or alias found inside it, on word bounds.

    The extraction model often keeps the whole French phrase around the label ("effets réels aux
    images de synthèse", "dialogues en grande partie improvisés"). Neither the exact match nor the
    fuzzy score finds a short alias inside such a span: on 2026-12-11 three French evaluations
    (development hell, practical effects, improvised dialogue) kept an unresolved placeholder
    this way. The span is already tagged as this dictionary's word by the extraction, so the
    longest contained phrase is a safe reading. Two different ids at that longest length are
    ambiguous: no answer.
    """
    norm = _normalize(raw_value)
    if not norm:
        return None
    padded = f" {norm} "
    best_len, best_ids = 0, set()
    for key, value in list(canonical.items()) + list(aliases.items()):
        if len(key) < _MIN_CONTAINED_PHRASE or f" {key} " not in padded:
            continue
        if len(key) > best_len:
            best_len, best_ids = len(key), {value}
        elif len(key) == best_len:
            best_ids.add(value)
    return next(iter(best_ids)) if len(best_ids) == 1 else None


def get_canonical_size(entity: str) -> int:
    """Diagnostic: number of canonical entries currently loaded for an entity."""
    return len(_CANONICAL.get(entity, {}))


# ---- Placeholder notes (FASTAPI-TEXT2SQL-450) ---------------------------------------------
#
# Extraction anonymizes the closed-vocabulary words as well as the names, and the resolver
# substitutes their value only after the SQL is written. So "the last black and white film to
# win Best Picture" reached the SQL model as "the last {{Technical_format1}} film to win the
# {{Award_name1}}": a prompt rule keyed on "black and white" never fired, and the model wrote
# ID_TECHNICAL = 58, which also holds Oppenheimer, Parasite and Schindler's List (colour films
# with black and white sequences). Replay of 2026-12-14 on violet, three runs: the rule was in
# the prompt, and 41 and 44 failed every time. These values are a closed list, not a person or
# a title, so revealing them to the SQL model costs no anonymity, and they resolve here in
# memory, in microseconds, before generation. A note gives the canonical value and the user's
# word; a few values whose SQL differs from the generic join also carry a hint, declared under
# "sql_hints" in data/closed_vocabularies.json (hot-reloaded).

_NOTE_KEY = re.compile(r"^([A-Za-z_]+?)(\d+)$")
_STRING_FAMILIES = ("Status_name", "Serie_type", "Department_name")


def _resolve_family(family: str, raw_value: Any) -> Any:
    """Same dispatch as entity.plan_entity_resolutions, so a note never disagrees with the substitution."""
    if family == "Movie_genre":
        return resolve_movie_genre(raw_value)
    if family == "Serie_genre":
        return resolve_serie_genre(raw_value)
    if family == "Technical_format":
        return resolve_technical(raw_value)
    if family == "Reception_label":
        return resolve_reception_label(raw_value)
    if family in WIKIPEDIA_FACT_ENTITIES:
        return resolve_wikipedia_fact(family, raw_value)
    if family in _STRING_FAMILIES:
        return resolve(family, raw_value)
    return None


def _family_of(prefix: str) -> str | None:
    if prefix in ("Movie_genre", "Serie_genre", "Technical_format", "Reception_label") or prefix in _STRING_FAMILIES:
        return prefix
    return prefix if prefix in WIKIPEDIA_FACT_ENTITIES else None


def _hint_for(family: str, value_label: str, value_id: Any, word: str, placeholder: str) -> str:
    """The first declared hint of the family whose value (label or id) and optional word pattern match."""
    rules = (_ALIASES_RAW.get(family) or {}).get("sql_hints") or []
    if not isinstance(rules, list):
        return ""
    label_norm = _normalize(str(value_label).replace("_", " "))
    word_norm = _normalize(word)
    for rule in rules:
        if not isinstance(rule, dict) or not rule.get("hint"):
            continue
        target = rule.get("value")
        if target is None:
            continue
        if _normalize(str(target).replace("_", " ")) != label_norm and str(target) != str(value_id):
            continue
        pattern = rule.get("word_pattern")
        if pattern:
            try:
                if not re.search(pattern, word_norm):
                    continue
            except re.error:
                continue
        return str(rule["hint"]).replace("{placeholder}", placeholder)
    return ""


# A question that is only a role and a name ("Cinematographer Darius Khondji", "Directeur de la
# photographie Darius Khondji", anonymized "{{Department_name1}} {{Person_name1}}") asks for the
# person. The prompt says so, but the rule on a person named with no verb (their films, read through
# KNOWN_FOR_DEPARTMENT) still won in French: on 2026-12-15 the French form listed his 46 Camera films
# in 3 runs of 6 on violet with the prompt rule alone. The shape is fixed, so it is detected here and
# the role's note carries the person-search instruction, which outranks any other hint of the value.
_ROLE_NAME_ONLY = re.compile(
    r"^\W*(?:\{\{(Department_name\d+)\}\}\W*\{\{Person_name\d+\}\}"
    r"|\{\{Person_name\d+\}\}\W*\{\{(Department_name\d+)\}\})\W*$"
)
_ROLE_NAME_ONLY_HINT = (
    "the question is only this role and a person's name, so it asks for the person: the Persons query "
    "on PERSON_NAME alone, with no join to T_WC_T2S_PERSON_MOVIE and no department or job filter; "
    "{placeholder} is left out of the SQL."
)


def _role_name_only_key(question: Any) -> str | None:
    """The Department_name key when the anonymized question is only a role and a person, else None."""
    if not isinstance(question, str):
        return None
    m = _ROLE_NAME_ONLY.match(question.strip())
    return (m.group(1) or m.group(2)) if m else None


def placeholder_notes(entity_extraction: Any) -> list[dict[str, Any]]:
    """One note per closed-vocabulary placeholder of the extraction that resolves.

    Returns [{"placeholder", "family", "value", "id", "word", "hint"}] in extraction order;
    an unresolved value gets no note (the resolver will leave it to the raw fallback anyway).
    """
    notes: list[dict[str, Any]] = []
    if not isinstance(entity_extraction, dict):
        return notes
    for key, raw in entity_extraction.items():
        if not isinstance(key, str):
            continue
        m = _NOTE_KEY.match(key)
        if not m:
            continue
        family = _family_of(m.group(1))
        if family is None:
            continue
        word = "" if raw is None else str(raw).strip()
        if not word:
            continue
        try:
            resolved = _resolve_family(family, word)
        except Exception:
            resolved = None
        if resolved is None:
            continue
        if isinstance(resolved, int):
            label = (_LABELS.get(family) or {}).get(resolved) or str(resolved)
            value_id = resolved
        else:
            label = str(resolved)
            value_id = None
        placeholder = "{{" + key + "}}"
        notes.append({
            "placeholder": placeholder, "family": family, "value": label, "id": value_id,
            "word": word, "hint": _hint_for(family, label, value_id, word, placeholder),
        })
    role_key = _role_name_only_key(entity_extraction.get("question"))
    if role_key:
        for n in notes:
            if n["placeholder"] == "{{" + role_key + "}}":
                n["hint"] = _ROLE_NAME_ONLY_HINT.replace("{placeholder}", n["placeholder"])
    return notes


def format_notes_for_prompt(notes: list[dict[str, Any]]) -> str:
    """The block appended after the question in the text-to-SQL prompt ("" when no note)."""
    if not notes:
        return ""
    lines = ["Placeholder values (resolved from the database before writing the SQL; keep the placeholders in the SQL as usual):"]
    for n in notes:
        ident = f" (id {n['id']})" if n.get("id") is not None else ""
        line = f"- {n['placeholder']} = {n['family']} {n['value']}{ident}, user word \"{n['word']}\""
        if n.get("hint"):
            line += f". SQL: {n['hint']}"
        lines.append(line)
    return "\n".join(lines)


def notes_cache_suffix(notes: list[dict[str, Any]]) -> str:
    """Suffix that keys the anonymized-question cache on the values ("" when no note).

    The anonymized cache is looked up before generation with the anonymized text as key, so
    without it the SQL written for "{{Technical_format1}}" = 3D would be served for black
    and white. The user's word joins the key only when a hint depends on it.
    """
    if not notes:
        return ""
    parts = []
    for n in notes:
        token = f"{n['placeholder'].strip('{}')}={n['id'] if n.get('id') is not None else n['value']}"
        if n.get("hint"):
            token += "+hint"
        parts.append(token)
    return " [values: " + "; ".join(parts) + "]"


def strip_notes_cache_suffix(question: Any) -> Any:
    """The anonymized question without the cache suffix, as stored rows may carry it."""
    if not isinstance(question, str):
        return question
    i = question.rfind(" [values: ")
    return question[:i] if i >= 0 and question.endswith("]") else question
