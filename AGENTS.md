# AGENTS.md - Agent Guide for FastAPI Text2SQL

## Canary

Start every reply with "Philippe,": no exceptions, including short replies and tool summaries.

This file holds the rules an agent needs to work on this codebase safely. Project overview, install, deployment, request/response examples and troubleshooting are in @README.md, which is canonical. Assistant-specific files (@CLAUDE.md, a future `GEMINI.md`) only point here.

Deeper references, read the one that matches the task:
- @data/AGENTS.md : the hot-reloaded prompts and configuration, what each file must keep, and the three rules twinned between `complex_question.md` and `vision_identification.md` that must stay different
- @doc/AGENTS.md : index of the reference documentation, and the rule that a new entity ships with a measured threshold
- `doc/pipeline-internals.md` : file-by-file map of the code, scheduling, SQL guards, retries and rescues, entity-endpoint contracts, typographic rescue, rounding, clock and shared folders
- `doc/llm-tasks-and-costs.md` : the six LLM tasks, measured costs and latencies, model benches, prompt cache, reasoning-family block, resolution-mode verdicts, adding a response indicator
- `doc/vision-pre-stage.md` : the image path (FASTAPI-TEXT2SQL-114, -275, -281, -307) and its recognition cache
- @doc/MCP.md (MCP server), @doc/RAPIDFUZZ.md (RapidFuzz setup and schema), `doc/entity-resolution-thresholds.md` (how every `min_fuzz_ratio` was measured)
- `maintenance/AGENTS.md` : one-shot operational SQL against production (`T_WC_T2S_CACHE` first); read it before adding or running anything there
- `checks/` : offline checks and benches that import this repo's modules (`verif-*`, `check-*`, `bench-*`, `eval-309`)
- `../text2sql-eval/README.md` : the evaluator, a separate repository since 2026-10-12
- `doc/sql/*.sql` : reference DDL, **read-only** unless the user explicitly asks for schema-doc edits

Keep documentation aligned with every change: `README.md` for user-facing behaviour, configuration, setup, deployment and verification; endpoint docstrings when the API changes (the MCP tool docstrings are the MCP contract); the matching `doc/` file when its subject changes; this file only when agent workflow or safety context changes.

---

## Related repositories (project ecosystem)

`fastapi-text2sql` is the serving stage of **Cinephile App**, a multi-repository movie/TV system (`%USERPROFILE%/Code/<repo>`, `github.com/vaugouin/<repo>`) converging on a shared MariaDB (`T_WC_*`) and a ChromaDB store whose collections `embedding-update` builds. Canonical roster: `%USERPROFILE%/Nestor/projets/t2s-backlog/topics/related-repositories.txt`. `tools` (private) holds the host-side scripts for the shared database.

---

## Instances, and the clients to switch: read before moving a version

Since FASTAPI-TEXT2SQL-412 an **instance** is a clone folder `~/docker/fastapi-text2sql-<name>` plus its own `.env`: the port is `API_PORT` in that `.env` and nowhere else, the name is `INSTANCE_NAME` or the folder suffix, the container is `fastapi-text2sql-<name>`. **The version decides neither the port nor the name**: never reintroduce a parity rule, a list of colours or a port in code. Production: blue 8186 and violet 8188 in tandem for even versions, green 8187 and brown 8189 for odd ones (an operator convention, nothing in the code checks it). A new instance needs ufw rules (server reference, rule 5f) and no code change; runbook: `doc/instances.md`. `GET /` returns `instance`, and every log record carries `"instance"` after `"ts"`. Clients are switched by hand:

| client | how it picks an instance | what to change |
|---|---|---|
| **evaluator** (`text2sql-eval`) | port still derived from the parity of `--api-version` (its own `API_PORT_BLUE` / `API_PORT_GREEN`); cannot reach violet or brown until TEXT2SQL-EVAL-011 | the right `--api-version` |
| **MCP server** (Claude, ChatGPT) | not a separate app: mounted in every instance (`app.mount("", mcp_app)`), its tools call that same instance through `MCP_INTERNAL_BASE_URL` (default `127.0.0.1:API_PORT`). Which instance answers publicly is decided by NGINX only: `/mcp` on `www` returns 404 since 2026-11-15; once FASTAPI-TEXT2SQL-413 ships, the host `mcp.vaugouin.com` proxies to the `upstream t2s_api_live` of **one small file, `reverseproxy/includes/t2s-api-live.conf`**, the only place that holds the live port | done by `switch-clients.sh switch` with the other clients: it rewrites the port in `includes/t2s-api-live.conf` (untracked since reverseproxy 1.0.20, so no commit per switch) and runs `reload.sh` (`nginx -t`, then the error log after the reload), restoring the file and saying MCP stays on the old port if NGINX refuses; no API restart. OAuth logins survive the switch (signing key and client storage shared by every instance, -413) |
| **t2s-front** (the web front since 2026-11-11, at `/en/`, `/fr/`, `/private/`) | `TEXT2SQL_API_BLUE_URL` in its `.env`, the live slot every page calls (`T2S_API_LIVE_SLOT` in `lib/api-client.inc.php`; the editable `$strtext2sqlapicolor` and the fallback version strings were removed on 2026-12-19, t2s-front 1.42.4, t2s-back 1.0.26). `TEXT2SQL_API_GREEN_URL` is for private mode only. The running version is read from `GET /` (`f_text2sqlapiversion()`, cached five minutes) | `switch-clients.sh switch` rewrites the port in `.env`; no restart, no commit. **Until the switch-over of the old URLs** (T2S-FRONT-002 in the backlog), `/tmdb/` and `/moviematch*/` are still served by the frozen copy of `tmdb-front/lib/global-light.inc.php` (line 143), which agents must not edit: a flip before the switch-over needs Philippe's decision on that copy. `t2s-back` reads `TEXT2SQL_API_BLUE_URL` the same way |
| **voice-agent** | `TEXT2SQL_BASE_URL` in its `.env`, port in full | edit the port, then **recreate** the container (`restart.sh`): `--env-file` is read at `docker run`, a `docker restart` keeps the old value. A live switch without restart is VOICE-AGENT-278 |
| **voice-demo** | not on this server since 2026-12-13: the bring-your-own-key voice demo runs on the demo server (demo.vaugouin.com/voice/), whose clients are switched by hand | none here |
| **agent-runner** (Discord bot, `jobs/discord-bot/bot.py`, tool `movie_db`; runs on the Hostinger server, not on the VPS) | `T2S_BASE_URL` in `/etc/agent-runner/env` on Hostinger, port in full, over Tailscale (`http://100.113.161.122:8186`) | `ssh hostinger`, edit the port in `/etc/agent-runner/env`, then `sudo systemctl restart agent-discord-bot` (the env file is read at service start). ufw rule 5e admits Hostinger (100.85.106.31) on 8186 and 8187, rule 5f on 8188 and 8189. A response field the bot reads (`sql_query`, `result_kind`, `rows`, `name_ambiguity`, `error`) changing or disappearing is a change in agent-runner too |
| **other clients, no ticket of their own** | port written in full in each: source-to-screen (`facts.py:35`), image-captioning (`.env.example:12`); data-monitoring and t2s-web wait for DATA-MONITORING-007 and T2S-WEB-016 | edit and redeploy each one; inventory kept in FASTAPI-TEXT2SQL-412 (backlog) |

