# MCP Integration Guide — Text-to-SQL FastAPI

## Overview

This document describes how to expose a FastAPI text-to-SQL API as a remote MCP (Model Context Protocol) server, making it available across all Claude clients (web, desktop, mobile) without any local installation.

The architecture relies on two layers:
- A **search endpoint** that accepts natural language questions and returns a result set
- **Entity endpoints** that return full details for a specific entity by ID

Claude acts as the orchestrator: it calls `sql_search` to find matching entities, then calls entity-specific tools to fetch full details when needed.

---

## 1. Add a Remote MCP Endpoint to Your Existing FastAPI App

Since your FastAPI is already served over HTTPS via Nginx on your VPS, you only need to mount an MCP endpoint on your existing app. No new Docker container, no new Nginx config, no new port.

Install the MCP SDK:

```bash
pip install fastmcp httpx
```

Mount the MCP server on your existing FastAPI app:

```python
from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi.responses import JSONResponse
from fastmcp import FastMCP
import httpx
import json
import os

# 1. Instantiate MCP, behind the GitHub OAuth proxy and the login allowlist (section 6).
#    stateless_http is passed to http_app(), not to the constructor
mcp = FastMCP("text2sql", auth=mcp_auth.build_auth_provider(), middleware=mcp_auth.build_middleware())
mcp_app = mcp.http_app(stateless_http=True)

# 2. Pass mcp_app.lifespan to FastAPI so FastMCP lifecycle hooks run correctly
app = FastAPI(title="Text2SQL API", version=strapiversion,
              description="Text2SQL API for text to SQL query conversion",
              lifespan=mcp_app.lifespan)

API_PORT = _read_api_port()   # API_PORT from this instance's .env, required (FASTAPI-TEXT2SQL-412)
_api_keys_raw = os.getenv("API_KEYS") or os.getenv("API_KEY", "")
_api_keys_first = next((k.strip() for k in _api_keys_raw.split(",") if k.strip()), "")
MCP_INTERNAL_API_KEY = os.getenv("MCP_INTERNAL_API_KEY", _api_keys_first)
MCP_INTERNAL_BASE_URL = os.getenv(
    "MCP_INTERNAL_BASE_URL",
    f"http://127.0.0.1:{API_PORT}"
)

# --- MCP Tools ---

@mcp.tool(name="sql_search")
async def _mcp_sql_search(
    question: str = "",
    ui_language: str = "en",
    # The picture-based search (FASTAPI-TEXT2SQL-114). A STRING, never bytes: this server is
    # JSON only, so the image is deposited on POST /uploads/vision first and only its name
    # travels here. `question` is therefore optional: a photo can be sent alone.
    image_ref: str = "",
    # One selector per LLM task in the pipeline (FASTAPI-TEXT2SQL-232, -114; the
    # single-value one went with its task, -331).
    llm_model_entity_extraction: str = "default",
    llm_model_text2sql: str = "default",
    llm_model_complex: str = "default",
    llm_model_result_entity: str = "default",
    llm_model_vision: str = "default",
) -> str:
    """
    Query the cinema and TV database in natural language, or from a deposited image.

    Covers movies, TV series, persons (actors, directors, writers, crew),
    production companies, TV networks, topics (themes), characters (the roles, and the best-known ones as answers),
    curated lists (rankings, canons), collections (trilogies, sagas, universes, franchises),
    film movements, technical formats (sound systems, color/film/sound technologies,
    film formats), person groups, causes of death, awards, nominations, and locations
    (narrative or filming).

    The result returns rows with entity IDs and key fields (title, release date,
    IMDb rating, poster path), plus a plain-language `answer` field generated in
    the requested `ui_language`. Use the entity tools below to fetch full details.

    For precise field knowledge (column names, value ranges, genre codes) read
    the resource context://database-scope before formulating complex questions.

    Data coverage: ~620k movies, ~88k TV series, ~890k persons. Up to early 2024.
    Links: link entity names to their page on the public catalogue ({lang} = en or fr):
    Movie IDs       → <MCP_ENTITY_LINK_BASE_URL>/{lang}/movie.php?movieid={ID_MOVIE}
    Series IDs      → <MCP_ENTITY_LINK_BASE_URL>/{lang}/serie.php?serieid={ID_SERIE}
    ... one line per entity type (17), built at startup by _mcp_entity_links_doc() in main.py
    """
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(
                f"{MCP_INTERNAL_BASE_URL}/search/text2sql",
                json={"question": question, "ui_language": ui_language},
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_movie")
async def _mcp_get_movie(id: int) -> str:
    """Get all fields for a movie (title, release date, runtime, budget, revenue, ratings,
    plot, IMDb/Wikidata IDs, aspect ratio, color/B&W/silent flags) plus embedded relations:
    cast, crew, genre codes, production companies, production countries, spoken languages,
    topics, collections, movements, technicals, awards, and nominations. id = TMDb ID_MOVIE."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/movies/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_series")
async def _mcp_get_series(id: int) -> str:
    """Get all fields for a TV series (title, first/last air date, number of seasons and
    episodes, ratings, status, Wikidata/IMDb IDs) plus embedded relations: cast, crew,
    genre codes, companies, networks, production countries, spoken languages, topics,
    collections, movements, awards, and nominations. id = TMDb ID_SERIE."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/series/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_season")
async def _mcp_get_season(id_serie: int, season_number: int) -> str:
    """Get all fields for one season of a TV series plus its episodes, cast, crew, images,
    videos and Wikipedia block. Keyed by (id_serie, season_number): SEASON_NUMBER comes from
    the `seasons` array of get_series. The season IMDB_RATING is derived (mean of its rated
    episodes), never an IMDb figure. A season outside the scope returns
    {"error": ..., "status_code": 404}."""
    return await _mcp_get(f"/seasons/{id_serie}/{season_number}")

@mcp.tool(name="get_episode")
async def _mcp_get_episode(id_serie: int, season_number: int, episode_number: int) -> str:
    """Get all fields for one episode plus its cast, crew, stills, videos and Wikipedia
    block. Keyed by (id_serie, season_number, episode_number): EPISODE_NUMBER comes from the
    `episodes` array of get_season. An episode outside the scope returns
    {"error": ..., "status_code": 404}."""
    return await _mcp_get(f"/episodes/{id_serie}/{season_number}/{episode_number}")

@mcp.tool(name="get_person")
async def _mcp_get_person(id: int) -> str:
    """Get all fields for a person (name, biography, birth/death dates, gender, country of
    birth, known-for department, IMDb/Wikidata IDs, popularity) plus embedded filmography
    split by role: movie_cast, movie_crew, series_cast, series_crew, groups, deaths,
    awards, and nominations. id = TMDb ID_PERSON."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/persons/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_collection")
async def _mcp_get_collection(id: int) -> str:
    """Get all fields for a named collection (trilogy, saga, universe, franchise) plus member
    movies and TV series ordered by their position in the collection. id = ID_T2S_COLLECTION."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/collections/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_topic")
async def _mcp_get_topic(id: int) -> str:
    """Get all fields for a topic (theme, keyword) plus linked
    movies and TV series ordered by their position in the topic. id = ID_TOPIC."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/topics/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_list")
async def _mcp_get_list(id: int) -> str:
    """Get all fields for a named curated list (e.g. AFI Top 100, Criterion Collection)
    plus member movies and TV series ordered by their position. id = ID_T2S_LIST."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/lists/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_movement")
async def _mcp_get_movement(id: int) -> str:
    """Get all fields for a film movement or style (e.g. French New Wave, Neo-Noir) plus
    associated movies and TV series ordered by their position. id = ID_MOVEMENT."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/movements/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_technical")
async def _mcp_get_technical(id: int) -> str:
    """Get all fields for a technical format (sound system, color/film/sound technology,
    or film format — e.g. Dolby, Technicolor, 70mm, IMAX, Cinemascope) plus associated
    movies and sibling technicals sharing the same TECHNICAL_TYPE. id = ID_TECHNICAL."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/technicals/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_genre")
async def _mcp_get_genre(id: int) -> str:
    """Get a movie / TV genre from the closed vocabulary (T_WC_TMDB_GENRE) plus its
    member movies and TV series ordered best-rated first. id = ID_GENRE, the TMDb
    genre code (e.g. 28 = Action, 878 = Science Fiction, 18 = Drama)."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/genres/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_group")
async def _mcp_get_group(id: int) -> str:
    """Get all fields for a person group (organization, club, musical group) plus
    associated persons ordered by their position. id = ID_GROUP."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/groups/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_death")
async def _mcp_get_death(id: int) -> str:
    """Get all fields for a cause or circumstance of death plus associated persons
    ordered by their position. id = ID_DEATH."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/deaths/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_award")
async def _mcp_get_award(id: int) -> str:
    """Get all fields for an award plus associated movies, TV series, and persons.
    id = ID_AWARD."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/awards/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_nomination")
async def _mcp_get_nomination(id: int) -> str:
    """Get all fields for an award nomination plus associated movies, TV series, and persons.
    id = ID_NOMINATION."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/nominations/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_company")
async def _mcp_get_company(id: int) -> str:
    """Get all fields for a production company plus associated movies and TV series.
    id = ID_COMPANY."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/companies/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_network")
async def _mcp_get_network(id: int) -> str:
    """Get all fields for a TV network plus associated TV series. id = ID_NETWORK."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/networks/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="get_location")
async def _mcp_get_location(id: int) -> str:
    """Get all fields for a location by ID_LOCATION plus the movies and series linked to
    it, each carrying LOCATION_ROLE, 'narrative' or 'filming'."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                f"{MCP_INTERNAL_BASE_URL}/locations/{id}",
                headers={"X-API-Key": MCP_INTERNAL_API_KEY},
            )
            r.raise_for_status()
            return r.text
    except Exception as e:
        return json.dumps({"error": str(e)})

@mcp.tool(name="list_samples")
async def _mcp_list_samples(ui_language: str = "en") -> str:
    """List the curated tree of suggested sample questions for the cinema/TV database.
    Returns nested categories (DESCRIPTION localized to ui_language) whose leaves are
    sample questions (QUESTION, localized) suitable for feeding to sql_search. Each
    sample also carries an `assertion` (ground-truth spec) and a `simulated_result`
    previewing the expected answer (hydrated entity rows / scalar / count expectation).
    Categories with no question in their subtree are omitted. ui_language is "en"
    (default) or "fr"."""
    return await _mcp_get("/samples", ui_language)

# --- Mount (authentication: section 6, mcp_auth.py) ---

# Mount at "" (not "/mcp") to avoid double /mcp/mcp path
# Nginx proxies /mcp → FastAPI; FastAPI sees /mcp/… paths; FastMCP handles them
app.mount("", mcp_app)
```