- **Redeploying in place** (shipping code without a bump, on the same instance) makes the table a no-op but blinds `api_version`: prove the new code with a **capability probe** (a field only the new code emits) on the bare-identifier fast path (`{"question":"tt0033467"}`, no LLM call, no cache write). Old `T_WC_T2S_CACHE` rows of the same version stay live, so never reuse the version for a change that alters generated SQL.
- **Do not diagnose a deployment on its first requests**: wait for `bktrees_ready: true` in `GET /` (the warm-up competes for CPU for several minutes).
- t2s-front (like the old tmdb-front pages) accepts `?apicolor=Blue` and keeps it in a one-year cookie on path `/`, shared by the old and new URLs: a cheap pre-test, and a trap afterwards (your own browser may be pinned).
- From the PC, every instance answers over Tailscale at `100.113.161.122` (8186 to 8189); read the key from `TEXT2SQL_API_KEY` in `~/Code/text2sql-eval/.env`, never hard-code or print it.

A switch is complete when every client reports the new version (or, same version, the new `instance`) and the instance reports `bktrees_ready: true`. Per-client verification commands and the full reasoning: `README.md` § *Instances*.

---

## Where things live

Edit at the right layer: `main.py` orchestrates only, the LLM calls live in `text2sql.py`, extraction and resolution in `entity.py`. File-by-file map: `doc/pipeline-internals.md` § *Where things live*. Invariants not to break:

- `sql_shapes.py` is shared by the runtime guard in `main.py` and the measurement in `analyze-complex-retry-logs.py`: never fork the predicate back into either caller.
- `vision_cache.identification_payload()` is the cache contract: store only what depends on the image, never on the question.
- `logs.LOGS_FOLDER` and `uploads.UPLOADS_FOLDER` stay **relative**: absolute or per-instance would split the log corpus and make cross-instance image replays fail silently.
- `uploads.f_getuploadfilename()` hashes the raw bytes; do not reuse `logs.f_getlogfilename`, which hashes text.
- `data_watcher.register()` reads its files eagerly: a registered `data/` file missing at import kills the container at boot.
- `llm_costs.PRICES` is the only place a price lives. A model missing from it is reported in `unpriced_models`, never priced at zero: add its row (source and date) when you add a model.
- A new DB connection comes from `get_db_connection()` (its cursor times every statement) and a new ChromaDB call goes inside `with logs.chroma_call():`, or it escapes `server_usage`.
- `maintenance/` writes to operational tables by hand; no code path loads it. Distinct from `doc/sql/` (reference DDL).

---

## Runtime dependencies

The variables are in `README.md`, *Set up environment variables*. What it does not say:

- **No OpenAI key on the server (FASTAPI-TEXT2SQL-409, 2026-11-15)**: each request brings its own in `X-OpenAI-Key`, held in a ContextVar by `openai_key.py`; `OPENAI_API_KEY` in the env file is ignored. A new OpenAI call takes `openai_key.require()`, **never** a module global (two concurrent visitors would pay for each other), and a new worker thread goes through `asyncio.to_thread` / `create_task`, which copy the context (a bare `ThreadPoolExecutor.submit` does not: the call would see no key). The ChromaDB embedding function is OpenAI too, so a request without a key must stop before its first resolution: `_refuse_without_openai_key()` answers 401 `openai_key_required` after an exact-cache miss and before an uncached vision call. Never log the key; `openai_key.fingerprint()` tells two keys apart. Check: `uv run --no-project checks/verif-409.py`. **Since 2026-12-14 Google follows the same rule** (`openai_key.REQUEST_ONLY_PROVIDERS`: a Gemini call takes the request's `X-Google-Key`, never `GOOGLE_API_KEY`; **Anthropic too since 2026-12-15**, a Claude call takes `X-Anthropic-Key`, never `ANTHROPIC_API_KEY`, so an owner client that picks a Claude model must send the owner's key), the refusal names the providers of the chosen models (`provider_key_required` with `missing_providers`, `openai_key_required` kept when only OpenAI is missing), a `"default"` model resolves from the keys that came (`model_catalogue.default_for`), Anthropic has no embeddings model, so an Anthropic-only request is refused with `embeddings_need_one_of: ["google", "openai"]`, no call ever runs on a model the client did not choose (no cross-provider embeddings fallback, no substitute escalation model, OpenRouter request-only too, 2026-12-15; any `<vendor>/<model>` name is OpenRouter since 2026-12-22, text and vision, check `uv run --no-project checks/verif-openrouter.py`), and the ChromaDB collections are searched with the request's `embedding_model` (`gemini_embeddings.RoutedCollection`). The lists and defaults per task live in `model_catalogue.py` only (served by `GET /models`). Check: `uv run --no-project --with numpy checks/verif-provider-keys.py`. **Gemini calls go through `_gemini_generate`** (chat and vision): on Gemini 3 it uses the explicit cache of `gemini_cache.py` (system prompt plus the text before the boundary, one cache per key hash, model and prompt hash, `cached_content` with no `system_instruction`, which Google refuses next to it); a new Gemini call site must use it too, or it pays the 60,000-token prompt in full on every question. Check: `uv run --no-project checks/verif-gemini-cache.py`.
- **`/mcp` is behind a GitHub login** (FastMCP OAuth proxy, `mcp_auth.py`, since FASTAPI-TEXT2SQL-413). GitHub authenticates any GitHub user: `MCP_ALLOWED_GITHUB_LOGINS` is what keeps the tools private, so never ship a check that lets a valid token through without it. Any `MCP_*` OAuth setting missing refuses every tool call (fail closed, named at startup). `MCP_OAUTH_JWT_SIGNING_KEY` and `MCP_OAUTH_STORAGE_KEY` must be identical in every instance `.env`, and the store is the shared `mcp-oauth/` mount, or a switch logs every client out. FastMCP is pinned (4.2.5) in its own Dockerfile layer, not in `requirements.txt`, so a bump does not upgrade every other dependency.
- **`UPLOADS_FOLDER`, `UPLOAD_RETENTION_DAYS` (30) and `MAX_UPLOAD_IMAGE_BYTES` (25 MB)** are read at import (restart to change), and `UPLOAD_RETENTION_DAYS` must match the `--days` the cron passes to `purge-uploads.sh`.

---

## ChromaDB collections

`t2slocations` is opened with **`get_collection`, never `get_or_create_collection`** (FASTAPI-TEXT2SQL-247): its HNSW configuration is fixed at creation by process 216 of `embedding-update`, and a `get_or_create` would silently recreate it with server defaults the day it is missing (no error, only worse ranking). The same reasoning dropped the old `locations` collection. If schema, entity IDs, document IDs or language-routed fields change, assume the collection needs rebuilding: stale embeddings resolve to IDs that no longer exist.