Your MCP server is then reachable at:

```
https://yourdomain.com/mcp
```

---

## 2. Entity Endpoints

Each entity endpoint returns all properties for a given entity ID, including embedded relations (cast, crew, filmography). Join tables such as casting and crew are never exposed as standalone endpoints — they are embedded in their parent entity response.

### Endpoint map

| Endpoint | Returns |
|---|---|
| `GET /movies/{id}` | All movie fields + cast, crew, genres, companies, topics, collections, movements, based_on (source works, each with ID_SOURCE_WORK), locations (each with ID_LOCATION and LOCATION_ROLE 'narrative' / 'filming', narrative first), technicals, awards, nominations |
| `GET /series/{id}` | All series fields + cast, crew, genres, companies, networks, topics, collections, movements, based_on, locations (each with ID_LOCATION and LOCATION_ROLE, narrative first), awards, nominations |
| `GET /persons/{id}` | All person fields + movie_cast, movie_crew, series_cast, series_crew, groups, deaths, awards, nominations |
| `GET /collections/{id}` | Collection fields + member movies and series ordered by position |
| `GET /topics/{id}` | Topic fields + linked movies and series ordered by position |
| `GET /lists/{id}` | List fields + member movies and series ordered by position |
| `GET /movements/{id}` | Movement fields + associated movies and series |
| `GET /technicals/{id}` | Technical-format fields + associated movies and sibling technicals sharing the same TECHNICAL_TYPE |
| `GET /genres/{id}` | Genre fields (closed vocabulary, ID_GENRE = TMDb genre code) + member movies and TV series |
| `GET /groups/{id}` | Group fields + associated persons + the group's works (movies, series) with MEMBER_COUNT, MEMBER_SHARE, IS_GROUP_CREDITED, CREDIT_KINDS, MEMBER_NAMES |
| `GET /deaths/{id}` | Death/cause fields + associated persons |
| `GET /awards/{id}` | Award fields + associated movies, series, and persons |
| `GET /nominations/{id}` | Nomination fields + associated movies, series, and persons |
| `GET /companies/{id}` | Company fields + associated movies and series |
| `GET /networks/{id}` | Network fields + associated TV series |
| `GET /locations/{id}` | Location fields + movies and series, each tagged with LOCATION_ROLE ('narrative' / 'filming') |
| `GET /sourceworks/{id}` | Source work fields (what movies and series are based on) + `source_entity` (the T2S movie / series the source is, or null) + adapted movies and series, oldest first. MCP tool `get_source_work` |
| `GET /characters/{id}` | Character fields + movies and series (each with its performers), persons who play it, `versions` (the Wikidata items folded into it, with their best-known works), `character_collection`, `portrayed_person`. MCP tool `get_character` |

The guiding principle: **one tool call should answer one user intent**. If Claude needs two tool calls to answer a simple question, the entity design is too granular.

### Embedded-list pagination

Each entity endpoint paginates its embedded **related-entity lists** (cast, crew, movies, series, persons, siblings, episodes, seasons, …). By default the tool returns every list capped to its first page (`rows_per_page` rows, default 50, max 200) and a top-level `pagination` object reporting each list's `{ total, page, rows_per_page, returned }`. To drill into one list, the `get_*` tools accept three optional arguments — `collection` (the list's field name, e.g. `"movie_cast"`), `page`, and `rows_per_page` — forwarded as query params (`?collection=movie_cast&page=2`). When `collection` is set, the endpoint returns a lean payload containing only that list's requested page plus its `pagination` entry (the base entity and other lists are omitted). Image arrays, `videos`, and Wikipedia arrays are never paginated. Calling a tool without these arguments is unchanged.

The same 16 tools that return `wikipedia_content` take `wikipedia_format`: `"md"` serves each section as Markdown (tables, lists, links as Wikipedia URLs) with its footnotes in `references`, the default `"text"` is unchanged. They also return six paginated lists built from the links between Wikipedia articles: `mentions_persons` / `mentions_movies` / `mentions_series` (what the entity's article links to) and `mentioned_in_persons` / `mentioned_in_movies` / `mentioned_in_series` (whose article links to the entity). See README.md, section 3.

---

## 3. Sample JSON Responses

### sql_search — result set

The response from `POST /search/text2sql` contains the full pipeline trace alongside the result rows.

```json
{
  "question": "best Scorsese films",
  "question_hashed": "a9f3b2d4e5c6...",
  "sql_query": "SELECT DISTINCT T_WC_T2S_MOVIE.ID_MOVIE, T_WC_T2S_MOVIE.MOVIE_TITLE, T_WC_T2S_MOVIE.DAT_RELEASE, T_WC_T2S_MOVIE.ID_IMDB, T_WC_T2S_MOVIE.IMDB_RATING, T_WC_T2S_MOVIE.IMDB_RATING_WEIGHTED, T_WC_T2S_MOVIE.POSTER_PATH FROM T_WC_T2S_MOVIE JOIN T_WC_T2S_PERSON_MOVIE ON T_WC_T2S_PERSON_MOVIE.ID_MOVIE = T_WC_T2S_MOVIE.ID_MOVIE JOIN T_WC_T2S_PERSON ON T_WC_T2S_PERSON_MOVIE.ID_PERSON = T_WC_T2S_PERSON.ID_PERSON WHERE T_WC_T2S_PERSON.PERSON_NAME = 'Martin Scorsese' AND T_WC_T2S_PERSON_MOVIE.CREDIT_TYPE = 'crew' ORDER BY T_WC_T2S_MOVIE.IMDB_RATING_WEIGHTED DESC",
  "sql_query_anonymized": "SELECT DISTINCT T_WC_T2S_MOVIE.ID_MOVIE, ... WHERE T_WC_T2S_PERSON.PERSON_NAME = '{{Person_name1}}' AND T_WC_T2S_PERSON_MOVIE.CREDIT_TYPE = 'crew' ORDER BY T_WC_T2S_MOVIE.IMDB_RATING_WEIGHTED DESC",
  "justification": "Searching for movies with {{Person_name1}} as a crew member, ordered by adjusted IMDb rating.",
  "justification_anonymized": "Searching for movies with {{Person_name1}} as a crew member, ordered by adjusted IMDb rating.",
  "error": "",
  "entity_extraction": { "Person_name1": "Martin Scorsese" },
  "question_anonymized": "best {{Person_name1}} films",
  "entity_extraction_processing_time": 0.42,
  "text2sql_processing_time": 1.85,
  "embeddings_processing_time": 0.0,
  "embeddings_cache_search_time": 0.0,
  "query_execution_time": 0.08,
  "total_processing_time": 2.41,
  "page": 1,
  "llm_defined_limit": null,
  "llm_defined_offset": null,
  "limit": 50,
  "offset": 0,
  "rows_per_page": 50,
  "cached_exact_question": false,
  "cached_anonymized_question": false,
  "cached_anonymized_question_embedding": false,
  "ambiguous_question_for_text2sql": false,
  "llm_model_entity_extraction": "gpt-6-sol",
  "llm_model_text2sql": "gpt-6-sol",
  "llm_model_complex": "gpt-6.1-sol",
  "llm_model_result_entity": "gpt-6-luna",
  "llm_model_answer_single_value": "",
  "api_version": "1.1.19",
  "messages": [
    { "position": 1, "text": "Attempting to retrieve exact question from cache." },
    { "position": 2, "text": "Exact question not found in cache." },
    { "position": 3, "text": "Calling entity extraction." }
  ],
  "result": [
    { "index": 0, "data": { "ID_MOVIE": 769, "MOVIE_TITLE": "GoodFellas", "DAT_RELEASE": "1990-09-12", "ID_IMDB": "tt0099685", "IMDB_RATING": 8.7, "IMDB_RATING_WEIGHTED": 8.5, "POSTER_PATH": "/aKuFiU82s5ISJpGZp7YkIr3kCUd.jpg" } },
    { "index": 1, "data": { "ID_MOVIE": 423, "MOVIE_TITLE": "The Departed", "DAT_RELEASE": "2006-10-05", "ID_IMDB": "tt0407887", "IMDB_RATING": 8.5, "IMDB_RATING_WEIGHTED": 8.2, "POSTER_PATH": "/nT97ifVT2J1yMQmeq20Qblg61T.jpg" } }
  ]
}
```

### get_movie — full entity with embedded relations

```json
{
  "ID_MOVIE": 27205,
  "MOVIE_TITLE": "Inception",
  "DAT_RELEASE": "2010-07-16",
  "RELEASE_YEAR": 2010,
  "RELEASE_MONTH": 7,
  "RELEASE_DAY": 16,
  "ID_IMDB": "tt1375666",
  "ID_WIKIDATA": "Q25188",
  "POSTER_PATH": "/9gk7adHYeDvHkCSEqAvQNLV5Uge.jpg",
  "BACKDROP_PATH": "/s3TBrRGB1iav7gFOCNx3H31MoES.jpg",
  "POPULARITY": 58.3,
  "ORIGINAL_LANGUAGE": "en",
  "STATUS": "Released",
  "BUDGET": 160000000,
  "RUNTIME": 148,
  "REVENUE": 836848102,
  "TAGLINE": "Your mind is the scene of the crime.",
  "VIDEO": 0,
  "VOTE_AVERAGE": 8.4,
  "VOTE_COUNT": 35789,
  "IS_COLOR": 1,
  "IS_BLACK_AND_WHITE": 0,
  "IS_SILENT": 0,
  "IS_MOVIE": 1,
  "IS_DOCUMENTARY": 0,
  "IS_SHORT_FILM": 0,
  "IMDB_RATING": 8.8,
  "IMDB_RATING_WEIGHTED": 8.7,
  "WIKIDATA_TITLE": "Inception",
  "ALIASES": null,
  "PLEX_MEDIA_KEY": null,
  "ID_CRITERION": null,
  "ID_CRITERION_SPINE": null,
  "INSTANCE_OF": "film",
  "cast": [
    { "ID_PERSON": 6193, "PERSON_NAME": "Leonardo DiCaprio", "CREDIT_TYPE": "cast", "CAST_CHARACTER": "Cobb", "CREW_DEPARTMENT": null, "DISPLAY_ORDER": 1 },
    { "ID_PERSON": 24045, "PERSON_NAME": "Joseph Gordon-Levitt", "CREDIT_TYPE": "cast", "CAST_CHARACTER": "Arthur", "CREW_DEPARTMENT": null, "DISPLAY_ORDER": 2 }
  ],
  "crew": [
    { "ID_PERSON": 525, "PERSON_NAME": "Christopher Nolan", "CREDIT_TYPE": "crew", "CAST_CHARACTER": null, "CREW_DEPARTMENT": "Directing", "DISPLAY_ORDER": 1 },
    { "ID_PERSON": 749, "PERSON_NAME": "Hans Zimmer", "CREDIT_TYPE": "crew", "CAST_CHARACTER": null, "CREW_DEPARTMENT": "Sound", "DISPLAY_ORDER": 2 }
  ],
  "genres": [28, 878, 12],
  "companies": [
    { "ID_COMPANY": 9996, "COMPANY_NAME": "Syncopy" },
    { "ID_COMPANY": 174, "COMPANY_NAME": "Warner Bros. Pictures" }
  ],
  "production_countries": ["US", "GB"],
  "origin_countries": ["US"],
  "spoken_languages": ["en", "ja", "fr"],
  "topics": [],
  "collections": [],
  "movements": [],
  "technicals": [
    { "ID_TECHNICAL": 29, "DESCRIPTION": "imax", "DESCRIPTION_FR": null, "TECHNICAL_TYPE": "sound_system", "WIKIPEDIA_IMAGE_PATH": null, "IMDB_RATING_WEIGHTED": null, "POPULARITY": null },
    { "ID_TECHNICAL": 69, "DESCRIPTION": "2.35", "DESCRIPTION_FR": null, "TECHNICAL_TYPE": "aspect_ratio", "WIKIPEDIA_IMAGE_PATH": null, "IMDB_RATING_WEIGHTED": null, "POPULARITY": null }
  ],
  "awards": [],
  "nominations": []
}
```

### get_person — biography + filmography by role

```json
{
  "ID_PERSON": 525,
  "PERSON_NAME": "Christopher Nolan",
  "ID_IMDB": "nm0634240",
  "ID_WIKIDATA": "Q25191",
  "BIOGRAPHY": "Christopher Edward Nolan CBE is a British-American filmmaker...",
  "BIRTH_YEAR": 1970,
  "BIRTH_MONTH": 7,
  "BIRTH_DAY": 30,
  "DEATH_YEAR": null,
  "DEATH_MONTH": null,
  "DEATH_DAY": null,
  "GENDER": 2,
  "PROFILE_PATH": "/xuAIuYSmsUzKlUMBFGVZaWsY3DZ.jpg",
  "COUNTRY_OF_BIRTH": "gb",
  "POPULARITY": 28.4,
  "KNOWN_FOR_DEPARTMENT": "Directing",
  "WIKIDATA_NAME": "Christopher Nolan",
  "ALIASES": null,
  "INSTANCE_OF": "human",
  "movie_cast": [],
  "movie_crew": [
    { "ID_MOVIE": 27205, "MOVIE_TITLE": "Inception", "DAT_RELEASE": "2010-07-16", "IMDB_RATING_WEIGHTED": 8.7, "CREDIT_TYPE": "crew", "CAST_CHARACTER": null, "CREW_DEPARTMENT": "Directing", "DISPLAY_ORDER": 1 },
    { "ID_MOVIE": 157336, "MOVIE_TITLE": "Interstellar", "DAT_RELEASE": "2014-11-05", "IMDB_RATING_WEIGHTED": 8.4, "CREDIT_TYPE": "crew", "CAST_CHARACTER": null, "CREW_DEPARTMENT": "Directing", "DISPLAY_ORDER": 1 }
  ],
  "series_cast": [],
  "series_crew": [],
  "groups": [],
  "deaths": [],
  "awards": [],
  "nominations": []
}
```

---

## 4. Tool Documentation — Layer 1 (Docstrings) and Layer 2 (Resources)

Claude determines whether to call a tool based solely on its docstring. The docstring is the primary documentation layer — it is always loaded at the start of every conversation.

### Layer 1 — Tool docstrings

Each docstring should include:

- **What entities are covered** — so Claude knows what is queryable
- **Example question types** — reduces ambiguity on edge cases
- **Explicit exclusions** — prevents wasted calls on out-of-scope questions
- **Data coverage and cutoff date** — Claude won't assume real-time data
- **Output format hints** — Claude formats responses correctly
- **URL patterns for IDs** — Claude builds correct hyperlinks
- **Pointer to the resource** — Claude knows where to get deeper context

### Layer 2 — MCP Resource (semantic schema)

The resource is not loaded automatically. Claude reads it when the docstring points to it or when the user asks a complex question requiring precise field knowledge. It should contain a semantic description of entities and their properties — not the raw SQL DDL.

```python
@mcp.resource("context://database-scope")
async def _mcp_database_scope() -> str:
    return """
    # Cinema & TV Database — Entity Reference

    ## Movie (T_WC_T2S_MOVIE)
    ID_MOVIE (TMDb ID), MOVIE_TITLE, DAT_RELEASE, RELEASE_YEAR, RELEASE_MONTH, RELEASE_DAY,
    RUNTIME (minutes), VOTE_AVERAGE (0-10), VOTE_COUNT, IMDB_RATING, IMDB_RATING_WEIGHTED,
    REVENUE (USD, 0 when unknown), BUDGET (USD, 0 when unknown), ORIGINAL_LANGUAGE (2-letter),
    STATUS (Released / Post Production / In Production / Planned / Rumored / Canceled),
    TAGLINE, POSTER_PATH, BACKDROP_PATH, VIDEO (1 if video release),
    IS_MOVIE (1/0), IS_DOCUMENTARY (1/0), IS_SHORT_FILM (1/0),
    IS_COLOR (1/0), IS_BLACK_AND_WHITE (1/0), IS_SILENT (1/0),
    ID_IMDB (tt...), ID_WIKIDATA (Q...), ID_CRITERION, ID_CRITERION_SPINE,
    ALIASES
    (Aspect ratios are not filtered on the movie row; they live as rows in
    T_WC_T2S_TECHNICAL with TECHNICAL_TYPE='aspect_ratio' and are linked
    many-to-many through T_WC_T2S_MOVIE_TECHNICAL, matching how all other
    technical attributes are modeled.)

    ## TV Series (T_WC_T2S_SERIE)
    ID_SERIE (TMDb ID), SERIE_TITLE, DAT_FIRST_AIR, DAT_LAST_AIR,
    FIRST_AIR_YEAR, LAST_AIR_YEAR, NUMBER_OF_SEASONS, NUMBER_OF_EPISODES,
    VOTE_AVERAGE, VOTE_COUNT, IMDB_RATING, IMDB_RATING_WEIGHTED,
    ORIGINAL_LANGUAGE, STATUS, TAGLINE,
    SERIE_TYPE (Scripted / Miniseries / Documentary / Reality / News / Talk Show / Video),
    ID_IMDB, ID_WIKIDATA, ALIASES, PLEX_MEDIA_KEY

    ## Person (T_WC_T2S_PERSON)
    ID_PERSON (TMDb ID), PERSON_NAME, BIOGRAPHY,
    BIRTH_YEAR, BIRTH_MONTH, BIRTH_DAY, DEATH_YEAR, DEATH_MONTH, DEATH_DAY,
    GENDER (1=female, 2=male), COUNTRY_OF_BIRTH (2-letter lowercase),
    KNOWN_FOR_DEPARTMENT (Acting / Directing / Writing / Production / ...),
    POPULARITY, PROFILE_PATH, ID_IMDB (nm...), ID_WIKIDATA, ALIASES

    ## Relationships — Movie
    - Cast/Crew: PERSON ↔ MOVIE via T_WC_T2S_PERSON_MOVIE
        CREDIT_TYPE = 'cast' → CAST_CHARACTER, DISPLAY_ORDER
        CREDIT_TYPE = 'crew' → CREW_DEPARTMENT, DISPLAY_ORDER
        CREW_DEPARTMENT values: Art, Camera, Costume & Make-Up, Crew, Directing,
          Editing, Lighting, Production, Sound, Visual Effects, Writing
    - Genres: T_WC_T2S_MOVIE_GENRE.ID_GENRE (INT)
        28 Action, 12 Adventure, 16 Animation, 35 Comedy, 80 Crime,
        18 Drama, 10751 Family, 14 Fantasy, 36 History, 27 Horror,
        10402 Music, 9648 Mystery, 10749 Romance, 878 Sci-Fi,
        53 Thriller, 10752 War, 37 Western, 10770 TV Movie, 99 Documentary
    - Companies: T_WC_T2S_MOVIE_COMPANY → T_WC_T2S_COMPANY
    - Production countries: T_WC_T2S_MOVIE_PRODUCTION_COUNTRY (COUNTRY_CODE 2-letter upper)
    - Spoken languages: T_WC_T2S_MOVIE_SPOKEN_LANGUAGE (SPOKEN_LANGUAGE 2-letter lower)
    - Technical specs: T_WC_T2S_MOVIE_TECHNICAL (ID_TECHNICAL 1-56, see prompt for codes)
    - Topics: T_WC_T2S_MOVIE_TOPIC → T_WC_T2S_TOPIC (DISPLAY_ORDER)
    - Collections: T_WC_T2S_MOVIE_COLLECTION → T_WC_T2S_COLLECTION (DISPLAY_ORDER)
    - Movements: T_WC_T2S_MOVIE_MOVEMENT → T_WC_T2S_MOVEMENT (DISPLAY_ORDER)
    - Lists: T_WC_T2S_MOVIE_LIST → T_WC_T2S_LIST (DISPLAY_ORDER)
    - Awards: T_WC_T2S_MOVIE_AWARD → T_WC_T2S_AWARD (DISPLAY_ORDER)
        one row per win, AWARD_YEAR = year of the win (ceremony year for Oscars and Césars, NULL if unknown)
    - Nominations: T_WC_T2S_MOVIE_NOMINATION → T_WC_T2S_NOMINATION (DISPLAY_ORDER)
    - Locations: T_WC_T2S_MOVIE_LOCATION → T_WC_T2S_LOCATION
        LOCATION_ROLE = 'narrative' (the story happens there) or 'filming' (shot there)

    ## Relationships — TV Series
    Same structure as movies with T_WC_T2S_SERIE_* equivalents for all join tables.
    Additional: T_WC_T2S_SERIE_NETWORK → T_WC_T2S_NETWORK
    Additional CREW_DEPARTMENT for series: Creator

    ## Relationships — Person
    - Movie credits: T_WC_T2S_PERSON_MOVIE (CREDIT_TYPE, CAST_CHARACTER, CREW_DEPARTMENT)
    - Series credits: T_WC_T2S_PERSON_SERIE (CREDIT_TYPE, CAST_CHARACTER, CREW_DEPARTMENT, CREW_JOB)
    - Groups: T_WC_T2S_PERSON_GROUP → T_WC_T2S_GROUP
    - Causes of death: T_WC_T2S_PERSON_DEATH → T_WC_T2S_DEATH
    - Awards: T_WC_T2S_PERSON_AWARD → T_WC_T2S_AWARD
        one row per win: AWARD_YEAR, ID_MOVIE_FOR / ID_SERIE_FOR = the work the person won it for
    - Nominations: T_WC_T2S_PERSON_NOMINATION → T_WC_T2S_NOMINATION

    ## Other Entities
    - T_WC_T2S_COLLECTION: COLLECTION_NAME, OVERVIEW, MOVIE_COUNT, SERIE_COUNT,
        IMDB_RATING, IMDB_RATING_WEIGHTED, POSTER_PATH
    - T_WC_T2S_TOPIC: TOPIC_NAME, TOPIC_TYPE, TOPIC_SOURCE, LANG,
        IMDB_RATING, IMDB_RATING_WEIGHTED, POSTER_PATH
    - T_WC_T2S_LIST: LIST_NAME, OVERVIEW, LIST_TYPE, MOVIE_COUNT, SERIE_COUNT,
        IMDB_RATING, IMDB_RATING_WEIGHTED, POSTER_PATH
    - T_WC_T2S_MOVEMENT: MOVEMENT_NAME, OVERVIEW, MOVIE_COUNT, SERIE_COUNT,
        IMDB_RATING, IMDB_RATING_WEIGHTED, POSTER_PATH
    - T_WC_T2S_TECHNICAL: DESCRIPTION, DESCRIPTION_FR, TECHNICAL_TYPE, OVERVIEW,
        MOVIE_COUNT, WIKIPEDIA_IMAGE_PATH, IMDB_RATING, IMDB_RATING_WEIGHTED, POPULARITY
        TECHNICAL_TYPE values: sound_system, color_technology, film_technology,
        sound_technology, film_format
    - T_WC_T2S_GROUP: GROUP_NAME, GROUP_TYPE, OVERVIEW, PERSON_COUNT, POPULARITY
        A group's works: T_WC_T2S_GROUP_MOVIE / T_WC_T2S_GROUP_SERIE (MEMBER_COUNT,
        MEMBER_SHARE, IS_GROUP_CREDITED, CREDIT_KINDS, DISPLAY_ORDER)
    - T_WC_T2S_DEATH: DEATH_NAME, DEATH_TYPE, OVERVIEW, PERSON_COUNT, POPULARITY
    - T_WC_T2S_AWARD: AWARD_NAME, AWARD_TYPE, MOVIE_COUNT, SERIE_COUNT, PERSON_COUNT,
        IMDB_RATING, IMDB_RATING_WEIGHTED, POPULARITY
    - T_WC_T2S_NOMINATION: NOMINATION_NAME, NOMINATION_TYPE, MOVIE_COUNT, SERIE_COUNT,
        PERSON_COUNT, IMDB_RATING, IMDB_RATING_WEIGHTED, POPULARITY
    - T_WC_T2S_COMPANY: COMPANY_NAME, HEADQUARTERS, ORIGIN_COUNTRY, LOGO_PATH
    - T_WC_T2S_NETWORK: NETWORK_NAME, ORIGIN_COUNTRY, LOGO_PATH
    - T_WC_T2S_LOCATION: ID_LOCATION, LOCATION_NAME, LOCATION_TYPE, OVERVIEW,
        MOVIE_COUNT, SERIE_COUNT, WIKIPEDIA_IMAGE_PATH, IMDB_RATING_WEIGHTED, POPULARITY

    ## Useful value ranges
    - VOTE_AVERAGE: 0 to 10, meaningful above VOTE_COUNT > 200
    - IMDB_RATING: 0 to 10 raw; IMDB_RATING_WEIGHTED is the weighted adjusted score
    - DAT_RELEASE / DAT_FIRST_AIR: from 1870 to early 2024
    - REVENUE / BUDGET: in USD, 0 when unknown
    - RUNTIME: in minutes
    - GENDER: 1 = female, 2 = male
    - COUNTRY_OF_BIRTH: 2-letter lowercase ISO code
    - ORIGIN_COUNTRY / COUNTRY_CODE: 2-letter uppercase ISO code

    ## Coverage
    ~620k movies, ~88k TV series, ~890k persons
    """
```

---

## 5. Deploying and Using the MCP Endpoint in Claude Apps

### Availability by client

| Client | Local MCP (stdio) | Remote MCP (HTTPS) |
|---|---|---|
| Claude Code CLI (terminal) | ✅ | ✅ |
| VSCode + Claude Code extension | ⚠️ Known issues | ✅ |
| Claude.ai web | ❌ | ✅ |
| Claude Desktop | ✅ | ✅ |
| Claude iPhone / Android | ❌ | ✅ (configured via claude.ai) |

Since your FastAPI is already served over HTTPS, a remote MCP is the right approach — it works across all clients without any local installation.

### Registering the connector on Claude.ai

1. Go to **Settings → Connectors → Add Custom Connector**
2. Name: `text2sql`
3. URL: `https://yourdomain.com/mcp`
4. Click **Add**

> **Note:** the connector logs in through the GitHub OAuth flow of section 6; there is no token to paste.

The connector automatically syncs to Claude Desktop, Claude web, and Claude mobile (iOS/Android). Mobile users cannot add connectors directly from the app — they must be configured via claude.ai first.

### Note on Claude Code CLI

If you also want to use the MCP from Claude Code CLI (local terminal), register it separately:

```bash
claude mcp add --transport http text2sql https://yourdomain.com/mcp   # then /mcp in a session to log in
```

---

## 6. OAuth on the MCP Route (GitHub login)

Since FASTAPI-TEXT2SQL-413 (2026-11-23), `/mcp` sits behind FastMCP's OAuth proxy with GitHub as the identity provider (`mcp_auth.py`). It replaced a static bearer (`MCP_API_KEY`): Claude.ai connectors and ChatGPT custom MCP plugins speak OAuth, not an arbitrary header, and leaving the route open is excluded because `sql_search` spends an OpenAI key. All other routes of the app are unaffected.

### How it works

- The proxy presents a complete authorization server to MCP clients: `/.well-known/oauth-protected-resource/mcp`, `/.well-known/oauth-authorization-server`, dynamic client registration (`/register`), `/authorize`, `/token`, and the GitHub callback `/auth/callback`. All live at the root of the public host, which is why the MCP host is a dedicated one (`MCP_PUBLIC_BASE_URL`) rather than a path of the main site.
- An unauthenticated call to `/mcp` gets a 401 whose `WWW-Authenticate` header points to the protected-resource metadata: that is how a client discovers the login.
- **GitHub authenticates any GitHub user.** An `AuthMiddleware` check keeps the tools to the logins of `MCP_ALLOWED_GITHUB_LOGINS`: anyone else sees an empty tool list and has every call refused.
- **Fail closed.** With any OAuth setting missing, the routes stay mounted but every tool call is refused, and startup names the missing settings.
- **Shared by every instance.** `MCP_OAUTH_JWT_SIGNING_KEY` and `MCP_OAUTH_STORAGE_KEY` are identical in each instance `.env`, and the client store (`mcp-oauth/`, encrypted with Fernet) is mounted by `restart.sh` from `shared_data`. Otherwise a restart or an instance switch would log every client out.
- **The OpenAI key.** The API holds none (FASTAPI-TEXT2SQL-409). `sql_search` sends `MCP_OWNER_OPENAI_KEY` in `X-OpenAI-Key` on its internal call; empty, it serves cache hits only. The entity tools call no model and need no key.
- **Entity links.** The `sql_search` description tells the model how to link result IDs, and the model follows it to the letter: until 2026-11-23 it held a placeholder domain, and claude.ai linked every title to it. The links now point to the public web front, one page per entity under `/en/` or `/fr/`, on the host given by `MCP_ENTITY_LINK_BASE_URL` (for example `https://www.example.com`, no trailing slash). Empty, the description forbids links instead. `MCP_ENTITY_LINK_URL_EN` and `MCP_ENTITY_LINK_URL_FR` (full prefixes) replace `<host>/en` and `<host>/fr` when those folders need a password: pointing them at the front's public bring-your-own-key prefixes gives links anyone can open, since an entity page calls no model and needs no key. All three are read at startup: a change needs a restart.
- **Per-account journal.** Every tool call, refused ones included, appends one JSON line to `logs/mcp-calls-YYYY-MM.jsonl` (`mcp_auth.CallJournal`, the first middleware, so it wraps the allowlist check): `ts`, `instance`, `login` (GitHub), `client_id` (the OAuth client, one per registered connector), `tool`, `arguments` (strings cut at 2,000 characters), `outcome` (`ok` or `error`), `error`, `duration_ms`. It is the only record that ties a call to an account: the per-request logs see the MCP server itself as the caller, since its tools reach the API over an internal HTTP call with the server's own key. The logs folder is the `shared_data` mount, so all instances write the same monthly file; the `.jsonl` extension keeps it out of the readers that glob `*.json`. A journal write that fails prints `[mcp-journal]` and never fails the call. Calls per account and tool this month, on the VPS: `jq -r '[.login, .tool, .outcome] | @tsv' ~/docker/shared_data/fastapi-text2sql/logs/mcp-calls-$(date +%Y-%m).jsonl | sort | uniq -c | sort -rn`.

### Setup

1. Create a GitHub OAuth app (github.com > Settings > Developer settings > OAuth Apps): homepage `MCP_PUBLIC_BASE_URL`, callback `MCP_PUBLIC_BASE_URL/auth/callback`.
2. Fill the `MCP_*` block of `.env.example` in every instance `.env` (same two keys everywhere).
3. `bash restart.sh`. The boot log shows `MCP OAuth ENABLED (GitHub login)`.
4. Check: `curl -s -o /dev/null -w "%{http_code}" -X POST https://<mcp host>/mcp` answers 401, and `curl -s https://<mcp host>/.well-known/oauth-protected-resource/mcp` returns the metadata.

### Clients

- **Claude.ai**: Settings > Connectors > Add custom connector, URL `https://<mcp host>/mcp`, then log in with GitHub. Syncs to Claude Desktop and mobile.
- **ChatGPT**: Plugins > custom MCP, URL `https://<mcp host>/mcp`, authentication OAuth.
- **Claude Code**: `claude mcp add --transport http text2sql https://<mcp host>/mcp`, then `/mcp` in a session to log in.

---

## 7. Checking the Deployed MCP API Version

Use [text2sql-mcp-server-version-check.ps1](../text2sql-mcp-server-version-check.ps1) from the repository root to verify which FastAPI `strapiversion` is currently served through the public MCP endpoint.

The script:

1. Sends a JSON-RPC `tools/call` request to `https://www.vaugouin.com/mcp`.
2. Calls the `sql_search` MCP tool with a simple query.
3. Parses the Server-Sent Events `data:` payload returned by FastMCP.
4. Extracts the wrapped FastAPI response field `api_version`.
5. Computed Blue/Green from patch parity (even → Blue, odd → Green). That rule is gone since FASTAPI-TEXT2SQL-412: the version no longer tells the instance, `GET /` returns `instance` instead. The script is git-ignored and `/mcp` is closed (404) since 2026-11-15.

Important: MCP `initialize` returns FastMCP server metadata such as `serverInfo.version`; that is not the Text2SQL API version. Use the wrapped `sql_search` response `api_version` field instead.

Run it with PowerShell:

```powershell
.\text2sql-mcp-server-version-check.ps1
```

---

## 8. End-to-End Query Flow

This section describes how a user question travels from a Claude client through the MCP route to your API and back.

### Simple search query

```
User
  │
  │  "What are the best Christopher Nolan films?"
  ▼
Claude (claude.ai / Desktop / iPhone)
  │
  │  Reads sql_search docstring → decides tool is relevant
  │  Calls sql_search("best Christopher Nolan films")
  ▼
Anthropic cloud infrastructure
  │
  │  Injects Authorization: Bearer <key>
  │  POST https://yourdomain.com/mcp
  ▼
Your VPS — Nginx
  │
  │  Forwards to FastAPI
  ▼
FastAPI MCP middleware
  │
  │  Validates bearer token
  │  Routes to sql_search tool handler
  ▼
Your internal text-to-SQL API (POST /search/text2sql)
  │
  │  LLM generates SQL
  │  Executes against MariaDB
  │  Returns JSON result set
  ▼
Claude
  │
  │  Reads result set (ids, titles, ratings)
  │  Formats response in natural language with Markdown links
  ▼
User
     "Here are the top Nolan films: [Inception](https://<front host>/en/movie.php?movieid=27205) (8.4)..."
```

### Drill-down query (two-step)

```
User
  │
  │  "Tell me more about Inception"
  ▼
Claude
  │
  │  Has movie_id 27205 from previous result
  │  Calls get_movie(27205)
  ▼
Your API — GET /movies/27205
  │
  │  Returns full entity: cast, crew, genres, keywords
  ▼
Claude
  │
  │  Formats full detail response with cast list, crew, ratings
  ▼
User
     "Inception (2010) directed by Christopher Nolan...
      Cast: Leonardo DiCaprio as Cobb, Joseph Gordon-Levitt as Arthur..."
```

### Complex query using the resource

```
User
  │
  │  "Who are directors who also acted in their own films?"
  ▼
Claude
  │
  │  Recognises this needs precise field knowledge
  │  Reads resource context://database-scope
  │  Sees: crew table has job=Director, cast table has character
  │  Formulates precise question for sql_search
  │
  │  Calls sql_search("persons who appear in movie_crew as Director
  │                    and in movie_cast as actor,
  │                    ranked by number of films")
  ▼
Your API
  │
  │  Internal LLM generates correct JOIN query
  │  Returns ranked result set
  ▼
Claude → formats and presents results to user
```

---

## Summary

| Component | Role |
|---|---|
| FastAPI `POST /search/text2sql` | Accepts natural language question, converts to SQL, executes, and returns full result set with pipeline trace. With an optional `image_ref` it starts from a picture instead: the image is read, the question is composed from what it points at, and the same pipeline answers it |
| FastAPI `POST /uploads/vision` | The only route that carries bytes. Deposits a JPEG, a PNG or a WEBP and returns the `image_ref` that names it everywhere afterwards |
| FastAPI `/movies/{id}` etc. | Returns full entity detail with embedded relations |
| FastMCP mounted at `""` (root); Nginx routes `/mcp` → FastAPI | Exposes tools and resources over HTTPS |
| GitHub OAuth proxy + login allowlist (`mcp_auth.py`) | Guards `/mcp`; any OAuth setting missing refuses every call |
| Tool docstrings (Layer 1) | Always loaded — scope, exclusions, URL patterns, resource pointer |
| MCP Resource (Layer 2) | Loaded on demand — semantic entity and property reference |
| Claude.ai Connectors | Registers the remote MCP, syncs to all Claude clients |
| Claude | Orchestrates tool calls, formats results, builds hyperlinks |