`movies` and `series` are on trial before deletion (FASTAPI-TEXT2SQL-360 step 3, since 2026-11-10): the ChromaDB fallback after a lexicon miss on a title is **off by default** (`TITLE_EMBEDDINGS_FALLBACK` in `entity.py`; `on` in the instance's `.env` brings it back, restart needed). The trace says `skipped the ChromaDB fallback on 'movies'`, and the title goes to the raw fallback, then the stronger model. The collections stay open and `embedding-update` keeps them fresh until the decision, due around 2026-12-01: then drop them from `_collection_names` here and from `embedding-update.py`, and delete them, in that order.

---

## Hot-reloaded vs restart-required

Anything under `data/` hot-reloads about 5 s after an mtime change (in production `restart.sh` mounts the checkout as `/app`). A restart is required for any `*.py` change, a new placeholder, or a new `closed_vocab` loader or query. Do not bump `strapiversion` automatically (see *Version management workflow*); when a prompt or config change ships without a bump, say that cache rows of the current version may shadow it.

---

## Placeholder dispatch order

Inside `entity.resolve_entities()` four stages run in order (the placeholder-to-stage table is in `README.md`):

1. **Regex-validated** (`_REGEX_PLACEHOLDER_RULES`). Dispatch uses `startswith()`, so **a more specific prefix must be listed before the one it extends** (`IMDb_person_ID` before `IMDb_ID`, `Wikidata_property_ID` before `Wikidata_ID`); getting it wrong is silent. A rejected value leaves the placeholder, which marks the question ambiguous. `is_numeric` follows the target column's SQL type.
2. **Closed vocabulary**, `if/elif` on name prefix calling `closed_vocab.resolve*`: Genre, `Technical_format`, `Reception_label` and the four Wikipedia fact dictionaries (`Casting_status`, `Production_label`, `Influence_relation`, `Version_type`, one generic branch) substitute a bare integer, the others a quoted string.
3. **Embeddings / RapidFuzz**, driven by `data/entity_resolution.json` `search_list`.
4. **Raw fallback**, SQL-escaped. Anything still unresolved sets `ambiguous_question_for_text2sql`.

## Adding a new placeholder

| Kind | Where the resolver lives | What goes in `entity.py` | Schema edits |
|---|---|---|---|
| Regex (year, ID-style literal) | `_REGEX_PLACEHOLDER_RULES` tuple | nothing | none |
| Closed-vocab string (Status-shape) | `closed_vocab._XXX_QUERY` + `init()` block | name-prefix branch calling `closed_vocab.resolve("XXX", raw)` | optional aliases in `data/closed_vocabularies.json` |
| Closed-vocab integer ID (Genre-shape) | `closed_vocab._XXX_CANONICALS_QUERY` + `init()` + `resolve_xxx()` (mirror `resolve_genre`) | name-prefix branch substituting the integer, no quotes | aliases JSON; optional `_LANG` table |
| Embeddings / RapidFuzz (open-vocab name) | entry in `data/entity_resolution.json` | nothing, config-driven | new ChromaDB collection opened in `main.py` |

Always also: define the placeholder with examples in `data/entity_extraction.md`, reference it (and any column rule) in `data/text_to_sql.md`, update `closed-vocab-entity-checklist.csv` for a closed-vocab entity, ship a **measured** `min_fuzz_ratio` with an embeddings entity (`doc/AGENTS.md`), and bump `strapiversion` only on request.

---

## Pipeline scheduling and the fork-join

LLM calls and the generated SQL run through `asyncio.to_thread`; a blocking call inside the async endpoint serializes every client. `plan_entity_resolutions()` is forked just before the text-to-SQL call and joined after the answer-entity guard: **the join is unconditional and must stay where it is**, because the entity identification retry path below it closes the connection the worker uses. The result-entity classifier is a second fork (no DB connection, so an early return is harmless). Details and the one accepted behavioural divergence: `doc/pipeline-internals.md` § *Pipeline scheduling*.

## Generated SQL goes through `_run_generated_sql`, always (FASTAPI-TEXT2SQL-302)

Any place that executes model-written SQL calls `_run_generated_sql` (off the event loop, capped by `SET STATEMENT max_statement_time`, `SQL_MAX_STATEMENT_TIME`, default 60 s). A query killed at the cap returns `sql_timeout` and is **not** regenerated nor retried on the stronger model. `COUNT(...) OVER ()` is refused before MariaDB (-303). The answer-entity guard exempts a single `COUNT` / `AVG` / `SUM` total and an attribute-keyed statistics table, never `MIN` / `MAX` (-303, -311; check with `uv run checks/verif-311.py`). Why and how it was measured: `doc/pipeline-internals.md`.

Since -113, `_run_generated_sql` also validates every generated query against
`generated_sql_guard.py` before opening a cursor, then executes inside a read-only transaction.
The table inventory is explicit; when `data/text_to_sql.md` adds a table, review the grant and add
it there deliberately. A function outside `SAFE_FUNCTIONS` is rejected until reviewed. Keep
cached, rescue and regeneration SQL on this same helper. Optional `DB_GENERATED_USER` and
`DB_GENERATED_PASSWORD` make this helper use a separate SELECT-only account; provision both grants
and environment variables before relying on it. Check: `uv run checks/verif-113.py`.

## The six LLM tasks, and what each one actually costs

`entity_extraction`, `text2sql`, `result_entity`, `complex_question`, `vision_identification` (image only, OpenAI only), and the retired `answer_single_value` (-331, selector ignored). Each carries a `cache_label` (prompt-cache log key and default reasoning effort); find call sites with `grep -n 'cache_label="' text2sql.py entity.py`, never by line number. Extraction and text2sql carry 97 % of the bill: measure there first. `embedding_usage` is deliberately **not** a task of `llm_usage` (consumers sum its entries as chat calls). Measured costs, latencies, client selectors and the bench discipline (noise floor first, three outcomes, never one accuracy number): `doc/llm-tasks-and-costs.md`.

When grepping the `Prompt cache (...)` log lines, use the class `[a-z0-9_]`: `text2sql` carries a digit and `[a-z_]` silently drops the most expensive task.

## Reasoning models and the provider prompt cache

There is no model allowlist: anything starting with `gpt-` goes to OpenAI. A new reasoning family needs **all four** entries of the block in `text2sql.py` (`_REASONING_MODEL_PREFIXES`, `_EFFORT_BY_FAMILY`, a rung for every `cache_label` in `_DEFAULT_EFFORT_TIER`, an endpoint decision in `_CHAT_COMPLETIONS_REASONING_PREFIXES`), or it spends silently. GPT-6 has no `none` rung. Function tools combined with `reasoning_effort` are refused for `gpt-5.6-sol` on chat completions, which is why the vision call's structured output degrades once to plain JSON. Fast (`llm_fast_*`, `service_tier="fast"`) and Ultrafast (`llm_ultrafast_*`, FASTAPI-TEXT2SQL-410) are asked per task: Ultrafast exists only for gpt-6-astra and gpt-6.1-sol and only on the Responses API, so `_call_chat_llm` sends those tasks through `responses.create` (no explicit cache breakpoint there) and falls back to Fast on chat.completions for another model or a 400; `llm_costs.ULTRAFAST_FACTOR` is 6. Offline check: `uv run --no-project --with-requirements requirements.txt checks/verif-410.py`. On gpt-5.6+ the explicit cache breakpoint at `<!--CACHE_BOUNDARY-->` decides the price: keep `{ui_language}` and anything else that varies below that boundary, and bench the cache with NEW questions only. Offline check: `uv run checks/verif-274.py`. Full reasoning: `doc/llm-tasks-and-costs.md`.

---

## Before and after an evaluation campaign: `off-all.sh`, then `on-all.sh`

Every automated VPS task is started by cron through a script that exits at once while its folder holds `CRON_OFF` (`off.sh` writes it, `on.sh` deletes it). `docker stop` alone is not enough (the next cron tick restarts it), and `embedding-update` rewrites the ChromaDB collections, changing the **answers** being measured.

```bash
bash ~/docker/off-all.sh      # before: every automated task off (one folder: bash ~/docker/<task>/off.sh)
docker stop <what is still running>   # off.sh only prevents the NEXT launch
# ... the campaign(s): English, French, the same-day rescore of the baseline ...
bash ~/docker/on-all.sh       # after the LAST campaign of the session: everything back on
```

`text2sql-eval.sh` checks the "off" half in its pre-flight; nothing checks the "on" half, and forgetting it freezes crawlers and embeddings for days. Rule set by Philippe on 2026-09-26.

**After the campaign, bring the results home** (Philippe, 2026-10-17): on the PC, `cd C:\Users\vaugo\Code\voice-agent\doc\logs-download` then `uv run --no-project --with paramiko python sync_vps_docker.py`. It mirrors the VPS `~/docker` tree additively (exports and API logs). It prompts for the SSH key passphrase, so give Philippe the command and never launch it yourself (it hangs).

Evaluation verdicts (`RESOLUTION_MODE` and the escalation-cause columns): `doc/llm-tasks-and-costs.md`. Keep them out of `ASSERTIONS_TOTAL_SCORE` (comparability between campaigns), and never backfill NULL on old rows.

---

## Entity resolution thresholds (`min_fuzz_ratio`)

Never adjust a threshold by hand on one bad case: each is the midpoint of a measured interval. Re-run `checks/bench-entity-resolution.py` and read `doc/entity-resolution-thresholds.md` (§10 first if a value looks wrong). `document_name_separator` and `score_stopwords` are declared **per entity, never globally**: a title can contain the separator ("Star Trek: The Next Generation"), and a word generic for one type is identifying for another (`Award_name`, `Movement_name` and `List_name` deliberately carry no stopwords). Never strip descriptions out of the embeddings to help the ratio; the durable fix is a bare-name metadata field in `embedding-update`. Adding stopwords to a gated type changes the gate: bench before and after. `rescue_normalizations` (FASTAPI-TEXT2SQL-309) is configured per type from measurement, bar "0 new wrong acceptances"; do not lower a threshold to get the same effect. Method and the `eval-309` stage commands: `doc/pipeline-internals.md` § *Typographic rescue of the gate*.

## Entity-resolution config schema (`data/entity_resolution.json`)

Key-by-key reference (`search_mode`, language gating, `languages` routing, `resolve_to_canonical`, and the opt-in confidence gates `min_fuzz_ratio`, `max_distance`, `rescue_normalizations`, `require_confident`): `doc/pipeline-internals.md` § *Entity-resolution config schema*. Gates use `fuzz.ratio`, **not** `WRatio`. ChromaDB document IDs are always `{entity}_{id}_{lang}`.

---

## Retries, rescues and the cache

The rules; the measurements and traces behind them are in `doc/pipeline-internals.md`.

- **A retried request writes two log files** (inner pass with the rewritten question, outer with the user's wording and the `first_pass_*` fields). Anything counting questions over `logs/` skips the inner file (`request.complex_question_already_resolved` true).
- **`first_pass_entity_extraction` says why a question was routed; `entity_extraction` says how the answer was built** (on a retry it describes the rewritten question). `QUERY_MODE` reads the first, never the second.
- Retry and guard **message prefixes are a contract**: `analyze-complex-retry-logs.py` and `analyze-usage-logs.py` key on them. Grep both scripts before rewording a message.
- A new `except` in the execution block sets its own `sql_execution_failure_code` / `_reason`.
- The no-entity rescue (-244) runs before the stronger model, only on an empty page 1 with nothing extracted; a rescued SQL is adopted whatever its row count, anonymized copy included.
- The co-constrained title rescue (-369) runs right after it, on an empty page 1 with every placeholder resolved, one movie or series title or one collection, and at least one resolved person: the name is scored (`entity.score_partial_title`, bar 80, lower than the lexicon gates because the pool is the person's credits only) against the works the person is credited on (for a collection, the collections holding one of their films), the predicate becomes `ID IN (...)` and the SQL re-runs. Adopted only when rows come back; the anonymized template is never rewritten. Outcome in `co_constraint_rescue_outcome`. Offline check: `checks/test-co-constraint-title.py`.
- When the title rescue cannot help (the person on raw fallback, or resolved to someone credited on none of the matching works), the co-constrained person rescue (-371) runs instead: exactly one person and at least one resolved movie or series title; the name the user gave is scored (`entity.score_partial_person`: a bare surname equal to the last word of a name scores 100, a first name 90, else `token_set_ratio`, bar 80) against the cast and crew of every work carrying that title, a cast credit beats a crew credit at the same score, and the person predicate becomes `ID_PERSON IN (...)`. Both run through `entity.plan_co_constrained_rescue`. Offline check: `checks/test-co-constraint-person.py`.
- **Characters resolve to an entity, by name** (-444). `{{Character_nameN}}` is matched on `T_WC_T2S_CHARACTER_ALIAS` (process 82 of `tmdb-movie-preprocess`), on `RESOLVE_NAME_NORM` / `_KEY`, which are NULL unless the alias is resolvable: that table decides what may resolve, not a threshold ("Drake", an alias of Dracula borne by many roles, is not in the lexicon). The English `CHARACTER_NAME` is substituted in every branch of the SQL, never an id: the SQL is written before the resolution, so one query serves a name that resolves and one that does not, as the entity links (`T_WC_T2S_MOVIE_CHARACTER`, `_SERIE_CHARACTER`, `_PERSON_CHARACTER`) united with the cast credits spelled so, in a derived table joined like a junction (never `IN (... UNION ...)`, which MariaDB runs once per outer row: 43 s against 0.05 s on the actors of Sherlock Holmes, measured 2026-12-12). Six things not to undo: (1) `compact_key_is_exact`: a candidate that differs from the value only by spaces and punctuation is the same name, passes the gate whatever its ratio and is not a correction ("Ant Man" scores 85.7 against "Ant-Man"; "Spiderman", "C3PO"); (2) `no_fuzzy_when_value_in`: every other match is a correction, refused when the value exists as typed in the cast credits, since "Anna" scores 88.9 against "Hanna"; the credits are probed on the literal `CAST_CHARACTER`, as the SQL compares it, not on the stripped key, and a match equal once the article is dropped is probed too ("The Thing" is not resolvable, "Thing" of another family is); (3) `miss_is_generic`: a miss is substituted as typed and flagged generic, not a raw fallback, because a credited name without an entity is the normal case; (4) `resolve_to_canonical.from_column` is selected through `extra_columns`, the alias table having no popularity join to carry it; (5) `bktree_refresh_hours`: process 82 rewrites the alias table every night with new ids, so the tree is rebuilt in the background (`entity.refresh_bktree_in_background`, sooner when empty) and its rows are read by name, not by id; (6) the answer-entity guard of `main.py` reads a UNION at the top level only (`_mask_nested`): the derived table holds one, and reading it as a movies-and-series query switched the guard off for every character question. A casting-candidate question with a named role (`cc.CHARACTER_NAME = LEFT('{{Character_name1}}', ...)`) now receives the English name of the character too: "Bruce Wayne" becomes 'Batman' and a page that writes "Bruce Wayne" is missed. Two characters with the same English name share their links (both named "Q"): a known limit of resolving by name. Offline check: `checks/test-character-resolution.py`.
- An entity substituted raw without a failed resolution (a type with no entry in `entity_resolution.json`, or a character name that matched no character entity) is flagged `is_generic`; `apply_entity_resolutions` returns `generic_count`. An empty first page with `generic_count > 0` opens the entity identification retry (signal `generic_substitution`) instead of the -221 "authoritative empty": a character named by a nickname ("the Six Million Dollar Man", the credit reads "Steve Austin") is not literal in `CAST_CHARACTER` (-371 step 4). Offline check: `checks/test-generic-substitution.py`.
- `authoritative_empty` from the entity identification model is honoured only when the first pass ran SQL. With no first-pass SQL (a `descriptive_identification` routed before Text2SQL, or a failed generation) there is no result to defer to: `_retry_with_resolved_complex_question` asks once more with `text2sql.COMPLEX_NO_QUERY_RAN_NOTE` appended below the cache boundary (-367). Offline check: `checks/test-367-no-query-note.py`.
- The entity identification model lists in `unsupported_clues` the clues of the input its answer does not satisfy. A non-empty list withholds the guess, whatever the `question` line says: `text2sql.f_apply_unsupported_clues_guard` empties `question` and `items`, keeps the guess in `guessed_question` for the log, and puts the model's question back (or its justification) in `error` (-442: *Mean Streets* served for a Naples riddle the model itself said it did not fit, French wording, gpt-6.2-sol, 2026-12-12). `question_decline` serves that question as `clarification_needed` on the routed path and the Text2SQL-error path only; the retries after an SQL execution error and after an empty result withhold the guess but return an empty result without the question (they never set `intquestiondeclined`, a gap older than the guard). On the -367 second call, a withheld guess replaces the first, authoritative-empty answer (`f_second_complex_payload_wins`). The field is not typed in `json_guardrails` on purpose, so a malformed value costs nothing. Vision has no twin of this rule: it carries `confidence` instead. Offline check: `checks/test-442-unsupported-clues.py`.
- After a retry, the cache row under the original wording is skipped when the rewrite adds a year absent from the question (-242, `sql_cache.rewrite_added_constraint`). Exception since 2026-12-26: a question the first pass classed `descriptive_identification`, when the year dates a named work or person ("Movie Cast Away (2000)", "born in 1939") and the identity check left no unsettled namesakes. Do not widen it to bare titles or names: "Pour le plaisir" frozen on its 2004 film is the case the rule exists for. Offline check: `checks/verif-rewrite-year.py`.
- **The client's `question_hashed` is a claim, never a cache key on its own** (-429). It is checked once, after the vision step and before the cache tiers (`sql_cache.trusted_question_hash`): a hash that disagrees with the question is dropped; a row found by hash serves only its own question (`cache_row_matches_question`); a cache write is keyed on `sql_cache.question_hash(request.question)`. A new cache read or write keyed on a hash goes through the same helpers. Offline check: `uv run --no-project checks/verif-429.py`.
- **User feedback never touches a cache row** (-061). A thumbs down (`POST /feedback`, table `T_WC_T2S_FEEDBACK`, module `feedback.py`) is evidence, and the anonymized row carries the original question's hash, so flagging rows by hash would poison a shared template. Instead `intcachebypassfeedback`, computed once before the cache tiers and inherited by the retry's inner pass through a ContextVar, turns off every lookup (`intretrievefromcache`) and every write (`store_to_cache_allowed`, `retry_store_allowed`) while a negative rating is `new` or `analysed`. A new cache read or write must honour it. Every `Text2SQLResponse(...)` passes `request_id=feedback.current_request_id()`. Offline check: `checks/verif-061.py`.
- **The feedback read routes stay read-only.** `GET /feedback` and `GET /feedback/{id}` (`feedback.f_list_feedback`, `f_get_feedback`) serve the improvement loop that runs outside the API; they run one `SELECT` and never write, the analysis columns included: the analysis writes through its own database account. Do not add a write (status change, verdict) to them: an agent polling this route reads public free text (`question`, `comment`), so a write path here would let a crafted comment steer what the table says. Offline check: `checks/verif-feedback-read.py`.
- `complex_retry_seed` (-300) is ignored unless `complex_question_already_resolved` is true, so a client cannot bypass extraction.
- **Entity identity boundary**: Text2SQL never identifies an unnamed real-world entity from clues; `descriptive_identification` routes to the stronger model first. `entity.find_unbacked_entity_literals()` stays before SQL execution and cache writes, and judges only SQL generated in the current request, never an exact-cache hit (-259). `query_mode` is validated but not required (-255). When adding a required key to a prompt contract, update every example of that prompt in the same commit.

---

## Entity endpoints

`data/text_to_sql.md` (generated SQL) and the entity detail endpoints in `main.py` (hand-written SQL, plus their MCP `get_*` tools) are two SQL surfaces over the same data, kept in sync by hand. When working on either, scan the other for drift (filter predicates such as `CAST_CHARACTER` exclusions, default sorting, order of related lists, result columns, the *Aggregated questions* contract) and **surface any discrepancy to the user** rather than patching silently; `data/text_to_sql.md` is the spec unless the user says otherwise.

Contracts that break silently when editing an endpoint (details: `doc/pipeline-internals.md` § *Entity endpoints*):
- A new nested SELECT selects the `_FR` variants, and a new nested array of movie / serie / person / season rows is added to that endpoint's `apply_localized_related_images` call.
- `record_source`: `RECORD_SOURCE_TMDB` only where `TIM_UPDATED` is copied verbatim from TMDb; elsewhere `tmdb_updated_at` stays null.
- `wikipedia_page.lang == data_freshness.wikipedia_lang` on every response; `_resolve_wikipedia_page_row()` is the single home of the language rule, never resolve on a page row's mere existence. The `text` format of Wikipedia content stays byte-identical.
- A new related list goes in the endpoint's `pcollections` registry (with `COUNT(*) OVER() AS _TOTAL_COUNT`, a deterministic `ORDER BY` with unique tiebreaker, no `LIMIT`, no semicolon), never a one-off `cursor.execute`.
- A new collection is listed twice in its MCP tool docstring (relations and valid `collection` values), or MCP clients never see it.
- A new entity endpoint declares `response_class=RoundedJSONResponse` (`checks/verif-308.py` counts them).
- The award link tables (`T_WC_T2S_MOVIE_AWARD`, `_SERIE_AWARD`, `_PERSON_AWARD`) hold one row per win since TMDB-MOVIE-PREPROCESS-071, so an (entity, award) pair can sit on several rows: an award list reads the link table through a subquery grouped on the other side of the pair (`SELECT ID_AWARD, MIN(DISPLAY_ORDER) ... GROUP BY ID_AWARD`), never by a plain join, or a winner is listed once per win and `_TOTAL_COUNT` counts wins. Check: `doc/sql/check-071-award-readers.sql`.

## Numbers are rounded on the way out, and only there (FASTAPI-TEXT2SQL-308)

`response_rounding.py` rounds at serialization; the attributes keep raw values. Never round in SQL or in the prompt, and do not reintroduce a `Decimal` path that bypasses the two hooks (a `Decimal` inside `result` would serialize as a string). A new numeric field is rounded by its name; check the default suits it. Any script that execs the `Text2SQLResponse` block needs `field_serializer` and `round_tree` in its namespace.

---

## A feature that changes what the API answers starts with its evaluations

Rule set by Philippe on 2026-10-31. Before a new response field, a classifier rule, a prompt change or a new representation, write the `text2sql-eval` questions that state the intended behaviour (about ten per case, EN with FR twins, assertions that fail today), run them on the current version as the baseline, implement, run again. Flag them `IS_SAMPLE`; `IS_SHOWCASE` when the assertion lists entity ids with an image. Propose this sequence with any impacting feature, unprompted. Detail: `%USERPROFILE%/Nestor/projets/t2s-backlog/AGENTS.md`, "A feature that changes the API's behaviour starts with its evaluations".

---

## The representation hint has two consumers, keep them in step (FASTAPI-TEXT2SQL-349, -350, -351)

`result_shape.py` (`classify_result`) emits `representation`, `result_kind` and `result_columns` on every live result. Two fronts dispatch on them: voice-agent (`app/static/app.js`, `chooseText2SqlRepresentation()`) and the web front, `t2s-front` since 2026-11-11 (`lib/t2s-representation.inc.php`, called by `lib/text2sql-search.inc.php`; TMDB-FRONT-112, formerly in `tmdb-front`). Rule set by Philippe on 2026-10-31: a representation added or changed here ships on both fronts in the same batch, and the contract lives in one place, README "Result representations: the contract for both fronts" (FASTAPI-TEXT2SQL-352): a new representation is a new table there first. Before committing a classifier change, run the offline census (recompute every export of the latest campaign with the old and the new module and diff the representations, as for -350): a rule that looks local can flip a hundred evals, as the first entity-ranking rule did.

Since 1.1.20 (FASTAPI-TEXT2SQL-351) a ranking on entity rows is **the metric the outer `ORDER BY` names first**, whatever else is projected; the column carries `"ordered": "asc" | "desc"` in `result_columns` and both fronts draw it. Three guards keep plain lists as grids: the default sort keys (`_DEFAULT_ENTITY_METRICS`, now with `IMDB_RATING`, `IMDB_RATING_WEIGHTED` and the stored `MOVIE_COUNT` / `SERIE_COUNT` of locations, technicals and collections) are never a ranking unless the model computed the column (`) AS MOVIE_COUNT`); an `ID_*` column that is not an entity key (`ID_CRITERION_SPINE`) and a year or decade alias (`DECADE`, `DECENNIE`, `ANNEE`) are not metrics; image rows are never ranked. Census of 2026-11-02 on the 1.1.19 campaigns: 14 flips in English (13 rankings gained, 1125 revenue, 2214 budget, 2513 seasons, 270 and 2557 runtime, 474 total revenue, the FILM_COUNT rankings 45, 352, 413, 439, 446, 2511, 2519; one lost, 2323 "list all professions", technicals in their default `MOVIE_COUNT` order) and 16 in French (the same plus 197 and 2447); on the phase 1 bank, 2571, 2574, 2575, 2576 and 2579 become rankings, the compare questions 2590, 2591 and 2595 come out as a ranking of two with the value shown, and a ranking by rating (2573, 2578, 2216) stays a grid until the intent of 1.2.0 tells it from the default sort.


Since FASTAPI-TEXT2SQL-354 (coded 2026-11-08, on 1.1.20) `classify_result` also takes the question's intent (`result_intent.core_intent`, -353) as a **prior, never an order**: `compare` with a value column, or `value` on rows that are not a ranking, is `value-cards`; `rank` makes bars of a default sort key only when the question names that quantity (2573, 2578; "the best romance movies" stays a grid); it also returns `representation_options` (the chips) and `summary_facts` (the caption and spoken line), and marks the value column `"focus": true`. Without an intent the representation is exactly the -351 one. `checks/census-result-shape.py` passes the intent the export carries, else the keyword rules on the question (`--intent off` for the shape alone); on the latest execution per question of the two 1.1.20 campaigns the shape assertions go from 60 to 80 of 82 in English and 79 of 82 in French, the one unplanned flip being 2550 (a total answered with 30 film rows, `card-grid` asserted, now `value-cards`). Phase 2 lot A (coded 2026-11-10, still on 1.1.20) adds three forms under the same prior: `timeline` (a `value` task whose value column is a date: "when were the Alien films released?"), `sequence-strip` (a `sequence` task with the rows in date or collection order), `trend-columns` (a `trend` task on a grouped aggregate of one period column plus a metric); the keyword rules read "when"/"quand"/"in which years" as `value` on `release_date`, and no longer read "longs métrages" as runtime. Contract and renderers: README, *Result representations*.
---

## Run pyflakes before committing Python, and read the "undefined name" lines

```bash
uv run --with pyflakes python -m pyflakes *.py | grep "undefined name"
```

Blocking. On 2026-08-29 a refactor renamed a variable and left one reader behind; every embeddings resolution raised `NameError` (500) and neither `ast.parse` nor `import` caught it. A refactor that moves a definition is verified by finding who else read the old name.

## A new shell script needs its executable bit set IN GIT, not on disk

`core.filemode` is false in this checkout, so `chmod +x` changes nothing git records and the VPS answers `Permission denied`. It has cost three deployments.

```bash
git update-index --chmod=+x path/to/script.sh
git ls-files -s '*.sh'          # every one of them must read 100755
```

Prefer `bash script.sh` over `./script.sh` when a first run must not be about permissions.

## Code conventions

- **Hungarian notation** for variables (legacy style): `str` strings, `lng` integers, `dbl` floats, `arr` lists, `int` boolean-like flags (`strapiversion`, `lngpage`, `intcleanupenabled`).
- **Function naming**: public pipeline entry points use `f_` (`f_text2sql`, `f_entity_extraction`); private helpers use `_`.
- **Docstrings**: Google-style on public functions.
- **Error handling**: broad try/except with console logging; surface failures via the `error` field and the `messages` trace. Database execution errors are not returned raw to clients; they go through the entity identification retry path when enabled.
- **JSON serialization**: `logs.decimal_serializer()` for `Decimal` and `datetime`.
- **Encoding**: Markdown, prompts, JSON config and logs are UTF-8 with non-ASCII names; avoid operations that rewrite them with mojibake.

---

## Applying a `.sql` file on the VPS: `runsqlvaugouindb.sh`, always

Evaluation-bank scripts (in `text2sql-eval`) and `maintenance/*.sql` run with the `tools` runner, never a hand-built `docker exec ... mariadb`. The `.sql` must be pushed first.

```bash
cd ~/docker/fastapi-text2sql-blue         # the clone of the serving instance (blue, green, violet, brown)
git pull
~/docker/tools/runsqlvaugouindb.sh ~/docker/text2sql-eval/<file>.sql
# result: ~/docker/text2sql-eval/<file>-YYYYMMDD.txt, errors included
```

`-f` overwrites a same-day result, `-e` stops at the first error. The `pull` also stages the code the next restart of that instance loads. After an evaluation-bank change, rescore with Phase 20 (offline, no token). Reference: `tools/AGENTS.md`, "Running a .sql file".

## SQL handling rules

- **Escaping**: doubled single quotes (`'O''Brien'`), never backslash, which breaks MariaDB. Use `entity._sql_escape_literal()`.
- **Pagination**: LLM-emitted `LIMIT` / `OFFSET` clauses are stripped by regex; a smaller LLM-defined limit is respected.
- **Ambiguous questions**: when the LLM cannot produce a valid query or placeholders stay unresolved, set `ambiguous_question_for_text2sql = True`, skip execution, surface the explanation in `error`. **A new way to end without rows gets an `error_code` and an `answer` a visitor can read** (FASTAPI-TEXT2SQL-295): `error` is printed by older clients, so never put a pipeline note in it; the declined question is worded in `question_decline.py` (`clarification_needed`, `unanswerable_question`), and an `answer` written before a query that never returned is replaced. The legacy `##AMBIGUOUS##` marker is gone; do not reintroduce it.
- **Read-only**: generated SQL is SELECT only; never add write queries to prompt examples or generated paths. Cache writes live in `sql_cache.py`, cleanup deletes in `cleanup.py`. Prefer parameterized SQL for application-owned queries.

## Messages array invariant

Every step appends `TextMessage(position=position_counter, text=...)` then increments the counter. Delegated calls (`entity.resolve_entities()`, `_retry_with_resolved_complex_question()`) return the updated counter in their result dict; on an entity identification retry the outer and inner messages are renumbered and merged.

## Cache API-version filtering

Cache reads and writes take the **formatted** version (`XXX.YYY.ZZZ`, from `format_api_version()`), never the raw `strapiversion`; the `sql_cache` helpers receive it as a parameter, so pass it through. Lookups also filter on `UI_LANGUAGE`, with `OR UI_LANGUAGE IS NULL` for older rows. An empty result is never cached (Gotcha #8b); an `authoritative_empty` vision identification is.

---

## Version management workflow

When updating prompt templates, schema, or resolver behavior:
1. Edit the hot-reloaded file in `data/` directly (no versioned filename suffix).
2. Bump `strapiversion` in `main.py` only when the user explicitly asks for a version bump. The new version goes to an instance that is not serving (even versions on blue or violet, odd on green or brown), so the client table above applies.
3. Restart only if you also touched `*.py`, in the checkout of the instance that should carry the code (`restart.sh` takes the name from `INSTANCE_NAME` or the folder suffix and the port from `API_PORT`, and refuses a folder without `.env`, a missing port or a port another instance declares). Never infer the serving instance from which checkout was restarted last: ask `GET /` (`instance`) and the clients.
4. If `intcleanupenabled = True`, startup cleanup purges cached queries of the previous version.
5. If you do not bump after a prompt/config change, tell the user that current-version cache rows may still shadow the new behavior. The same holds for the recognition cache of `vision_cache.py`.

## Verification workflow

Pick verification by blast radius, and say exactly what was not run and why when MariaDB, ChromaDB, keys or quota are unavailable.

- **Live checks go through the `verify-api` skill** (`.claude/skills/verify-api/`): a CLI that drives a running instance like a client (`instances`, `doctor`, `ask`, `entity`, `compare`, `smoke`, `upload`), with cache write off, and saves every response under `.verify-api/` (git-ignored) as evidence; its `features/` folder maps every feature of the API to the request that reaches it and the fields to read. Run it yourself before calling a change done, rather than asking Philippe to look. When a request or response field, an endpoint or an expected answer changes, update the matching `features/*.md` and `features/smoke.json` in the same commit.

- Python-only change: the narrowest relevant check, plus pyflakes.
- Prompt, placeholder, resolver, cache or schema-facing change: representative `/search/text2sql` questions, with `store_to_cache=false` when inspecting behaviour.
- Evaluation-sensitive change: a focused evaluator subset before a full run (`../text2sql-eval/README.md`).
- Offline checks (no API, no database): `checks/verif-samples-cached.py` (`GET /samples?cached=true` and the cache fill script), `checks/verif-114.py` (vision path), `checks/test-vision-homonyms.py` (vision identity), `checks/test-complex-identity.py` (homonym check of the entity identification retry: works, -355; persons, -372), `checks/verif-311.py` (answer-entity guard), `uv run --no-project --with pydantic --with tzdata checks/verif-061.py` (feedback model, cache bypass and its degradation, request id), `checks/verif-274.py` (reasoning families), `uv run --with "fastapi>=0.104.1" --with httpx checks/verif-308.py` then `verif-114.py` (serialization), `checks/test-wikipedia-md-mentions.py` (Wikipedia Markdown and mentions), `uv run --no-project checks/verif-295.py` (declined question: `error_code`, visitor `answer`, no verdict without a query), `checks/test-result-intent.py` (intent parser, keyword rules, RESULT_INTENT cache degradation, -353; value-cards, intent rankings, options and summary facts, -354; timeline, sequence-strip, trend-columns and the "when" rule, phase 2 lot A). Live bench of the intent call (OpenAI, a few cents): `uv run --no-project --with-requirements requirements.txt checks/bench-result-intent.py --labels ../text2sql-eval/update-evaluations-intent-task-20261108.txt` (task on the labelled bank, then the entity label one-word against intent).
- **Prefer the MCP tools over raw `curl` for entity-endpoint checks**, and propose them: the `get_*` tools on `https://www.vaugouin.com/mcp` return the endpoint JSON verbatim from the same deployed app, so one call validates both surfaces.

---

## Common gotchas (do NOT step on these)

### Gotcha #1 — SQL Quote Escaping
`''`, never `\'`. See *SQL handling rules*.

### Gotcha #2 — Cache API Version Filtering
Pass the formatted version to `sql_cache` helpers. See *Cache API-version filtering*.

### Gotcha #3 — ChromaDB Document IDs
`{entity}_{id}_{lang}`; the language drives the SQL field through the `languages` map.

### Gotcha #4 — Entity Variable Matching in Embeddings Cache
A cached candidate document is only accepted when **all** extracted entity variables appear in it (`if all(var in doc_entity_vars for var in entity_variables)` in `main.py`).

### Gotcha #5 — Messages Position Counter
Always increment after appending. See *Messages array invariant*.

### Gotcha #6 — Database Connection Lifecycle
Open once per request, pass it around, close in a `finally`. Never call `get_db_connection()` inside loops.

### Gotcha #7 — Custom Embedding Function Interface
`OpenAIEmbeddingFunction` must implement both `__call__()` (batch) and `embed_query()` (single query).

### Gotcha #8 : Entity Identification Retry Recursion Guard
The stronger-model retry only fires when `complex_question_already_resolved = False`; the recursive call sets it to `True`.

### Gotcha #8b : An empty result is never cached (FASTAPI-TEXT2SQL-212)
All four cache tiers go through the single `store_to_cache_allowed` / `retry_store_allowed` gate; never reintroduce a bare `request.store_to_cache` in a write. Why, and the `CACHE_EMPTY_RESULTS=1` override: `README.md`.

### Gotcha #8c : Signal (d) of the no-results guard reads the SQL, not the resolution (FASTAPI-TEXT2SQL-211)
`sql_shapes.detect_person_role_collapse` is a **suspicion, not a proof**, deliberately: firing wrongly costs one stronger-model call on an already empty result, missing it hands the user a silent "no results". Before widening it, run `analyze-complex-retry-logs.py` and read its `person-role collapse` column.

### Gotcha #8d : A retried request writes two log files (FASTAPI-TEXT2SQL-241)
Skip the inner file when counting questions over `logs/`; the outer file is the complete record. See *Retries, rescues and the cache*.

### Gotcha #9 — Closed-vocabulary resolution: order, and where aspect ratios live
Canonical exact match runs **before** alias match in `_resolve_closed_vocab`, so remapping noisy DB variants onto one form means **excluding them from the canonicals in the loader query**, never adding an alias. Aspect ratios are rows of `T_WC_T2S_TECHNICAL` (`TECHNICAL_TYPE='aspect_ratio'`, dot-decimal `DESCRIPTION`), resolved through `{{Technical_formatN}}` and `T_WC_T2S_MOVIE_TECHNICAL`; there is no `Aspect_ratio` placeholder and no `T_WC_T2S_MOVIE.ASPECT_RATIO` filter. The placeholder table is in `README.md`.

### Gotcha #10 — Regex Placeholders Reject Malformed Values
See *Placeholder dispatch order*: prefix order, and `is_numeric` follows the target column's SQL type.

### Gotcha #11 — MCP Mount Path
`app.mount("", mcp_app)` (empty string), not `"/mcp"`: FastMCP's routes already live under `/mcp/...`, so mounting under `/mcp` produces `/mcp/mcp`.

### Gotcha #12 — The Fork-Join Must Be Joined
Do not move the join of `plan_entity_resolutions()`, and do not add a `return` between the fork and it. See *Pipeline scheduling and the fork-join*.

### Gotcha #13 : An image_ref is a client string, never a path (FASTAPI-TEXT2SQL-275)
Every `image_ref` goes through `uploads.parse_image_ref()` first; never join it to a folder or `basename()` it. A new format needs its signature in `uploads.py`, `_IMAGE_REF_PATTERN` and `_MEDIA_TYPES`, and only if the vision model reads it (HEIC refused: no image decoder on a path handling a stranger's bytes).

### Gotcha #14 : The vision model identifies, it never writes the question (FASTAPI-TEXT2SQL-114)
`compose_vision_question()` builds the question from `items[]` in code, so cached and fresh turns compose the same question. The path is a **pre-stage**, not a recursive re-entry (one log file): do not "harmonise" it with the retry helper. `_call_vision_llm` is OpenAI only, deliberately. See `doc/vision-pre-stage.md`; `checks/verif-114.py` asserts the invariant.

---

## Database tables and naming

Prompt-visible schema rules: `data/text_to_sql.md`. DDL: `doc/sql/` (`*-tables.sql`, and the `*-rapidfuzz.sql` generated columns and indexes RapidFuzz needs). Entity roster: `README.md` (*Database Schema Coverage*). The cache tables are described in `doc/pipeline-internals.md` and `doc/vision-pre-stage.md`. The API reads the `T_WC_T2S_*` copies (genres, also-known-as), not the `T_WC_TMDB_*` sources. When SQL-facing behaviour changes, update `data/text_to_sql.md`; edit `doc/sql/` only on request.

Naming, to preserve in any new SQL: uppercase snake case (the TMDb genre source tables keep legacy lowercase `id` / `name`); `T_WC_*` persistent, `T_WC_T2S_*` read-model, `T_WC_TMDB_*`, `T_WC_WIKIDATA_*` (staging `STG_T_WC_WIKIDATA_*`), `T_WC_WIKIPEDIA_*`; join tables `T_WC_T2S_{PARENT}_{CHILD}`; keys `ID_{ENTITY}` or `ID_ROW`, foreign keys reuse the referenced name; `DAT_*` dates, `TIM_*` datetimes, `IS_*` or legacy `DELETED` flags, `DISPLAY_ORDER`, `*_COUNT`, `*_PATH`, `_FR` suffixes and `LANG` rows, `*_NORM` / `*_KEY` RapidFuzz columns with `POPULARITY` tie-breakers; indexes keep the mixed legacy style (`IDX_*`, `UK_*`, `FK_*`, `ft_*`).

---

## Build & deployment (Docker)

Build and run are in `README.md` § *Docker Deployment* and `restart.sh`. The version no longer picks the instance or the port (FASTAPI-TEXT2SQL-412); see *Instances* above and `doc/instances.md`. The crons (`archive-logs.sh`, `purge-uploads.sh`) run from `~/docker/fastapi-text2sql-ops`, a clone with no `.env` that is never started.

### One clock: Paris time, with its offset (FASTAPI-TEXT2SQL-328)

Every date a human reads is **Europe/Paris with its offset**, through `logs.now_paris()` / `PARIS_TZ`, never a fixed `+02:00` (host and container stay on UTC). Compare `uploads.deposited_at()` / `purge_after()` with `logs.now_paris()`, never `datetime.now()` (naive, raises `TypeError`). File names before 2026-10-19 are UTC with no offset; after, Paris time, and every log dict starts with `"ts"`, which is the value to read. Details: `doc/pipeline-internals.md`.

### `logs/` and `uploads/` are shared by every instance

Both are bind-mounted from `shared_data/fastapi-text2sql/` (mounts, retentions and the ownership trap: `README.md`). A log's instance is read from its `"instance"` key (since FASTAPI-TEXT2SQL-412; older records: the version component of the filename), never its path. Do not add the instance to the file name: its readers split it on `_`. `checks/verif-275.sh` verifies the shared mount, the cross-colour read included (`OTHER_BASE_URL=...`).

---

## Backlog (Nestor second-brain)

The prioritized backlog for this repo lives in the **Nestor** repo, not cloned alongside this one:

- This repo: `C:\Users\vaugo\Nestor\projets\t2s-backlog\repos\fastapi-text2sql.md`
- Cross-repo dashboard: `C:\Users\vaugo\Nestor\projets\t2s-backlog\index.md`

Consult it before implementing: tasks are `FASTAPI-TEXT2SQL-NNN` with status, priority and quick-wins. These are local paths on Philippe's PC; they do not resolve on the VPS or on cloud agents.
