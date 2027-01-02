import pandas as pd 
import numpy as np 
import psutil

import os
import json
import re
import base64
import contextvars
import threading
import time
from typing import Optional

import data_watcher
import gemini_cache
import json_guardrails
import llm_costs
import logs
import openai_key
from dotenv import load_dotenv
import openai
try:
    import anthropic as anthropic_sdk
except Exception:
    anthropic_sdk = None

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:
    genai = None
    genai_types = None

memory_info = psutil.virtual_memory()
print("Démarrage de l'API")
print(f"Total Memory: {memory_info.total / (1024 ** 3):.2f} GB")
print(f"Available Memory: {memory_info.available / (1024 ** 3):.2f} GB")
print(f"Used Memory: {memory_info.used / (1024 ** 3):.2f} GB")
print(f"Free Memory: {memory_info.free / (1024 ** 3):.2f} GB")
print(f"Memory Usage: {memory_info.percent}%")

dblavailableram=memory_info.available / (1024 ** 3)

# Text-to-SQL feature
strtext2sqlprompttemplate = "text_to_sql.md"
# LLM-TASKS-010: gpt-6-sol since 2026-10-03. Also serves SQL regeneration and the answer-entity
# guard retry.
# GPT-6-008: gpt-6.1-terra was adopted on 2026-11-10 and reverted the same day. As accurate (937
# against 927 EN, 926 against 919 FR on 1,069 questions) and cheaper ($1.59 per 1,000 calls against
# about $5), but slower at the standard tier: 4.14 s against 2.88 s median on 20 bank questions, too
# much for the voice path. Retest with text2sql-eval/latency-text2sql-models.py before switching.
strtext2sqlmodeldefault = "gpt-6-sol"

# Entity identification (stronger model)
strcomplexquestionprompttemplate = "complex_question.md"
# GPT-6-007 (2026-10-17, Philippe's decision): gpt-6.1-sol. Three arms on the escalated subset,
# same prompt, same day: on the questions both escalated, gpt-6.1-sol 28/48 EN and 38/65 FR,
# gpt-6-sol 26 and 36, gpt-4o 24 and 31 (retired by OpenAI on 2027-01-14). Cost: about +2.2 s
# median on the step (3.3 s against 1.1 s), escalated questions only.
# 2026-11-25 (Philippe's decision): gpt-6.2-sol. Escalated subset on 1.1.20, against gpt-6.1-sol
# on the same questions: 7 fixed, 1 lost, 81/96 EN and 88/114 FR, about 3 s on the step.
# gpt-6.2-astra did barely better (+9/-1) at about 3.6 times gpt-6.2-sol's cost.
strcomplexquestionmodeldefault = "gpt-6.2-sol"
# Answer-entity classification (decide result_entity from the ORIGINAL question).
# The strong model is used on purpose: this classification is AUTHORITATIVE over the
# text-to-SQL answer type (it drives the answer-entity guard), so a weak model that
# mistakes a filter phrase ("in the Criterion collection") for the answer would wrongly
# override a correct query. Isolated here so the cost/latency knob is easy to change.
# See f_classify_result_entity().
#
# `gpt-6-luna` since 2026-09-29, at effort `low` (the gpt-6 "cheapest" rung below). GPT-6-003
# benched it against gpt-4o on the 001.001.018 ground truth and it passed in both languages
# (EN 683 correct / 0 abstained / 2 decidable errors against gpt-4o's 654 / 31 / 2; FR +2
# decidable errors against its own noise floor of 4), unlike GPT-5.6 Luna, which confused the
# filter with the answer. About $0.06 per 1,000 calls against $1.46, and its 1.5 to 1.9 s
# median no longer reaches the response since the classifier runs in parallel
# (FASTAPI-TEXT2SQL-286). Known weak spot, unstable rather than systematic: French
# "profession + name" questions ("Directeur de la photographie Darius Khondji", "Auteur Mary
# Shelley") read as `movie` on about one pass in two. Jev was measured and not adopted
# (FASTAPI-TEXT2SQL-282).
strresultentitymodeldefault = "gpt-6-luna"

# Vision identification: read a deposited image and say which work or person it points at
# (FASTAPI-TEXT2SQL-114). Sixth LLM task of the pipeline, and the only one whose input is not
# text. The default is `gpt-6-astra` and not `gpt-4o` like the five others, on purpose: this is
# the model Philippe tried the feature on (2026-09-16, poster and frame both recognised, the
# reasoning model enumerating the clues it read), it is the one whose price the ~4 cents a photo
# figure was computed from, and its family is declared in the reasoning block below since
# FASTAPI-TEXT2SQL-274. Any other model is accepted, like everywhere else here, as long as it
# reads images: see _call_vision_llm, which supports the OpenAI families only and says so.
# 2026-11-23: the default moves to `gpt-6.2-sol`. Vision campaign on 1.1.20 (83 images per
# language): 53/83 EN and 53/83 FR, against 50 and 51 for gpt-6-astra and 53 and 51 for
# gpt-6.2-astra, for about a fifth of gpt-6-astra's cost (about 1.4 cents a photo at the standard tier).
strvisionprompttemplate = "vision_identification.md"
strvisionmodeldefault = "gpt-6.2-sol"

# The direct scalar answer (FASTAPI-TEXT2SQL-232, `stranswersinglevaluemodeldefault`,
# `f_answer_single_value`) was removed on 2026-10-15 by FASTAPI-TEXT2SQL-331: it answered a
# single cell worth 0 from the model's memory instead of the database (HARNESS-BRICKS-010).

# Sentinel that marks the boundary between the byte-stable static prefix and the
# dynamic suffix (the user question / ui_language) in the prompt templates. Used
# to place an explicit Anthropic `cache_control` breakpoint; stripped out for
# OpenAI/Gemini (whose caching is automatic/prefix-based and needs no marker).
CACHE_BOUNDARY_MARKER = "<!--CACHE_BOUNDARY-->"

# Prompt templates are loaded and kept up-to-date via the data_watcher module.
# They are initialized to empty strings here and populated synchronously by
# the register() calls below.
text2sql_prompt_template = ""
complex_question_prompt_template = ""
vision_identification_prompt_template = ""


def _on_text2sql_prompt_change(content: str) -> None:
    global text2sql_prompt_template
    text2sql_prompt_template = content


def _on_complex_question_prompt_change(content: str) -> None:
    global complex_question_prompt_template
    complex_question_prompt_template = content


def _on_vision_prompt_change(content: str) -> None:
    global vision_identification_prompt_template
    vision_identification_prompt_template = content


data_watcher.register(strtext2sqlprompttemplate, _on_text2sql_prompt_change)
data_watcher.register(strcomplexquestionprompttemplate, _on_complex_question_prompt_change)
data_watcher.register(strvisionprompttemplate, _on_vision_prompt_change)

load_dotenv()

# FASTAPI-TEXT2SQL-409: no OpenAI key is read from the environment. Every OpenAI call takes the
# key of the current request (header X-OpenAI-Key, openai_key.py), so each client pays for its
# own questions. The other providers keep their environment keys.
anthropic_api_key = os.getenv("ANTHROPIC_API_KEY")
google_api_key = os.getenv("GOOGLE_API_KEY")
openrouter_api_key = os.getenv("OPENROUTER_API_KEY")

print("LLM API keys loaded:")
print("- OpenAI: per request (header X-OpenAI-Key), none read from the environment")
print("- ANTHROPIC_API_KEY:", "found" if anthropic_api_key else "missing")
print("- Google: per request (header X-Google-Key) since 2026-12-14; GOOGLE_API_KEY",
      "found but not used for requests" if google_api_key else "missing")
print("- OPENROUTER_API_KEY:", "found" if openrouter_api_key else "missing")


def _normalize_llm_model(model_name: str, default_value: str) -> str:
    """Normalize an optional model selector by resolving blank and default values."""
    if model_name is None:
        return default_value
    m = str(model_name).strip()
    if m == "" or m.lower() == "default":
        return default_value
    return m


# Per-request buffer of OpenAI prompt-cache observations, surfaced into the
# /search/text2sql response `messages` array by main.py. Isolated per request via
# contextvars: FastAPI runs each request in its own task, which copies the context,
# so concurrent requests never mix events. The entity identification retry re-enters the
# endpoint in the SAME task/context, so it shares this buffer on purpose (main.py
# only resets it for the outer call, keyed on complex_question_already_resolved).
_prompt_cache_events: "contextvars.ContextVar" = contextvars.ContextVar(
    "prompt_cache_events", default=None
)


def reset_prompt_cache_events() -> None:
    """Install a fresh, empty prompt-cache event buffer for the current request."""
    _prompt_cache_events.set([])


def drain_prompt_cache_events() -> list:
    """Return the collected prompt-cache events and clear the buffer.

    Returns an empty list when no buffer was installed (no LLM call happened, or
    the caller never opted in via reset_prompt_cache_events()).
    """
    events = _prompt_cache_events.get()
    if not events:
        return []
    _prompt_cache_events.set([])
    return events


# FASTAPI-TEXT2SQL-296. Per-request token usage, one entry per task label, summed over the
# calls that label made. The prompt-cache messages above carried input and cached tokens and
# threw the rest of the usage object away, so the output bill was unmeasured, and on a
# reasoning model (GPT-6) the reasoning tokens, billed at the OUTPUT price, were invisible.
# Same lifecycle as the cache buffer: reset once by the outer request, shared with the
# entity identification retry, which re-enters the endpoint in the same context, so a retried
# request reports the calls of both passes. Unlike the cache buffer it is never drained,
# only read, because the inner pass ends before the outer one and must not empty it.
_llm_usage: "contextvars.ContextVar" = contextvars.ContextVar("llm_usage", default=None)
# asyncio.to_thread copies the context, so the worker threads of one request mutate the SAME
# dict, and two of them can run at once (entity resolution overlaps the text2sql call).
_llm_usage_lock = threading.Lock()


def reset_llm_usage() -> None:
    """Install fresh, empty token-usage accumulators (LLM and embeddings) for the request."""
    _llm_usage.set({})
    _embedding_usage.set({})


# FASTAPI-TEXT2SQL-337. The text-embedding-3-large calls made by ChromaDB queries (entity
# resolution, anonymized cache lookup) were neither counted nor priced. They get their own
# accumulator rather than a task in `llm_usage`, because every reader of `llm_usage` (the
# evaluator's token columns, analyze-usage-logs.py, pipeline-3d) sums its entries as chat
# calls, and an embedding has no output, no cache and a price fifty times lower.
_embedding_usage: "contextvars.ContextVar" = contextvars.ContextVar("embedding_usage", default=None)


def record_embedding_usage(model: str, prompt_tokens: int, estimated: bool = False) -> None:
    """Add one embeddings call to the request accumulator; a no-op outside a request.

    2026-12-14: a request can embed with two models (a Gemini search that fell back to OpenAI),
    so the calls are also kept per model in `by_model`, which llm_costs prices one by one. The
    top-level `model` stays for the readers of the old shape: the single model, or "a,b" when
    two served (left unpriced at that level, as a mixed task already is). `estimated` marks
    tokens counted by this API rather than by the provider (Gemini reports none).
    """
    usage = _embedding_usage.get()
    if usage is None:
        return
    with _llm_usage_lock:
        # setdefault, not "if not usage": a failure noted first (record_embedding_failure) leaves
        # the dict non-empty without these keys, and the next call raised KeyError 'calls'.
        usage.setdefault("calls", 0)
        usage.setdefault("prompt_tokens", 0)
        usage.setdefault("by_model", {})
        usage["calls"] += 1
        usage["prompt_tokens"] += int(prompt_tokens or 0)
        entry = usage["by_model"].setdefault(model, {"model": model, "calls": 0, "prompt_tokens": 0})
        entry["calls"] += 1
        entry["prompt_tokens"] += int(prompt_tokens or 0)
        if estimated:
            entry["tokens_estimated"] = True
        usage["model"] = ",".join(sorted(usage["by_model"]))


def record_embedding_failure(strcollection: str, strwhy: str) -> None:
    """Note a collection search that no provider could answer (it returned no candidate)."""
    usage = _embedding_usage.get()
    if usage is None:
        return
    with _llm_usage_lock:
        usage.setdefault("failures", []).append({"collection": strcollection, "reason": strwhy[:300]})


def snapshot_usage_fields() -> dict:
    """The four usage fields of a Text2SQLResponse, priced (FASTAPI-TEXT2SQL-337, -338).

    Returns {"llm_usage", "embedding_usage", "llm_cost", "server_usage"}: the per-task tokens,
    each entry now carrying its `cost_usd`, the embeddings calls, the request's provider cost
    summary (all three None when nothing was called, a cache hit), and the server's share so
    far (logs.server_usage: time, CPU, SQL and ChromaDB waits, euros), None outside a request.
    """
    llm_usage = snapshot_llm_usage()
    embedding_usage = _embedding_usage.get()
    if embedding_usage:
        with _llm_usage_lock:
            embedding_usage = dict(embedding_usage)
            if "by_model" in embedding_usage:
                embedding_usage["by_model"] = {k: dict(v) for k, v in embedding_usage["by_model"].items()}
            if "failures" in embedding_usage:
                embedding_usage["failures"] = list(embedding_usage["failures"])
    else:
        embedding_usage = None
    try:
        llm_cost = llm_costs.request_cost(llm_usage, embedding_usage)
    except Exception as cost_error:
        # Never let the cost estimate break a request.
        print(f"[llm-cost] pricing failed: {cost_error}")
        llm_cost = None
    try:
        server_usage = logs.server_usage() or None
    except Exception as server_error:
        print(f"[server-usage] snapshot failed: {server_error}")
        server_usage = None
    return {"llm_usage": llm_usage, "embedding_usage": embedding_usage, "llm_cost": llm_cost,
            "server_usage": server_usage}


def snapshot_llm_usage() -> Optional[dict]:
    """Return a copy of the per-task token usage of the current request, None if nothing ran.

    Shape: {task: {"model", "calls", "prompt_tokens", "cached_tokens", "completion_tokens",
    "reasoning_tokens", "cache_write_tokens"}}. cache_write_tokens (PROMPT-CACHING-010) is the
    part of the uncached input billed as a cache write, 1.25x on gpt-5.6 and later;
    cache_write_1h_tokens, present only on Anthropic tasks, is the part of it written to the
    1-hour cache and billed 2x input. prompt_tokens INCLUDES cached_tokens (OpenAI's convention), so the
    uncached input is the difference. completion_tokens INCLUDES reasoning_tokens, which is how
    OpenAI bills them: the visible output is the difference. A provider that does not report a
    figure leaves it at 0, never at a guess.
    """
    usage = _llm_usage.get()
    if not usage:
        return None
    with _llm_usage_lock:
        return {task: dict(entry) for task, entry in usage.items()}


def _record_llm_usage(label: str, model_norm: str, *, prompt_tokens=0, cached_tokens=0,
                      completion_tokens=0, reasoning_tokens=0, cache_write_tokens=0,
                      cache_write_1h_tokens=0, cache_storage_token_hours=0.0,
                      count_call=True) -> None:
    """Add one call's usage to the request accumulator; a no-op outside a request.

    count_call=False adds tokens without a call: a Gemini cache creation, billed apart from
    the generate_content call that follows it (gemini_cache.py)."""
    usage = _llm_usage.get()
    if usage is None:
        return
    with _llm_usage_lock:
        _add_llm_usage(usage, label, model_norm, prompt_tokens, cached_tokens,
                       completion_tokens, reasoning_tokens, cache_write_tokens,
                       cache_write_1h_tokens, cache_storage_token_hours, count_call)


def _new_llm_usage_entry(model_norm: str) -> dict:
    return {
        "model": model_norm, "calls": 0, "prompt_tokens": 0, "cached_tokens": 0,
        "completion_tokens": 0, "reasoning_tokens": 0, "cache_write_tokens": 0,
    }


def _add_llm_usage(usage, label, model_norm, prompt_tokens, cached_tokens,
                   completion_tokens, reasoning_tokens, cache_write_tokens=0,
                   cache_write_1h_tokens=0, cache_storage_token_hours=0.0,
                   count_call=True) -> None:
    entry = usage.setdefault(label, _new_llm_usage_entry(model_norm))
    if model_norm not in str(entry["model"]).split(","):
        # One label, two models: only the Gemini fallback chain can do that. Say so rather
        # than attribute the second model's tokens to the first.
        entry["model"] = f"{entry['model']},{model_norm}"
    if count_call:
        entry["calls"] += 1
    entry["prompt_tokens"] += int(prompt_tokens or 0)
    entry["cached_tokens"] += int(cached_tokens or 0)
    entry["completion_tokens"] += int(completion_tokens or 0)
    entry["reasoning_tokens"] += int(reasoning_tokens or 0)
    entry["cache_write_tokens"] = entry.get("cache_write_tokens", 0) + int(cache_write_tokens or 0)
    if cache_write_1h_tokens:
        # Only Anthropic writes to a 1-hour cache; the key stays absent elsewhere.
        entry["cache_write_1h_tokens"] = (entry.get("cache_write_1h_tokens", 0)
                                          + int(cache_write_1h_tokens))
    if cache_storage_token_hours:
        # Only a Gemini explicit cache bills storage; the key stays absent elsewhere.
        entry["cache_storage_token_hours"] = round(
            entry.get("cache_storage_token_hours", 0.0) + float(cache_storage_token_hours), 3)


# TEXT2SQL-EVAL-002 (2026-10-18). OpenAI Flex processing, asked per request by the evaluator
# (`flex_processing`): billed at Batch API rates, half the standard price on the GPT-6 line, but
# slower, and refused with a 429 "Resource Unavailable" (not billed) when OpenAI lacks capacity.
# Same lifecycle as the two buffers above: set by the outer request, inherited by the
# entity identification retry, copied into worker threads by asyncio.to_thread.
_flex_processing: "contextvars.ContextVar" = contextvars.ContextVar("flex_processing", default=False)
# Flex is offered on the reasoning lines only; gpt-4o and gpt-4.1 are not on OpenAI's Flex list.
# The o-series is left out too: it goes through the Responses API route first, which stays at
# the standard tier. Claude, Gemini and OpenRouter models never see the flag.
_FLEX_MODEL_PREFIXES = ("gpt-5", "gpt-6")
# A Flex call is retried this many times in all, then sent once at the standard tier so a
# campaign always reaches its end (Philippe's decision: the run finishes, the fallback is counted).
OPENAI_FLEX_MAX_ATTEMPTS = max(1, int(os.getenv("OPENAI_FLEX_MAX_ATTEMPTS", "5")))
_FLEX_RETRY_WAITS_SECONDS = (5, 15, 30, 60)
# OpenAI's Flex guide raises the client timeout to 15 minutes; the SDK default is 10.
OPENAI_FLEX_TIMEOUT_SECONDS = float(os.getenv("OPENAI_FLEX_TIMEOUT_SECONDS", "900"))
# Tasks that never ask for Flex, even on a Flex request (cache labels, comma-separated). Default
# result_entity: a gpt-6-luna call of about 700 tokens, where Flex saves $0.00002 and, when
# OpenAI lacks Flex capacity, costs up to four retries (5 + 15 + 30 + 60 s). Measured on the
# 1.1.20 campaign of 2026-11-04: result_entity averaged 20.6 s on Flex against 1.4 s at the
# standard tier on 1.1.19, and made the whole question three times slower.
OPENAI_FLEX_EXCLUDED_TASKS = frozenset(
    t.strip() for t in os.getenv("OPENAI_FLEX_EXCLUDED_TASKS", "result_entity").split(",") if t.strip())


def set_flex_processing(enabled: bool) -> None:
    """Ask for OpenAI Flex processing on every eligible chat call of the current request."""
    _flex_processing.set(bool(enabled))


# FASTAPI-TEXT2SQL-347 (2026-10-28). OpenAI Fast mode (`service_tier="fast"`, the former Priority
# processing; "priority" is served back as "fast"), asked per TASK, not per request: faster and
# steadier token generation for about twice the standard price (aggregators), no latency SLA.
# The set holds the cache labels of the tasks that asked for it ("entity_extraction", "text2sql",
# "complex_question", "result_entity"). Same lifecycle as _flex_processing. On a task that asked
# for Fast, Fast wins over a request-wide Flex: the per-task choice is the more specific one.
# No "ultrafast" value exists on chat.completions for our key (probed 2026-10-28).
_fast_tasks: "contextvars.ContextVar" = contextvars.ContextVar("fast_tasks", default=frozenset())
_FAST_MODEL_PREFIXES = ("gpt-5", "gpt-6")


def set_fast_tasks(labels) -> None:
    """Ask for OpenAI Fast mode on the chat calls of these tasks (cache labels) in this request."""
    _fast_tasks.set(frozenset(str(label) for label in (labels or ()) if label))


def fast_tasks_enabled() -> list:
    """The tasks of the current request that asked for Fast mode, sorted."""
    return sorted(_fast_tasks.get())


# FASTAPI-TEXT2SQL-410 (2026-11-15). OpenAI Ultrafast mode (`service_tier="ultrafast"`), the tier
# above Fast: about six times the standard price (developers.openai.com pricing, read 2026-11-15:
# gpt-6.1-sol $12 / $60 per 1M tokens against $2 / $10), no speed figure published by OpenAI.
# Asked per task like Fast. Two limits from OpenAI's Ultrafast guide decide the code below:
# only gpt-6-astra and gpt-6.1-sol have it, and it is served on the Responses API, not on
# chat.completions, the route every other GPT-6 call of this pipeline takes (-274). So an
# Ultrafast task goes through responses.create, without the explicit cache breakpoint of the
# chat route (-304), which that route does not take in this form. A task that asks for
# Ultrafast on another model, or whose Ultrafast call is refused (400), falls back to Fast:
# the person who asked wanted speed. On a task that asks for both, Ultrafast wins.
_ultrafast_tasks: "contextvars.ContextVar" = contextvars.ContextVar("ultrafast_tasks", default=frozenset())
# gpt-6.2-astra and gpt-6.2-sol added 2026-11-17: OpenAI's launch page gives Ultrafast on both.
_ULTRAFAST_MODELS = frozenset({"gpt-6-astra", "gpt-6.1-sol", "gpt-6.2-astra", "gpt-6.2-sol"})


def set_ultrafast_tasks(labels) -> None:
    """Ask for OpenAI Ultrafast mode on the calls of these tasks (cache labels) in this request."""
    _ultrafast_tasks.set(frozenset(str(label) for label in (labels or ()) if label))


def ultrafast_tasks_enabled() -> list:
    """The tasks of the current request that asked for Ultrafast mode, sorted."""
    return sorted(_ultrafast_tasks.get())


def _uses_openai_ultrafast(model_norm: str, cache_label: str) -> bool:
    return (cache_label in _ultrafast_tasks.get()
            and str(model_norm).strip().lower() in _ULTRAFAST_MODELS)


def _uses_openai_fast(model_norm: str, cache_label: str) -> bool:
    # FASTAPI-TEXT2SQL-410: a task that asked for Ultrafast on a model without it gets Fast.
    return ((cache_label in _fast_tasks.get() or cache_label in _ultrafast_tasks.get())
            and str(model_norm).strip().lower().startswith(_FAST_MODEL_PREFIXES))


def flex_processing_enabled() -> bool:
    """True when the current request asked for OpenAI Flex processing."""
    return bool(_flex_processing.get())


# 2026-11-17: the GPT-6.2 line refuses Flex with a 400 ("This model does not support
# service_tier=flex. Use background=true with background_options.completion_window instead."),
# seen on every entity identification call of the first 6.2 campaign. A 400 is not retried by
# _openai_flex_call, so the whole entity identification step failed. These models go to the standard tier.
_FLEX_UNSUPPORTED_MODEL_PREFIXES = ("gpt-6.2-",)


def _uses_openai_flex(model_norm: str, cache_label: str = "") -> bool:
    name = str(model_norm).strip().lower()
    return (flex_processing_enabled()
            and cache_label not in OPENAI_FLEX_EXCLUDED_TASKS
            and name.startswith(_FLEX_MODEL_PREFIXES)
            and not name.startswith(_FLEX_UNSUPPORTED_MODEL_PREFIXES))


def _is_flex_unsupported(error: Exception) -> bool:
    """A 400 saying the model has no Flex tier: the call is worth one try at the standard tier."""
    text = str(error).lower()
    return isinstance(error, openai.BadRequestError) and "service_tier" in text and "flex" in text


def _record_service_tier(label: str, model_norm: str, response, *, flex_retries: int = 0,
                         flex_fallback: bool = False) -> None:
    """Note in the request usage which tier OpenAI served, and what Flex cost in retries.

    Adds three keys to the task's `llm_usage` entry: `service_tier` (the tier the response
    reports, comma-joined if calls of one task differ), `flex_retries` (failed Flex attempts
    that were retried) and `flex_fallbacks` (calls that ended at the standard tier).
    """
    usage = _llm_usage.get()
    if usage is None:
        return
    served = str(getattr(response, "service_tier", None) or "unknown")
    with _llm_usage_lock:
        entry = usage.setdefault(label, _new_llm_usage_entry(model_norm))
        tiers = [t for t in str(entry.get("service_tier") or "").split(",") if t]
        if served not in tiers:
            tiers.append(served)
        entry["service_tier"] = ",".join(tiers)
        entry["flex_retries"] = entry.get("flex_retries", 0) + int(flex_retries)
        entry["flex_fallbacks"] = entry.get("flex_fallbacks", 0) + (1 if flex_fallback else 0)


def _is_flex_retryable(error: Exception) -> bool:
    """A Flex failure worth another attempt: no capacity (429), timeout, connection, 5xx."""
    return isinstance(error, (openai.RateLimitError, openai.APITimeoutError,
                              openai.APIConnectionError, openai.InternalServerError))


def _openai_flex_call(send, *, label: str, model_norm: str):
    """Run `send(extra_kwargs)` at the Flex tier with retries, then once at the standard tier.

    `send` performs the OpenAI call with the given extra keyword arguments and returns the
    response. Errors that another attempt cannot cure (a 400, an authentication error) are
    raised at once, exactly as on the standard path.
    """
    last_error = None
    for attempt in range(1, OPENAI_FLEX_MAX_ATTEMPTS + 1):
        try:
            response = send({"service_tier": "flex"})
            _record_service_tier(label, model_norm, response, flex_retries=attempt - 1)
            return response
        except Exception as error:
            if _is_flex_unsupported(error):
                # A model OpenAI later takes off Flex: no point retrying, go straight to standard.
                print(f"[flex] {label} {model_norm}: Flex refused for this model ({error}); "
                      "one call at the standard tier.")
                response = send({})
                _record_service_tier(label, model_norm, response, flex_fallback=True)
                return response
            if not _is_flex_retryable(error):
                raise
            last_error = error
            if attempt < OPENAI_FLEX_MAX_ATTEMPTS:
                wait = _FLEX_RETRY_WAITS_SECONDS[min(attempt - 1, len(_FLEX_RETRY_WAITS_SECONDS) - 1)]
                print(f"[flex] {label} {model_norm}: attempt {attempt}/{OPENAI_FLEX_MAX_ATTEMPTS} "
                      f"failed ({type(error).__name__}: {error}); retrying in {wait} s.")
                time.sleep(wait)
    print(f"[flex] {label} {model_norm}: {OPENAI_FLEX_MAX_ATTEMPTS} Flex attempts failed "
          f"({type(last_error).__name__}: {last_error}); one call at the standard tier.")
    response = send({})
    _record_service_tier(label, model_norm, response, flex_retries=OPENAI_FLEX_MAX_ATTEMPTS - 1,
                         flex_fallback=True)
    return response


def _record_prompt_cache_event(message_text: str) -> None:
    """Print a prompt-cache observation and record it for the API response messages.

    Each provider logger builds a ready-to-display summary string; main.py drains
    these and appends them to the /search/text2sql response `messages` array.
    """
    print("[prompt-cache] " + message_text)
    buffer = _prompt_cache_events.get()
    if buffer is not None:
        buffer.append({"text": message_text})


# PROMPT-CACHING-010. `prompt_cache_key` is the task label, one per prefix, sent through
# `extra_body` so it works whatever the installed SDK version. On gpt-5.6 and later OpenAI keeps
# it for cache accounting only; it did not change any hit rate we measured. The misses of the
# 2026-09-27 Sol campaign were NOT routing: see _openai_explicit_breakpoint below.
# OPENAI_PROMPT_CACHE_KEY=0 turns it off.
OPENAI_PROMPT_CACHE_KEY = os.getenv("OPENAI_PROMPT_CACHE_KEY", "1").strip().lower() not in ("0", "false", "no", "off")


def _openai_cache_routing_kwargs(cache_label: str) -> dict:
    """Extra request arguments that steer OpenAI's prompt-cache routing; empty when disabled."""
    if not OPENAI_PROMPT_CACHE_KEY:
        return {}
    return {"extra_body": {"prompt_cache_key": f"t2s-{cache_label}"}}


# FASTAPI-TEXT2SQL-304 / PROMPT-CACHING-010. From gpt-5.6 on, OpenAI's default (implicit) cache
# writes its entry at the END of the latest message, which in our requests is the varying
# question: a later request can only reuse it if the WHOLE prompt is identical. So gpt-6-sol read
# nothing of the 25.7 K-token text2sql prefix on a new question and paid a full-prompt cache write
# at 1.25x instead; gpt-4o, on the older prefix-interval rule, reads 97-99 % of the same prefix.
# OpenAI's guide names the case ("a shared prefix is not always a cached prefix") and its remedy:
# an explicit `prompt_cache_breakpoint` after the static content, with `mode: "explicit"` so the
# varying tail is neither written nor billed as a write. Measured 2026-09-29 on Chat Completions:
# three new questions each read 25,729 tokens from cache with 0 written; without the breakpoint,
# two new questions wrote the full prompt twice and read nothing. The split point is the prompt's
# own <!--CACHE_BOUNDARY-->, the one the Anthropic path already uses. Older models keep the plain
# single-string message, byte for byte. OPENAI_EXPLICIT_CACHE_BREAKPOINT=0 turns it off.
OPENAI_EXPLICIT_CACHE_BREAKPOINT = os.getenv("OPENAI_EXPLICIT_CACHE_BREAKPOINT", "1").strip().lower() not in ("0", "false", "no", "off")


def _openai_breakpoint_generation(model_norm: str) -> bool:
    """True for gpt-5.6 and later (gpt-5.6-*, gpt-5.7-*, gpt-6-*, ...), the implicit-breakpoint regime."""
    m = re.match(r"^gpt-(\d+)(?:\.(\d+))?", str(model_norm).strip().lower())
    if not m:
        return False
    major, minor = int(m.group(1)), int(m.group(2) or 0)
    return (major, minor) >= (5, 6)


def _openai_user_content(user_prompt: str, model_norm: str):
    """User message content, plus the extra request options it needs.

    gpt-5.6+ with a CACHE_BOUNDARY: two text parts, the static one carrying an explicit cache
    breakpoint, and `prompt_cache_options.mode = "explicit"`. Anything else: the plain string
    with the marker stripped, exactly as before.
    """
    plain = user_prompt.replace(CACHE_BOUNDARY_MARKER, "")
    if (not OPENAI_EXPLICIT_CACHE_BREAKPOINT or CACHE_BOUNDARY_MARKER not in user_prompt
            or not _openai_breakpoint_generation(model_norm)):
        return plain, {}
    static, dynamic = user_prompt.split(CACHE_BOUNDARY_MARKER, 1)
    dynamic = dynamic.replace(CACHE_BOUNDARY_MARKER, "")
    if not static.strip() or not dynamic.strip():
        return plain, {}
    content = [
        {"type": "text", "text": static, "prompt_cache_breakpoint": {"mode": "explicit"}},
        {"type": "text", "text": dynamic},
    ]
    return content, {"prompt_cache_options": {"mode": "explicit", "ttl": "30m"}}


def _merge_extra_body(kwargs: dict, extra: dict) -> dict:
    """Add keys to kwargs['extra_body'] without dropping the ones already there."""
    if extra:
        body = dict(kwargs.get("extra_body") or {})
        body.update(extra)
        kwargs["extra_body"] = body
    return kwargs


def _log_openai_cache_usage(response, *, model_norm: str, label: str = "text2sql",
                            provider: str = "openai") -> None:
    """Log OpenAI automatic prompt-cache stats for a chat/responses call.

    OpenAI caches the longest common prompt prefix automatically (no flag) for
    prompts over ~1024 tokens, in 128-token blocks, billing cached input tokens
    at a reduced rate. The proof a hit occurred is
    ``usage.prompt_tokens_details.cached_tokens > 0`` on a request whose prefix
    matches an earlier one. This logs that field so prompt caching is observable.
    """
    try:
        usage = getattr(response, "usage", None)
        if usage is None:
            return
        prompt_tokens = getattr(usage, "prompt_tokens", None)
        if prompt_tokens is None:
            # Responses API names it differently.
            prompt_tokens = getattr(usage, "input_tokens", None)
        details = getattr(usage, "prompt_tokens_details", None)
        if details is None:
            details = getattr(usage, "input_tokens_details", None)
        cached_tokens = 0
        cache_write_tokens = 0
        if details is not None:
            cached_tokens = getattr(details, "cached_tokens", 0) or 0
            # PROMPT-CACHING-010. From gpt-5.6 on, a prefix written to cache bills at 1.25 times
            # the uncached input price: a cache miss costs more than an uncached token, and only
            # this field says how many tokens were billed that way. 0 on older models.
            cache_write_tokens = getattr(details, "cache_write_tokens", 0) or 0
        # FASTAPI-TEXT2SQL-296. Output and reasoning, under the same two naming schemes.
        completion_tokens = getattr(usage, "completion_tokens", None)
        if completion_tokens is None:
            completion_tokens = getattr(usage, "output_tokens", None)
        completion_tokens = completion_tokens or 0
        out_details = getattr(usage, "completion_tokens_details", None)
        if out_details is None:
            out_details = getattr(usage, "output_tokens_details", None)
        reasoning_tokens = 0
        if out_details is not None:
            reasoning_tokens = getattr(out_details, "reasoning_tokens", 0) or 0
        ratio = (cached_tokens / prompt_tokens) if prompt_tokens else 0.0
        _record_prompt_cache_event(
            f"Prompt cache ({label}): provider={provider}, model={model_norm}, "
            f"prompt_tokens={prompt_tokens}, cached_tokens={cached_tokens}, "
            f"hit_ratio={ratio:.1%}, cache_write_tokens={cache_write_tokens}, "
            f"completion_tokens={completion_tokens}, reasoning_tokens={reasoning_tokens}."
        )
        _record_llm_usage(label, model_norm, prompt_tokens=prompt_tokens or 0,
                          cached_tokens=cached_tokens, completion_tokens=completion_tokens,
                          reasoning_tokens=reasoning_tokens, cache_write_tokens=cache_write_tokens)
    except Exception as cache_log_error:
        # Never let cache observability break a request.
        print(f"[prompt-cache][openai][{label}] usage logging failed: {cache_log_error}")


def _log_anthropic_cache_usage(message, *, model_norm: str, label: str = "text2sql") -> None:
    """Log Anthropic explicit prompt-cache stats for a Messages API call.

    Anthropic caching is NOT automatic: it requires a ``cache_control`` breakpoint
    on the static block (placed by ``_build_anthropic_user_content``). On a write
    ``usage.cache_creation_input_tokens > 0``; on a read
    ``usage.cache_read_input_tokens > 0`` (billed ~0.1x). ``input_tokens`` is the
    uncached remainder, so total prompt = input + cache_write + cache_read.
    """
    try:
        usage = getattr(message, "usage", None)
        if usage is None:
            return
        input_tokens = getattr(usage, "input_tokens", 0) or 0
        cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
        cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
        output_tokens = getattr(usage, "output_tokens", 0) or 0
        # The part of the write that went to the 1-hour cache, billed 2x input instead of 1.25x.
        # The breakdown comes in usage.cache_creation; without it, the configured lifetime decides.
        breakdown = getattr(usage, "cache_creation", None)
        if breakdown is not None and getattr(breakdown, "ephemeral_1h_input_tokens", None) is not None:
            cache_write_1h = getattr(breakdown, "ephemeral_1h_input_tokens", 0) or 0
        else:
            cache_write_1h = cache_write if ANTHROPIC_CACHE_TTL == "1h" else 0
        total = input_tokens + cache_write + cache_read
        ratio = (cache_read / total) if total else 0.0
        _record_prompt_cache_event(
            f"Prompt cache ({label}): provider=anthropic, model={model_norm}, "
            f"input_tokens={input_tokens}, cache_write={cache_write}, "
            f"cache_write_1h={cache_write_1h}, "
            f"cache_read={cache_read}, hit_ratio={ratio:.1%}, output_tokens={output_tokens}."
        )
        # Anthropic counts thinking inside output_tokens with no separate figure, so reasoning
        # stays 0 here: unknown, not absent. The cost stays right (thinking bills at the output
        # rate), only the split is lost, and it is real spending on the models that always think
        # (see _CLAUDE_EFFORT_MODEL_PREFIXES).
        # FASTAPI-TEXT2SQL-337: the write is passed on. Before, it was folded into the uncached
        # input of `total` and priced at $4 instead of $5 per million on Opus 5.5.
        _record_llm_usage(label, model_norm, prompt_tokens=total, cached_tokens=cache_read,
                          completion_tokens=output_tokens, cache_write_tokens=cache_write,
                          cache_write_1h_tokens=cache_write_1h)
    except Exception as cache_log_error:
        print(f"[prompt-cache][anthropic][{label}] usage logging failed: {cache_log_error}")


def _log_gemini_cache_usage(response, *, model_norm: str, label: str = "text2sql") -> None:
    """Log Gemini prompt-cache stats for a generate_content call.

    A hit, implicit or from the explicit cache of gemini_cache.py, shows up as
    ``usage_metadata.cached_content_token_count > 0``. ``prompt_token_count`` is the full
    (effective) prompt size including any cached content.
    """
    try:
        usage = getattr(response, "usage_metadata", None)
        if usage is None:
            return
        prompt_tokens = getattr(usage, "prompt_token_count", 0) or 0
        cached_tokens = getattr(usage, "cached_content_token_count", 0) or 0
        # Gemini reports thoughts apart from the candidates; completion is their sum, to keep
        # OpenAI's convention (completion includes reasoning).
        thoughts_tokens = getattr(usage, "thoughts_token_count", 0) or 0
        completion_tokens = (getattr(usage, "candidates_token_count", 0) or 0) + thoughts_tokens
        ratio = (cached_tokens / prompt_tokens) if prompt_tokens else 0.0
        _record_prompt_cache_event(
            f"Prompt cache ({label}): provider=google, model={model_norm}, "
            f"prompt_tokens={prompt_tokens}, cached_tokens={cached_tokens}, "
            f"hit_ratio={ratio:.1%}, completion_tokens={completion_tokens}, "
            f"reasoning_tokens={thoughts_tokens}."
        )
        _record_llm_usage(label, model_norm, prompt_tokens=prompt_tokens,
                          cached_tokens=cached_tokens, completion_tokens=completion_tokens,
                          reasoning_tokens=thoughts_tokens)
    except Exception as cache_log_error:
        print(f"[prompt-cache][google][{label}] usage logging failed: {cache_log_error}")


# PROMPT-CACHING-011. Lifetime of the Anthropic cache on the static prefix: "1h" (default) or
# "5m". Measured 2026-12-11 on Opus 5.5 with the 89K-token text2sql prefix, one call every
# 7 minutes: the 5-minute cache expired between calls and 2 of 3 calls rewrote the whole prefix
# ($0.94), the 1-hour cache wrote once then read twice ($0.78). A 1-hour write costs 2x input
# (5-minute: 1.25x), a read 0.05x, so 1h pays from two Claude calls an hour; under steady load
# (an evaluation campaign) both behave the same. ANTHROPIC_CACHE_TTL=5m restores the old setting.
ANTHROPIC_CACHE_TTL = "5m" if os.getenv("ANTHROPIC_CACHE_TTL", "1h").strip().lower() == "5m" else "1h"


def _anthropic_cache_control() -> dict:
    if ANTHROPIC_CACHE_TTL == "1h":
        return {"type": "ephemeral", "ttl": "1h"}
    return {"type": "ephemeral"}


def _build_anthropic_user_content(user_prompt: str):
    """Split the user prompt at the cache boundary into Anthropic content blocks.

    When the ``CACHE_BOUNDARY_MARKER`` is present, return a two-block list: the
    static prefix carrying a ``cache_control`` breakpoint (``ttl: 1h`` unless
    ANTHROPIC_CACHE_TTL=5m),
    followed by the dynamic suffix (no breakpoint). The schema/rules stay in the
    user message (no role change vs. the plain-string path), so SQL behaviour is
    unchanged — only a cache boundary is added. Falls back to the plain string
    when the marker is absent (short prompts that aren't worth caching).
    """
    if CACHE_BOUNDARY_MARKER in user_prompt:
        static_prefix, dynamic_suffix = user_prompt.split(CACHE_BOUNDARY_MARKER, 1)
        return [
            {"type": "text", "text": static_prefix, "cache_control": _anthropic_cache_control()},
            {"type": "text", "text": dynamic_suffix},
        ]
    return user_prompt


# --- OpenAI reasoning-model sampling rules (FASTAPI-TEXT2SQL-231) -------------------
# Reasoning models (o-series, GPT-5.x including the 5.6 Sol / Terra / Luna tiers, and the
# GPT-6 line since FASTAPI-TEXT2SQL-274) reject any `temperature` other than the default and
# answer 400 "Unsupported value: 'temperature' does not support 0 with this model". Every
# task in this pipeline passes temperature=0 on purpose, so before this guard a model swap as
# simple as gpt-4o -> gpt-5.6-terra failed on the first request of all five tasks.
# They take `reasoning_effort` instead, and that parameter is the real cost and latency
# knob: the same model spans ~1.8 s to first token at "low" and ~115 s at "max", and
# reasoning tokens are billed at the output rate.
#
# Adding a family here is NOT cosmetic and NOT optional (FASTAPI-TEXT2SQL-274). The dispatcher
# in _call_chat_llm is permissive: anything starting with "gpt-" already routes to OpenAI, and
# the five `llm_model_*` request fields are unvalidated `Optional[str]`. So an unknown
# reasoning family does not bounce, it leaves, with `temperature` attached and no effort at
# all, which is the worst of both: a 400 on every call, or silent default-tier spending.
_REASONING_MODEL_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")

# Per-task effort TIER, resolved to a provider value by _resolve_reasoning_effort below.
# Deliberately conservative: the tasks on the 100 % path get the cheapest setting, because
# the API's p50 is 5.45 s end to end and there is no room for a thinking budget there. Only
# the entity identification pair, which fires on ~1 % of requests, is allowed to spend.
#
# `vision_identification` (FASTAPI-TEXT2SQL-114) starts at the cheapest setting on purpose:
# raise it only if recognition weakens on the twenty-image bench. Its row costing ~4 cents a
# photo is a reason to measure before spending, not a reason to pre-spend.
_DEFAULT_EFFORT_TIER = {
    "entity_extraction": "cheapest",
    "text2sql": "cheapest",
    "result_entity": "cheapest",
    "complex_question": "medium",
    "vision_identification": "cheapest",
}

# The families do not share a vocabulary, and getting this wrong is a 400 on every call,
# not a degradation. Measured against the live API on 2026-08-30: GPT-5.6 answers
# "Unsupported value: 'reasoning_effort' does not support 'minimal' with this model.
# Supported values are: 'none', 'low', 'medium', 'high', and 'xhigh'." `minimal` was a
# GPT-5.0-era value and it is gone; the cheapest 5.6 setting is `none`, which spends no
# reasoning tokens at all. The o-series has no `none`, so its floor is `low`.
#
# GPT-6 (FASTAPI-TEXT2SQL-274) declares five rungs, `low`, `medium`, `high`, `xhigh`, `max`,
# and, the difference that matters for the bill, it has NO `none`: its floor is `low`, like
# the o-series and unlike GPT-5.6. Mapping "cheapest" to `none` here would be a 400, and
# mapping it to `medium` would quietly buy a thinking budget on the three tasks that fire on
# 100 % of requests. Only the two rungs this pipeline actually asks for are listed; the three
# upper ones are documented rather than declared, because a rung nobody selects is a rung
# nobody has measured.
_EFFORT_BY_FAMILY = {
    "gpt-5": {"cheapest": "none", "medium": "medium"},
    "gpt-6": {"cheapest": "low", "medium": "medium"},
    "o":     {"cheapest": "low", "medium": "medium"},
}

# Longest prefix wins, so a future "gpt-6x" line gets its own row without disturbing this one.
# Anything not listed falls back to the o-series vocabulary, which is the conservative guess:
# its floor is `low`, a value every reasoning family here accepts.
_REASONING_FAMILY_BY_PREFIX = (
    ("gpt-5", "gpt-5"),
    ("gpt-6", "gpt-6"),
)

# Which OpenAI endpoint serves a reasoning model, decided rather than inherited
# (FASTAPI-TEXT2SQL-274). `gpt-6-astra` accepts both `responses.create` and
# `chat.completions`, so the choice was free and is made here: chat.completions, the same
# route as GPT-5.x. Two reasons, and neither is taste. The prompt-cache accounting this
# pipeline reports is the one measured on chat.completions (the two routes name their usage
# fields differently, see _log_openai_cache_usage), and the static prefix of
# data/text_to_sql.md makes that measurement the single most expensive thing to get wrong:
# 24.2 K tokens measured 2026-09-19, so caching turns $0.242 a call into $0.0242. Comparing a
# gpt-6 campaign against the gpt-4o baseline also requires that both travel the same route.
# The o-series keeps the Responses API, which is the only place it was ever exercised.
_CHAT_COMPLETIONS_REASONING_PREFIXES = ("gpt-5", "gpt-6")


def _reasoning_family(model_norm: str) -> str:
    """Return the effort-vocabulary family of an OpenAI reasoning model."""
    m = str(model_norm).strip().lower()
    for prefix, family in _REASONING_FAMILY_BY_PREFIX:
        if m.startswith(prefix):
            return family
    return "o"


def _resolve_reasoning_effort(model_norm: str, cache_label: str) -> str:
    """Return the provider-accepted effort value for this model family and task."""
    family = _reasoning_family(model_norm)
    tier = _DEFAULT_EFFORT_TIER.get(cache_label, "cheapest")
    efforts = _EFFORT_BY_FAMILY[family]
    # A tier a family does not declare degrades to its cheapest rung rather than raising:
    # this function runs inside a live request, and a KeyError here would turn a missing
    # table entry into a 500 on a task that would otherwise have answered.
    return efforts.get(tier) or efforts["cheapest"]


def _is_openai_reasoning_model(model_norm: str) -> bool:
    """True when the model rejects `temperature` and expects `reasoning_effort` instead."""
    return str(model_norm).strip().lower().startswith(_REASONING_MODEL_PREFIXES)


# --- Gemini thinking levels (2026-12-22, PROVIDER-INDEP-004) ----------------------------
# Gemini 3.x and 4 think by default, at `medium` on gemini-3.8-flash and Gemini 4, and until
# this table the API sent no level at all. The first all-Gemini campaign on 1.1.21 (2026-12-21,
# EN and FR) therefore ran extraction and text-to-SQL at `medium` while OpenAI ran them at
# `low`: 2.76 M reasoning tokens against 79 K in English, 2.5 times the cost, a median of 9.3 s
# against 3.1 s, for the same accuracy. The same per-task tiers as OpenAI now apply.
#
# The vocabularies differ per model, and a refused level is a 400 on every call. Read on
# ai.google.dev (thinking guide) on 2026-12-22: `minimal` ("matches no thinking for most
# queries", not a guarantee) exists on gemini-3.6-flash and the 3.5 and 3.1 Flash-Lite, and is
# an ERROR on gemini-3.8-flash and Gemini 4, whose floor is `low`. Thinking cannot be turned
# off on any of them. So "cheapest" is `minimal` only on the models listed below and `low`
# everywhere else, a value every Gemini text model of model_catalogue.py accepts. Gemma models
# get no thinking_config.
_GEMINI_EFFORT_BY_TIER = {"cheapest": "low", "medium": "medium"}
_GEMINI_MINIMAL_PREFIXES = ("gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite")
_GEMINI_THINKING_LEVELS = ("minimal", "low", "medium", "high")


def _gemini_thinking_level(model_norm: str, cache_label: str,
                           reasoning_effort: Optional[str] = None) -> Optional[str]:
    """Return the thinking_level to send to a Gemini model for this task, or None to send none.

    An explicit `reasoning_effort` is honoured when it is a Gemini level (`minimal` falls back to
    `low` on a model that refuses it), "default" sends nothing (the model's own default), and
    anything else, such as OpenAI's "none", falls back to the per-task tier.
    """
    m = str(model_norm).strip().lower()
    if not m.startswith("gemini-"):
        return None
    supports_minimal = m.startswith(_GEMINI_MINIMAL_PREFIXES)
    effort = str(reasoning_effort or "").strip().lower()
    if effort == "default":
        return None
    if effort in _GEMINI_THINKING_LEVELS:
        return "low" if effort == "minimal" and not supports_minimal else effort
    tier = _DEFAULT_EFFORT_TIER.get(cache_label, "cheapest")
    if tier == "cheapest" and supports_minimal:
        return "minimal"
    return _GEMINI_EFFORT_BY_TIER.get(tier) or _GEMINI_EFFORT_BY_TIER["cheapest"]


# --- Anthropic adaptive-thinking models -----------------------------------------------
# The Claude branch of _call_chat_llm was written for the 4.x line, which took temperature=0
# and answered with a single text block. The current models break both assumptions:
# Opus 4.7 and later, Sonnet 5.x, Haiku 5.5 and Fable answer 400 to any non-default
# `temperature`, and from Opus 5 on thinking is always on, so the FIRST content block is a
# `thinking` block with no `.text`. Reading `message.content[0].text` was a crash on every call.
# They take `output_config.effort` instead (low / medium / high / xhigh / max, no `none`),
# and their defaults are not cheap: `high` on Sonnet 5.5, `medium` on Opus 5.5. Unsent, the
# effort would quietly buy a thinking budget on the two tasks that fire on 100 % of requests.
# The 4.x models below this list (Sonnet 4.6, Opus 4.6, Haiku 4.5) keep `temperature`, byte
# for byte; Haiku 4.5 would even reject `effort`.
_CLAUDE_EFFORT_MODEL_PREFIXES = (
    "claude-opus-5", "claude-sonnet-5", "claude-haiku-5",
    "claude-fable-", "claude-mythos-",
    "claude-opus-4-7", "claude-opus-4-8",
)

# Same tiers as _DEFAULT_EFFORT_TIER, in Anthropic's vocabulary. Its floor is `low`.
_CLAUDE_EFFORT_BY_TIER = {"cheapest": "low", "medium": "medium"}
_CLAUDE_EFFORT_VALUES = ("low", "medium", "high", "xhigh", "max")

# Thinking is billed inside `max_tokens`, so the 4,096 that fitted a bare SQL answer could cut
# an answer short once the model thinks first. 16,000 is the ceiling a non-streaming call can
# take without running into the SDK's HTTP timeout.
_CLAUDE_MAX_TOKENS = 16000


def _is_claude_effort_model(model_norm: str) -> bool:
    """True when the Claude model rejects `temperature` and takes `output_config.effort`."""
    return str(model_norm).strip().lower().startswith(_CLAUDE_EFFORT_MODEL_PREFIXES)


def _anthropic_sampling_kwargs(model_norm: str, temperature: float, cache_label: str,
                               reasoning_effort: Optional[str] = None) -> dict:
    """Build the sampling half of an Anthropic call, per model generation.

    An explicit `reasoning_effort` is honoured only when it is an Anthropic value: callers
    speak OpenAI's vocabulary, and "none" or "minimal" would be a 400 here, so anything
    else falls back to the per-task tier.
    """
    if not _is_claude_effort_model(model_norm):
        return {"temperature": temperature}
    effort = str(reasoning_effort or "").strip().lower()
    if effort == "default":
        return {}
    if effort not in _CLAUDE_EFFORT_VALUES:
        tier = _DEFAULT_EFFORT_TIER.get(cache_label, "cheapest")
        effort = _CLAUDE_EFFORT_BY_TIER.get(tier) or _CLAUDE_EFFORT_BY_TIER["cheapest"]
    return {"output_config": {"effort": effort}}


def _anthropic_text(message, *, model_norm: str, label: str) -> str:
    """Return the answer text of a Messages API response, or raise on a non-answer.

    Joins every `text` block and skips the `thinking` ones. A refusal comes back as HTTP 200
    with `stop_reason == "refusal"`, a cut-off answer with `stop_reason == "max_tokens"`, and
    an answer that breaks the forced schema with `stop_reason == "schema_enforcement_failed"`;
    all three raise, so the evaluator records a failure with its cause instead of parsing a
    fragment. No server-side fallback to another model on purpose: in an evaluation campaign
    the row would be scored under a model that did not answer it.
    """
    stop_reason = getattr(message, "stop_reason", None)
    if stop_reason == "refusal":
        details = getattr(message, "stop_details", None)
        category = getattr(details, "category", None) if details is not None else None
        raise RuntimeError(f"Anthropic refusal ({label}, {model_norm}): category={category}")
    text = "".join(
        getattr(block, "text", "") or ""
        for block in (getattr(message, "content", None) or [])
        if getattr(block, "type", None) == "text"
    )
    if stop_reason == "max_tokens":
        raise RuntimeError(f"Anthropic response truncated at max_tokens ({label}, {model_norm})")
    # From the 5.6 models on (Sonnet 5.6 documents it, 2026-12-21), a call with a forced format
    # (`output_config.format`, the vision task) can end with this stop reason and a text that does
    # not match the schema. Parsed as an answer, it would surface as a vague JSON error, or worse
    # as a partial object that passes; raising names the cause in the evaluator's export.
    if stop_reason == "schema_enforcement_failed":
        raise RuntimeError(f"Anthropic response does not match the output schema "
                           f"(schema_enforcement_failed, {label}, {model_norm})")
    if not text:
        raise RuntimeError(f"No text in Anthropic API response ({label}, {model_norm})")
    return text


def _uses_openai_responses_api(model_norm: str) -> bool:
    """True when this reasoning model is served through `responses.create`.

    Case-folded on purpose: `_is_openai_reasoning_model` lowercases, and before -274 the
    family test that followed it did not, so an oddly-cased `GPT-5.6-terra` took the
    Responses branch while its lowercase twin took chat.completions.
    """
    m = str(model_norm).strip().lower()
    return _is_openai_reasoning_model(m) and not m.startswith(_CHAT_COMPLETIONS_REASONING_PREFIXES)


def _openai_sampling_kwargs(model_norm: str, temperature: float, cache_label: str,
                            reasoning_effort: Optional[str] = None) -> dict:
    """Build the sampling half of an OpenAI call, per model family.

    Non-reasoning models (gpt-4o and the rest of the 4.x line) keep `temperature`, so
    nothing about existing behaviour moves. Reasoning models get `reasoning_effort` and
    no `temperature` at all: passing the default value explicitly is still a 400 on some
    routes, so the parameter is omitted rather than pinned to 1.

    Args:
        reasoning_effort: Explicit override; when None the per-task default above applies.
            Pass "none" to disable reasoning where the model allows it.
    """
    if not _is_openai_reasoning_model(model_norm):
        return {"temperature": temperature}
    effort = reasoning_effort or _resolve_reasoning_effort(model_norm, cache_label)
    if not effort or str(effort).strip().lower() == "default":
        return {}
    return {"reasoning_effort": str(effort).strip().lower()}


def _as_responses_api_kwargs(sampling_kwargs: dict) -> dict:
    """Translate chat.completions sampling kwargs into their Responses API spelling.

    The two routes name the effort knob differently: `reasoning_effort="low"` on
    `chat.completions.create`, `reasoning={"effort": "low"}` on `responses.create`. Passing
    the flat form to the Responses API is rejected, and since that call sits inside a
    `try/except` that falls back to chat.completions, the failure was invisible: the o-series
    reached the fallback on every call and ran at its default effort. Found while deciding the
    GPT-6 branch in FASTAPI-TEXT2SQL-274; the GPT-6 and GPT-5.x families do not use this path.
    """
    out = dict(sampling_kwargs)
    effort = out.pop("reasoning_effort", None)
    if effort:
        out["reasoning"] = {"effort": effort}
    return out


def _gemini_generate(client, *, model_norm: str, api_key: str, system_prompt: str,
                     user_prompt: str, cache_label: str, temperature: float,
                     image_part=None, response_mime_type: Optional[str] = None,
                     reasoning_effort: Optional[str] = None):
    """One generate_content call, through the explicit cache when it can serve (gemini_cache.py).

    With a cache, the system prompt and the text before <!--CACHE_BOUNDARY--> live in the cache
    and the call sends only what follows (and the image, for vision); Google refuses a
    system_instruction next to cached_content, so it is left out of the config. Without one
    (Gemini 4, prefix under Google's 4,096-token floor, no boundary, creation refused), the call
    is the plain one, prefix first so implicit caching can still match. A call refused on its
    cache (expired or deleted on Google's side) forgets it and is sent once more without it.
    Both calls carry the task's thinking level (_gemini_thinking_level).
    """
    strthinkinglevel = _gemini_thinking_level(model_norm, cache_label, reasoning_effort)
    thinking_config = (genai_types.ThinkingConfig(thinking_level=strthinkinglevel)
                       if strthinkinglevel else None)
    strcachename = None
    if CACHE_BOUNDARY_MARKER in user_prompt and gemini_cache.supports(model_norm):
        static_prefix, dynamic_suffix = user_prompt.split(CACHE_BOUNDARY_MARKER, 1)
        dynamic_suffix = dynamic_suffix.replace(CACHE_BOUNDARY_MARKER, "")
        # Cache path on v1beta: the SDK's default v1 has no cachedContents (gemini_cache.API_VERSION).
        cache_client = genai.Client(api_key=api_key,
                                    http_options=genai_types.HttpOptions(api_version=gemini_cache.API_VERSION))
        strcachename, acct = gemini_cache.get(cache_client, genai_types, model=model_norm, api_key=api_key,
                                              system_prompt=system_prompt, static_prefix=static_prefix,
                                              label=cache_label)
        if acct["write_tokens"] or acct["storage_token_hours"]:
            _record_llm_usage(cache_label, model_norm, prompt_tokens=acct["write_tokens"],
                              cache_write_tokens=acct["write_tokens"],
                              cache_storage_token_hours=acct["storage_token_hours"], count_call=False)
        if acct["event"]:
            _record_prompt_cache_event(f"Gemini explicit cache ({cache_label}): {acct['event']}, "
                                       f"model={model_norm}, TTL {gemini_cache.TTL_SECONDS} s.")
    if strcachename:
        contents = ([image_part] if image_part is not None else []) + [dynamic_suffix]
        try:
            res = cache_client.models.generate_content(
                model=model_norm, contents=contents,
                config=genai_types.GenerateContentConfig(
                    temperature=temperature, cached_content=strcachename,
                    response_mime_type=response_mime_type, thinking_config=thinking_config))
            _log_gemini_cache_usage(res, model_norm=model_norm, label=cache_label)
            return res
        except Exception as cache_err:
            strerr = f"{type(cache_err).__name__}: {cache_err}"
            if not any(s in strerr.lower() for s in ("cachedcontent", "cached_content", "cached content", "not_found", "404", "permission")):
                raise
            print(f"[gemini-cache][{cache_label}] call refused on {strcachename} ({strerr}); "
                  "forgotten, sent without the cache.")
            gemini_cache.forget(strcachename)
    user_prompt_plain = user_prompt.replace(CACHE_BOUNDARY_MARKER, "")
    contents = ([image_part] if image_part is not None else []) + [user_prompt_plain]
    res = client.models.generate_content(
        model=model_norm, contents=contents,
        config=genai_types.GenerateContentConfig(
            temperature=temperature, system_instruction=system_prompt,
            response_mime_type=response_mime_type, thinking_config=thinking_config))
    _log_gemini_cache_usage(res, model_norm=model_norm, label=cache_label)
    return res


# --- OpenRouter: open-weight models (2026-12-22) ------------------------------------------
# OpenRouter serves Qwen, DeepSeek, Kimi, GLM, Hy, Mistral and others behind one OpenAI-style
# Chat Completions endpoint, the model named "<vendor>/<model>". Any name with a slash comes here
# (model_catalogue.provider_of says the same). Paid with the request's X-OpenRouter-Key only.
#
# Effort: OpenRouter takes one `reasoning.effort` vocabulary for every model (openrouter.ai docs,
# reasoning tokens, read 2026-12-22: max, xhigh, high, medium, low, minimal, none) and translates
# it per model; a model that does not reason ignores it. The tiers are those of the OpenAI and
# Gemini routes, `low` on the three tasks that fire on every request and `medium` on entity
# identification, so a campaign compares models at the same setting. `exclude` keeps the
# reasoning text out of the response: only `content` is read.
_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
_OPENROUTER_EFFORT_BY_TIER = {"cheapest": "low", "medium": "medium"}
_OPENROUTER_EFFORT_VALUES = ("max", "xhigh", "high", "medium", "low", "minimal", "none")


def _is_openrouter_model(model_norm: str) -> bool:
    return "/" in str(model_norm or "")


def _openrouter_client():
    strrouterkey = openai_key.provider_key("openrouter", openrouter_api_key)
    if not strrouterkey:
        # Request only since 2026-12-15 (openai_key.REQUEST_ONLY_PROVIDERS): the caller pays.
        raise RuntimeError(f"No OpenRouter key on this request (header {openai_key.PROVIDER_HEADERS['openrouter']}).")
    return openai.OpenAI(api_key=strrouterkey, base_url=_OPENROUTER_BASE_URL)


def _openrouter_reasoning(cache_label: str, reasoning_effort: Optional[str] = None) -> dict:
    """The `reasoning` object of an OpenRouter call; empty when the caller asks for "default".

    An explicit effort is honoured when OpenRouter knows the value, else the task tier applies.
    """
    effort = str(reasoning_effort or "").strip().lower()
    if effort == "default":
        return {}
    if effort not in _OPENROUTER_EFFORT_VALUES:
        tier = _DEFAULT_EFFORT_TIER.get(cache_label, "cheapest")
        effort = _OPENROUTER_EFFORT_BY_TIER.get(tier) or _OPENROUTER_EFFORT_BY_TIER["cheapest"]
    return {"reasoning": {"effort": effort, "exclude": True}}


def _call_chat_llm(*, model: str, system_prompt: str, user_prompt: str, temperature: float,
                   cache_label: str = "text2sql", reasoning_effort: Optional[str] = None) -> str:
    """Call the selected LLM and return raw text content.

    Args:
        cache_label: Pipeline step name used to tag prompt-cache observations
            (e.g. "entity_extraction", "text2sql", "complex_question"). Also selects the
            default reasoning effort when the model is an OpenAI reasoning model.
        reasoning_effort: Optional per-call override of that default. Ignored by models
            that do not take the parameter.
    """
    model_norm = str(model).strip()
    if model_norm == "gemma-4":
        model_norm = "google/gemma-4-26b-a4b-it:free"
    if model_norm == "gemma-4-google":
        model_norm = "gemma-4-26b-a4b-it"

    # Anthropic splits the user prompt on CACHE_BOUNDARY_MARKER to place an explicit
    # cache breakpoint; every other provider gets the marker stripped (their caching
    # is automatic/prefix-based, so the sentinel would only pollute the prompt text).
    user_prompt_plain = user_prompt.replace(CACHE_BOUNDARY_MARKER, "")

    if model_norm in {"gpt-4o"} or model_norm.startswith("gpt-") or model_norm.startswith("o1") or model_norm.startswith("o3") or model_norm.startswith("o4"):
        client = openai.OpenAI(api_key=openai_key.require())  # FASTAPI-TEXT2SQL-409
        sampling_kwargs = _openai_sampling_kwargs(model_norm, temperature, cache_label, reasoning_effort)
        sampling_kwargs.update(_openai_cache_routing_kwargs(cache_label))

        if _uses_openai_responses_api(model_norm):
            # o-series only. GPT-5.x and GPT-6 are served through chat.completions below, where
            # the prompt-cache accounting this pipeline depends on is the one already measured
            # (FASTAPI-TEXT2SQL-274 made that an explicit decision rather than a leftover).
            try:
                response = client.responses.create(
                    model=model_norm,
                    input=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt_plain},
                    ],
                    **_as_responses_api_kwargs(sampling_kwargs),
                )
                _log_openai_cache_usage(response, model_norm=model_norm, label=cache_label)
                out_text = getattr(response, "output_text", None)
                if out_text:
                    return out_text
                raise RuntimeError("No output_text in OpenAI Responses API response")
            except Exception:
                # Fallback to chat.completions for environments where Responses API isn't available
                pass

        if _uses_openai_ultrafast(model_norm, cache_label):
            # FASTAPI-TEXT2SQL-410: Ultrafast lives on the Responses API only.
            try:
                response = client.responses.create(
                    model=model_norm,
                    input=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt_plain},
                    ],
                    service_tier="ultrafast",
                    **_as_responses_api_kwargs(sampling_kwargs),
                )
                _record_service_tier(cache_label, model_norm, response)
                _log_openai_cache_usage(response, model_norm=model_norm, label=cache_label)
                out_text = getattr(response, "output_text", None)
                if out_text:
                    return out_text
                raise RuntimeError("No output_text in OpenAI Ultrafast response")
            except openai.BadRequestError as ultrafast_error:
                # Refused (model, account or parameter): Fast below, since the task asked for speed.
                print(f"[ultrafast] {cache_label} {model_norm}: refused ({ultrafast_error}); "
                      "falling back to Fast.")

        # FASTAPI-TEXT2SQL-304: explicit cache breakpoint after the static block on gpt-5.6+.
        user_content, cache_extra = _openai_user_content(user_prompt, model_norm)
        call_kwargs = _merge_extra_body(dict(sampling_kwargs), cache_extra)

        def _send(extra: dict):
            # TEXT2SQL-EVAL-002. A Flex attempt gets the longer timeout and no SDK retries,
            # since _openai_flex_call owns them; the standard-tier fallback keeps the defaults.
            target = client
            if extra.get("service_tier") == "flex":
                target = client.with_options(timeout=OPENAI_FLEX_TIMEOUT_SECONDS, max_retries=0)
            return target.chat.completions.create(
                model=model_norm,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ],
                **call_kwargs,
                **extra,
            )

        if _uses_openai_fast(model_norm, cache_label):
            response = _send({"service_tier": "fast"})
            _record_service_tier(cache_label, model_norm, response)
        elif _uses_openai_flex(model_norm, cache_label):
            response = _openai_flex_call(_send, label=cache_label, model_norm=model_norm)
        else:
            response = _send({})
        _log_openai_cache_usage(response, model_norm=model_norm, label=cache_label)
        if not response.choices or not response.choices[0].message or not response.choices[0].message.content:
            raise RuntimeError("No content in OpenAI API response")
        return response.choices[0].message.content

    if _is_openrouter_model(model_norm):
        client = _openrouter_client()
        response = client.chat.completions.create(
            model=model_norm,
            temperature=temperature,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt_plain},
            ],
            extra_body=_openrouter_reasoning(cache_label, reasoning_effort),
        )
        _log_openai_cache_usage(response, model_norm=model_norm, label=cache_label, provider="openrouter")
        if not response.choices or not response.choices[0].message or not response.choices[0].message.content:
            raise RuntimeError("No content in OpenRouter API response")
        return response.choices[0].message.content

    if model_norm.startswith("claude-"):
        if anthropic_sdk is None:
            raise RuntimeError("anthropic package is not installed")
        stranthropickey = openai_key.provider_key("anthropic", anthropic_api_key)
        if not stranthropickey:
            raise RuntimeError("No Anthropic key on this request (header X-Anthropic-Key); the server key is not used since 2026-12-15")
        client = anthropic_sdk.Anthropic(api_key=stranthropickey)
        message = client.messages.create(
            model=model_norm,
            max_tokens=_CLAUDE_MAX_TOKENS,
            system=system_prompt,
            messages=[{"role": "user", "content": _build_anthropic_user_content(user_prompt)}],
            **_anthropic_sampling_kwargs(model_norm, temperature, cache_label, reasoning_effort),
        )
        _log_anthropic_cache_usage(message, model_norm=model_norm, label=cache_label)
        return _anthropic_text(message, model_norm=model_norm, label=cache_label)

    if model_norm.startswith("gemini-") or model_norm.startswith("gemma-4-"):
        if genai is None:
            raise RuntimeError("google-genai is not installed")
        if genai_types is None:
            raise RuntimeError("google-genai is not installed")
        strgooglekey = openai_key.provider_key("google", google_api_key)
        if not strgooglekey:
            # Request only since 2026-12-14 (openai_key.REQUEST_ONLY_PROVIDERS): the visitor pays.
            raise RuntimeError(f"No Google key on this request (header {openai_key.PROVIDER_HEADERS['google']}).")

        client = genai.Client(api_key=strgooglekey)
        # 2026-12-14: no more silent chain of substitute models on NOT_FOUND. It used to try
        # "<model>-latest", then gemini-2.5-flash and the 1.5 / 1.0 line, all retired or rerouted
        # by Google; a campaign on one Gemini model could be answered by another without anyone
        # seeing it. A model name that does not exist now fails like it does at OpenAI.
        res = _gemini_generate(client, model_norm=model_norm, api_key=strgooglekey,
                               system_prompt=system_prompt, user_prompt=user_prompt,
                               cache_label=cache_label, temperature=temperature,
                               reasoning_effort=reasoning_effort)
        if getattr(res, "text", None):
            return res.text
        raise RuntimeError("No text in Google GenAI API response")

    raise RuntimeError(f"Unsupported LLM model: {model_norm}")


def _complex_question_temperature(model: str) -> float:
    """Return a model-compatible temperature for entity identification.

    Since FASTAPI-TEXT2SQL-231 the value returned here is simply ignored for reasoning
    models: `_openai_sampling_kwargs` omits `temperature` for the whole o-series and
    GPT-5.x family rather than pinning it to the default, because passing it explicitly
    is still rejected on some routes. The function is kept because it is the single
    place that answers "what temperature does this task want", which stays a real
    question for gpt-4o and for the Anthropic/Gemini/OpenRouter branches.
    """
    model_norm = str(model).strip()
    if _is_openai_reasoning_model(model_norm):
        return 1
    return 0

def f_text2sql(user_question: str, strtext2sqlmodel: str, ui_language: str = "en", correction_hint: str = "", placeholder_notes: str = ""):
    """Convert natural language question to JSON using the LLM provider SDK.

    Args:
        user_question (str): The user's natural language question
        strtext2sqlmodel (str): The model to use for SQL generation
        ui_language (str): Language code for the user-oriented answer (default: "en")
        correction_hint (str): Optional corrective instruction appended to the prompt,
            used by the answer-entity guard to request a single targeted regeneration
            when the first query returned the wrong result entity.
        placeholder_notes (str): Optional block naming the value of each closed-vocabulary
            placeholder (closed_vocab.format_notes_for_prompt, FASTAPI-TEXT2SQL-450). It goes
            right after the question, past the cache boundary of the prompt, so the cached
            prefix is unchanged.

    Returns:
        str: The generated JSON
    """
    print("Text to SQL")
    print("User question:", user_question)
    model_to_use = _normalize_llm_model(strtext2sqlmodel, strtext2sqlmodeldefault)
    print("Text2SQL LLM model:", model_to_use)

    try:
        # text2sql_prompt_template holds data/text_to_sql.md, hot-reloaded by data_watcher
        question_block = user_question + ("\n\n" + placeholder_notes if placeholder_notes else "")
        formatted_prompt = text2sql_prompt_template.replace("{user_question}", question_block)
        formatted_prompt = formatted_prompt.replace("{ui_language}", ui_language)
        if correction_hint:
            formatted_prompt = formatted_prompt + "\n\n" + correction_hint

        json_content = _call_chat_llm(
            model=model_to_use,
            system_prompt="You are a MariaDB SQL query generator. Respond only with the JSON content, no explanations.",
            user_prompt=formatted_prompt,
            temperature=0,
            cache_label="text2sql",
        ).strip()
        
        # Check if json_content starts with ```json and remove it
        if json_content.startswith("```json"):
            json_content = json_content[7:].strip()
        
        # Check if json_content ends with ``` and remove it
        if json_content.endswith("```"):
            json_content = json_content[:-3].strip()

        if json_content.endswith(";"):
            json_content = json_content[:-1].strip()
            
        json_content = json_content.replace("\\n", " ")
            
        json_content = json_content.strip()
        
        print(f"Generated JSON: {json_content}")

        cleaned_content = json_content.strip().strip('\n').strip('\r').strip('\n')
        if not cleaned_content.startswith('{') or not cleaned_content.endswith('}'):
            return {"error": "Incomplete JSON response from API", "raw_content": json_content}

        try:
            parsed = json.loads(cleaned_content)
        except json.JSONDecodeError as json_error:
            print(f"JSON parsing error in text2sql conversion: {str(json_error)}")
            return {"error": f"JSON parsing failed: {str(json_error)}", "raw_content": json_content}
        # JSON guardrail (FASTAPI-TEXT2SQL-038): validate the output shape.
        ok, guard_error = json_guardrails.validate_llm_json(parsed, "text2sql")
        if not ok:
            print(f"JSON guardrail failed in text2sql conversion: {guard_error}")
            return {"error": f"JSON guardrail: {guard_error}", "raw_content": json_content}
        return parsed
    except Exception as e:
        print(f"Error in text2sql conversion: {str(e)}")
        return {"error": f"Error: {str(e)}"}


# FASTAPI-TEXT2SQL-310 (2026-10-28). OpenAI's Decisions API: gpt-6-luna in closed-choice mode,
# `POST /v1/decisions`. Selected by this pseudo model name, from tmdb-front or the evaluator.
# The request format is not published where we could read it; it was rebuilt field by field from
# the API's own error messages on 2026-10-28: {"model", "input", "questions": [{"type": "choice",
# "instructions", "choices": [{"value": ...}, ...]}]}. The answer carries one probability per choice
# and a `confidence`, and counts input tokens only. Its price per decision is unknown, so
# llm_costs leaves it unpriced rather than charge it as a Luna chat call.
DECISIONS_RESULT_ENTITY_MODEL = "gpt-6-luna-decisions"
_DECISIONS_BACKEND_MODEL = "gpt-6-luna"
# Below this confidence the classifier abstains ("") and the caller keeps the text-to-SQL step's
# own result_entity. 0 by default, so the Decisions arm behaves like the Luna one until the bench
# says where the confidence is calibrated enough to abstain on.
DECISIONS_MIN_CONFIDENCE = float(os.getenv("DECISIONS_MIN_CONFIDENCE", "0"))
DECISIONS_TIMEOUT_SECONDS = float(os.getenv("DECISIONS_TIMEOUT_SECONDS", "30"))


def _classify_result_entity_by_decisions(user_question: str, allowed, instructions: str) -> str:
    """The answer-entity classification through the Decisions API; "" when unsure or on error.

    "unknown" is offered as a choice so the model can abstain, as it can on the chat path.
    The task's tokens, choice and confidence are recorded under `result_entity` in llm_usage.
    """
    import httpx  # a dependency of the openai SDK

    api_key = openai_key.current()  # FASTAPI-TEXT2SQL-409
    if not api_key:
        print("Error in result_entity classification (decisions): no OpenAI key on this request")
        return ""
    choices = [{"value": entity} for entity in allowed] + [{"value": "unknown"}]
    payload = {
        "model": _DECISIONS_BACKEND_MODEL,
        "input": user_question,
        "questions": [{"type": "choice", "instructions": instructions, "choices": choices}],
    }
    try:
        started = time.perf_counter()
        response = httpx.post(
            "https://api.openai.com/v1/decisions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=DECISIONS_TIMEOUT_SECONDS,
        )
        elapsed = time.perf_counter() - started
        response.raise_for_status()
        body = response.json()
    except Exception as e:
        # Classification is best-effort; never let it break a request.
        print(f"Error in result_entity classification (decisions): {str(e)}")
        return ""
    answer = (body.get("answers") or [{}])[0] or {}
    choice = str(answer.get("choice") or "").strip().lower()
    confidence = answer.get("confidence")
    usage_body = body.get("usage") or {}
    _record_llm_usage(
        "result_entity", DECISIONS_RESULT_ENTITY_MODEL,
        prompt_tokens=usage_body.get("input_tokens", 0),
        cached_tokens=(usage_body.get("input_tokens_details") or {}).get("cached_tokens", 0),
        completion_tokens=usage_body.get("output_tokens", 0),
    )
    usage = _llm_usage.get()
    if usage is not None:
        with _llm_usage_lock:
            entry = usage.get("result_entity")
            if entry is not None:
                entry["decision_choice"] = choice
                entry["decision_confidence"] = confidence
    print(f"[decisions] result_entity: {choice!r}, confidence {confidence}, {elapsed:.2f} s")
    if choice not in allowed:
        return ""
    if isinstance(confidence, (int, float)) and confidence < DECISIONS_MIN_CONFIDENCE:
        return ""
    return choice


def _result_entity_rules(allowed) -> str:
    """The answer-entity instructions shared by the one-word and the intent classifiers."""
    return (
        "You classify what kind of thing a user wants LISTED in the results of a "
        "movie / TV database query. Reply with EXACTLY ONE lowercase word from this set:\n"
        + ", ".join(allowed) + "\n"
        "Decide the type of the ROWS the user wants back — never the filters/constraints "
        "used to narrow the search.\n"
        "Filter traps (do NOT return one of these just because the word appears in the "
        "question):\n"
        "- A named collection / franchise, award, genre, list, company, network, movement "
        "or location used as a CONSTRAINT is a filter, not the answer. Phrases like 'in the "
        "Criterion collection', 'won the Palme d'Or', 'Sci-Fi movies', 'on Netflix', 'set in "
        "Paris' only scope the query.\n"
        "- 'movie' / 'film' / 'TV' / 'serie' in front of a role ('movie directors') only "
        "scopes the medium; the role is what the user wants listed.\n"
        "Image requests: 'pictures / photos / portraits / images / posters / backdrops OF a "
        "person, movie or serie' means the user wants the IMAGE ROWS, not the entity card -> "
        "return the image type: person_image ('<person> pictures/photos/portraits/images'), "
        "movie_image / serie_image ('<movie/serie> posters/backdrops/images').\n"
        "Examples:\n"
        "- 'List the movie directors with the most movies in the Criterion collection' -> person "
        "(the directors are the answer; 'Criterion collection' is only a filter).\n"
        "- 'Which movie directors died in 2025?' -> person.\n"
        "- 'movies with Brad Pitt' -> movie.\n"
        "- 'who directed Inception?' -> person.\n"
        "- 'Cinematographer Darius Khondji' / 'Directeur de la photographie Darius Khondji' / "
        "'Réalisateur Christopher Nolan' -> person (a role followed by a name and nothing else names "
        "the person; a word such as 'photographie' or 'film' inside a job title asks for no works).\n"
        "- 'List Criterion collection movies' -> movie (you want movies; the collection filters).\n"
        "- 'What collections is Inception part of?' -> collection (here the collections ARE the answer).\n"
        "- 'Sci-Fi series on HBO' -> serie (the genre filters).\n"
        "- 'List Sci-Fi movies' -> movie (the genre filters).\n"
        "- 'What are all the movie genres?' / 'list the genres' -> genre (here the genres ARE the answer).\n"
        "- 'Show Zendaya pictures' / 'photos of Timothee Chalamet' -> person_image (the photos are the answer, not the person card).\n"
        "- 'Dune posters' -> movie_image.  'backdrops of Breaking Bad' -> serie_image.\n"
        "- 'Movies based on Dracula' / 'series adapted from a manga' -> movie / serie (the source work filters).\n"
        "- 'What is Scarface based on?' / 'which work has been adapted the most?' -> source_work (the source works ARE the answer).\n"
        # Characters. Without these lines every such question was answered with the actors or the
        # works (measured on 2027-01-02, ten questions, in English and in French).
        "- 'Which characters have been played by the most actors?' / 'who is Hercule Poirot?' / 'quels "
        "personnages Connery et Moore ont-ils joués tous les deux ?' / 'which real people have been "
        "portrayed in the most films?' / 'which characters appear in the most James Bond films?' / "
        "'which characters has Harrison Ford played more than once?' / 'which characters has Mel Blanc voiced?' / 'how many characters are there?' "
        "-> character (the characters ARE the answer, ranked, counted, shared or named alone).\n"
        "- 'Who are the characters of Casablanca?' -> person (the cast of one work, one row per actor with "
        "the role).  'What roles has Meryl Streep played?' / 'which characters has Meryl Streep played?' "
        "-> movie (the films, with the role in each; character only for 'more than once', a ranking "
        "of the roles, or the characters a person voiced).  'Who played Zorro?' -> person.  'Movies with Hercule Poirot' -> movie.  'Who is Clint "
        "Eastwood?' -> person (a person of the cinema, not a character).\n"
        "- 'Which movies did the Beatles make together?' / 'Monty Python films' -> movie; 'TV series by Monty Python' -> serie (the group filters; its works are the answer).\n"
        "- 'Who are the members of the Beatles?' -> person.  'Which bands was Paul McCartney in?' -> group.\n"
        "- 'Which cult films came out in the 1980s?' / 'Ridley Scott box office bombs' -> movie (the "
        "reception label filters).  'What was the critical reception of Inception?' / 'how was Heat "
        "received?' -> movie (one film's row, with its scores and labels; never reception).  'What is a "
        "cult film?' / 'list the reception labels' -> reception (the labels ARE the answer).\n"
        # Screenplay figures. Measured on 2026-12-13 with gpt-6-luna and without this
        # example, five calls per question: 'location' 5 times of 5 for "Combien de lieux
        # compte le scénario du Parrain ?", 'technical' 2 of 5 for "How many scenes are in the
        # screenplay of The Godfather?". The SQL step had read the right column on the film's
        # row each time, and the answer-entity guard then made it regenerate a query on the
        # locations or the technical attributes. The example has three parts: the film-level
        # figures (movie), then two counter-examples that must not move, a question about
        # each character (person) and the real places of the story or of the shoot (location).
        "- 'How many scenes does the screenplay of Heat have?' / 'how many locations in the script "
        "of Alien?' / 'combien de lieux compte le scénario de Heat ?' / 'how long is the screenplay "
        "of Chinatown?' -> movie (a count, a length or a share of one film's screenplay as a whole, "
        "its scenes, locations, sets, pages, words, speaking characters, share of dialogue, of night "
        "or of interior scenes, is read on that film's row; never location or technical).  'Who "
        "speaks the most in the screenplay of Heat?' / 'each "
        "character's share of the dialogue in Alien' -> person (one row per speaking character).  "
        "'Where is the story of Heat set?' / 'where was Alien filmed?' / 'how many filming locations "
        "does Alien have?' -> location (here the real places ARE the answer).\n"
        "If the answer mixes movies and series, or you are genuinely unsure, reply exactly: "
        "unknown (the caller then trusts the SQL-generation step instead).\n"
    )


def f_classify_result_entity(user_question: str, allowed_entities, strmodel: str = "default") -> str:
    """Classify which entity type the user wants *listed*, from the ORIGINAL question.

    ``result_entity`` is normally decided by the text-to-SQL LLM on the ANONYMIZED
    question. Anonymization can flip the apparent answer type when the head noun is
    itself an entity word: e.g. "Which movie directors died in 2025?" anonymizes to
    "Which movie {{Department_name1}} died in {{Death_year1}}?", in which the leftover
    "movie" reads as the head, so the model returns movies instead of the directors.
    Re-deriving the expected answer type from the original question (which still says
    "directors") gives the answer-entity guard a trustworthy expectation to enforce.
    Extends the answer-entity guard (FASTAPI-TEXT2SQL-117/-136).

    Args:
        user_question: The original, de-anonymized user question.
        allowed_entities: Iterable of valid lowercase result-entity strings
            (passed in by the caller; the single source of truth is
            ``main._RESULT_ENTITY_SOURCES``, so this never drifts).
        strmodel: Optional model override; "default" -> ``strresultentitymodeldefault``.

    Returns:
        A lowercase entity string contained in ``allowed_entities``, or "" when the
        model is uncertain or the answer is multi-entity / unmapped. On "" the caller
        falls back to the LLM's own ``result_entity`` (legacy behavior).
    """
    allowed = [str(e).strip().lower() for e in allowed_entities if str(e).strip()]
    if not user_question or not user_question.strip() or not allowed:
        return ""
    model_to_use = _normalize_llm_model(strmodel, strresultentitymodeldefault)
    system_prompt = _result_entity_rules(allowed) + (
        "Reply with only the single word: no punctuation, no quotes, no explanation."
    )
    if model_to_use == DECISIONS_RESULT_ENTITY_MODEL:
        return _classify_result_entity_by_decisions(user_question, allowed, system_prompt)
    try:
        raw = _call_chat_llm(
            model=model_to_use,
            system_prompt=system_prompt,
            user_prompt=user_question,
            temperature=0,
            cache_label="result_entity",
        ).strip().lower()
    except Exception as e:
        # Classification is best-effort; never let it break a request.
        print(f"Error in result_entity classification: {str(e)}")
        return ""
    # Defend against stray punctuation / extra words: keep the first [a-z_] token only.
    token = re.split(r"[^a-z_]+", raw, maxsplit=1)[0] if raw else ""
    return token if token in allowed else ""


# FASTAPI-TEXT2SQL-353. The same call also reads the question's intent: what the user wants to
# know about the rows (the task), which quantities (the focus) and an explicit view. One call,
# the same slot in parallel with SQL generation, so no added latency at the median; the reply
# grows from one word to a short JSON object. RESULT_INTENT=0 restores the one-word call, and
# the intent then comes from the keyword rules of result_intent.py. The examples below are
# deliberately NOT questions of the evaluation bank, whose labels judge this prompt.
RESULT_INTENT = os.getenv("RESULT_INTENT", "1").strip().lower() in {"1", "true", "yes", "on"}

_RESULT_INTENT_INSTRUCTIONS = (
    "Second, read what the user wants to KNOW about those rows, the task, exactly one of:\n"
    "- list: the rows themselves, no quantity asked ('movies with Brad Pitt', 'movie with IMDb id "
    "tt0110912', 'tell me about Inception', 'Sci-Fi series on HBO').\n"
    "- value: a quantity of one item, of each listed item, or a total or an average over a set "
    "('how long is Dune?', 'the Mission: Impossible films with the runtime of each', 'average budget "
    "of Ridley Scott films', 'total box office of the Shrek films', 'how many seasons does The Office "
    "have?').\n"
    "- rank: rows ordered by a measure, a superlative or a top N, even when the measure of each row "
    "is also asked ('the ten longest Spielberg films', 'which directors made the most westerns?', "
    "'how many films per country, from most to least?').\n"
    "- count: how many rows match ('how many films did Spike Lee direct?', 'how many series are "
    "there?').\n"
    "- compare: two or more NAMED items set against each other ('which is longer, Heat or "
    "Casino?', 'compare the budgets of Jaws and Alien').\n"
    "- sequence: the rows in their natural or chronological order, no measure asked ('the Bourne "
    "films in release order', 'the Mad Max films from the first to the latest').\n"
    "- trend: a measure over time, per year or per decade ('how many westerns were released per "
    "decade?', 'average runtime of comedies per year').\n"
    "- relate: how named items are connected ('what do Scorsese and De Niro have in common?').\n"
    "- verdict: a yes/no question ('did Kubrick direct Spartacus?').\n"
    "A question asking for a value of each item 'in release order' is value, not sequence.\n"
    "focus: the quantities the question asks about, as canonical names from: runtime, budget, "
    "revenue, profit, seasons, episodes, rating, votes, popularity, count, birth, death, age, "
    "release_date. [] when it asks for none.\n"
    "requested_view: 'table', 'chart' or 'cards' only when the user explicitly asks for that form "
    "('as a table'), else ''.\n"
    "Reply with ONLY one JSON object, no prose, no code fence:\n"
    '{"entity": "<one word of the set above, or unknown>", "task": "<task>", "focus": [], '
    '"requested_view": ""}'
)


def f_classify_result_intent(user_question: str, allowed_entities, strmodel: str = "default"):
    """The answer entity AND the intent of the ORIGINAL question, in one call.

    Returns ``(entity, intent)``: ``entity`` keeps the contract of ``f_classify_result_entity``
    (a value of ``allowed_entities`` or "" to abstain), ``intent`` is the core intent of
    ``result_intent.parse_classifier_reply`` (``{task, focus, requested_view, source: "llm"}``)
    or None when the call failed, the reply carried no usable task, the Decisions arm is
    selected (one choice per call, entity only) or RESULT_INTENT is off. On None the caller
    reads the intent from the keyword rules.
    """
    import result_intent

    allowed = [str(e).strip().lower() for e in allowed_entities if str(e).strip()]
    if not user_question or not user_question.strip() or not allowed:
        return "", None
    model_to_use = _normalize_llm_model(strmodel, strresultentitymodeldefault)
    if not RESULT_INTENT or model_to_use == DECISIONS_RESULT_ENTITY_MODEL:
        return f_classify_result_entity(user_question, allowed, strmodel), None
    system_prompt = (
        _result_entity_rules(allowed).replace(
            "Reply with EXACTLY ONE lowercase word from this set:",
            "First, the entity: EXACTLY ONE lowercase word from this set:", 1)
        + _RESULT_INTENT_INSTRUCTIONS
    )
    try:
        raw = _call_chat_llm(
            model=model_to_use,
            system_prompt=system_prompt,
            user_prompt=user_question,
            temperature=0,
            cache_label="result_entity",
        )
    except Exception as e:
        # Same message as the one-word classifier: the benches turn it back into an error.
        print(f"Error in result_entity classification: {str(e)}")
        return "", None
    return result_intent.parse_classifier_reply(raw, allowed)


def f_resolve_complex_question(user_question: str, strcomplexquestionmodel: str = "default",
                               context_note: str = ""):
    """Entity identification: rewrite a non-anonymized question into a simpler question for Text-to-SQL.

    ``context_note`` (FASTAPI-TEXT2SQL-367) is appended after the filled template, below the
    cache boundary, so the provider prompt cache keeps the whole instruction prefix. It tells
    the model a fact about this request that the prompt cannot know, today only that no
    database query has run yet."""
    print("Entity identification")
    print("User question:", user_question)

    model_to_use = _normalize_llm_model(strcomplexquestionmodel, strcomplexquestionmodeldefault)
    temperature_to_use = _complex_question_temperature(model_to_use)
    print("Entity identification LLM model:", model_to_use)

    try:
        try:
            formatted_prompt = complex_question_prompt_template.replace("{user_question}", user_question)
            if context_note:
                formatted_prompt = formatted_prompt.rstrip() + "\n\n" + context_note.strip() + "\n"
        except Exception as format_error:
            print(f"Error formatting entity identification prompt template: {str(format_error)}")
            print(f"User question: '{user_question}'")
            return {"error": f"Prompt formatting failed: {str(format_error)}"}

        try:
            json_content = _call_chat_llm(
                model=model_to_use,
                system_prompt="You are a powerful question resolver. Respond only with the JSON content, no explanations.",
                user_prompt=formatted_prompt,
                temperature=temperature_to_use,
                cache_label="complex_question",
            ).strip()
        except Exception as api_error:
            msg = str(api_error)
            # 2026-12-15: no substitute model any more. The escalation used to retry once with a fixed
            # model of the same provider (gpt-6-sol, gemini-3.8-flash) when the chosen one was not
            # found or not accessible; the visitor's key then paid for a model they had not chosen.
            # Every call now runs on the chosen model or fails with the provider's own message.
            print(f"LLM API call failed: {msg}")
            print(f"API error type: {type(api_error)}")
            return {"error": f"LLM API call failed: {msg}"}

        if json_content.startswith("```json"):
            json_content = json_content[7:].strip()
        if json_content.endswith("```"):
            json_content = json_content[:-3].strip()

        cleaned_content = json_content.strip().strip('\n').strip('\r').strip('\n')
        if not cleaned_content.startswith('{') or not cleaned_content.endswith('}'):
            return {"error": "Incomplete JSON response from API", "raw_content": json_content}

        try:
            parsed = json.loads(cleaned_content)
        except json.JSONDecodeError as json_error:
            print(f"JSON parsing error in entity identification: {str(json_error)}")
            return {"error": f"JSON parsing failed: {str(json_error)}", "raw_content": json_content}
        # JSON guardrail (FASTAPI-TEXT2SQL-038): validate the output shape.
        ok, guard_error = json_guardrails.validate_llm_json(parsed, "complex_question")
        if not ok:
            print(f"JSON guardrail failed in entity identification: {guard_error}")
            return {"error": f"JSON guardrail: {guard_error}", "raw_content": json_content}
        return parsed

    except Exception as e:
        print(f"Error in entity identification: {str(e)}")
        return {"error": str(e)}


def f_build_retry_question_from_reasoning(resolved: dict) -> str:
    """Convert structured entity identification output into a retry question string."""
    try:
        if not isinstance(resolved, dict):
            return ""
        items = resolved.get("items")
        base_q = str(resolved.get("question") or "").strip()
        if not isinstance(items, list) or len(items) == 0:
            return base_q

        cleaned_items = []
        for it in items:
            if not isinstance(it, dict):
                continue
            v = str(it.get("value") or "").strip()
            if v == "":
                continue
            y = str(it.get("year") or "").strip()
            bare = v
            if re.fullmatch(r"\d{4}", y or ""):
                v = f"{v} ({y})"
            t = str(it.get("type") or "").strip().lower()
            cleaned_items.append({"type": t, "value": v, "year": y, "bare_value": bare})

        if len(cleaned_items) == 0:
            return base_q

        if len(cleaned_items) == 1 and base_q == "":
            it0 = cleaned_items[0]
            t0 = it0.get("type")
            # The title WITHOUT its parenthesised year, because the single-item patterns below
            # state the year themselves: `Movie Blade Runner (1982) released in 1982` was what
            # this branch produced, and the redundancy only stayed invisible because the branch
            # is nearly dead on the entity identification retry path (the stronger model almost always fills
            # `question`, so `base_q` is not empty and this code is skipped). The vision
            # pre-stage of FASTAPI-TEXT2SQL-114 never fills `question`, so it exercises this
            # branch on every lone photo. The list branch below keeps the parenthesised form,
            # which is right there: `Movies A (1931), B (1992)` has nowhere else to put a year.
            v0 = it0.get("bare_value") or it0.get("value")
            y0 = it0.get("year")
            if t0 == "movie":
                if re.fullmatch(r"\d{4}", y0 or ""):
                    return f"Movie {v0} released in {y0}"
                return f"Movie {v0}"
            if t0 == "person":
                if re.fullmatch(r"\d{4}", y0 or ""):
                    return f"Person {v0} born in {y0}"
                return f"Person {v0}"
            if t0 == "serie":
                if re.fullmatch(r"\d{4}", y0 or ""):
                    return f"Serie {v0} ({y0})"
                return f"Serie {v0}"
            if t0 == "topic":
                return f"Topic {v0}"
            return v0

        if len(cleaned_items) >= 2:
            types = [c.get("type") for c in cleaned_items]
            t0 = types[0] if types else ""
            same_type = all(t == t0 for t in types)
            prefix = "Items"
            if same_type:
                if t0 == "movie":
                    prefix = "Movies"
                elif t0 == "person":
                    prefix = "Persons"
                elif t0 == "topic":
                    prefix = "Topics"
                elif t0 == "company":
                    prefix = "Companies"
                elif t0 == "network":
                    prefix = "Networks"
                elif t0 == "location":
                    prefix = "Locations"
                elif t0 == "serie":
                    prefix = "Series"
                elif t0:
                    prefix = f"{t0.capitalize()}s"
            values = [c.get("value") for c in cleaned_items if c.get("value")]
            if values:
                return f"{prefix} " + ", ".join(values)
        return base_q
    except Exception:
        try:
            return str(resolved.get("question") or "").strip()
        except Exception:
            return ""


# FASTAPI-TEXT2SQL-300. Resolver item type -> (identity-pattern first word, placeholder
# prefix). Only the types whose identity card is a bare title or name: the retry of such a
# card must reach the pipeline as data, since re-extracting `Serie Sherlock` read "Sherlock"
# as a character, and a bare `Serie {{Serie_title1}}` was answered with the series' images.
_IDENTITY_SEED_TYPES = {
    "movie": ("movie", "Movie_title"),
    "serie": ("serie", "Serie_title"),
    "person": ("person", "Person_name"),
    "topic": ("topic", "Topic_name"),
    "collection": ("collection", "Collection_name"),
    "location": ("location", "Location_name"),
    "company": ("company", "Company_name"),
    "network": ("network", "Network_name"),
}


def f_build_identity_retry_seed(resolved: dict, retry_question: str) -> "dict | None":
    """Seed the entity identification retry with the entity the resolver already typed (FASTAPI-TEXT2SQL-300).

    Returns None unless the retry is an IDENTITY lookup: exactly one item, of a seedable
    type, and a retry question that starts with that type's pattern word (`Serie Sherlock`
    for a `serie` item). A relation question (`In which city does Pulp Fiction take place?`)
    keeps its question form and today's full pipeline.

    The seed is what entity extraction would have returned, built without an LLM call:
    ``{"result_entity": "serie", "extraction": {"question": "{{Serie_title1}}",
    "query_mode": "named_entity_query", "Serie_title1": "Sherlock"}}``. A movie keeps its
    year in parentheses, `{{Movie_title1}} ({{Release_year1}})`, the form that returned the
    right movie in every riddle of the 2026-09-24 and -25 rounds. A series keeps its first-air
    year the same way, `{{Serie_title1}} ({{First_air_year1}})`: `Serie Friends` alone left
    four same-title candidates for the voice-agent to disambiguate.
    """
    try:
        if not isinstance(resolved, dict):
            return None
        items = [it for it in (resolved.get("items") or []) if isinstance(it, dict)]
        if len(items) != 1:
            return None
        strtype = str(items[0].get("type") or "").strip().lower()
        if strtype not in _IDENTITY_SEED_TYPES:
            return None
        strvalue = str(items[0].get("value") or "").strip()
        if strvalue == "":
            return None
        strpatternword, strprefix = _IDENTITY_SEED_TYPES[strtype]
        arrwords = str(retry_question or "").strip().split()
        if not arrwords or arrwords[0].lower() != strpatternword:
            return None
        stryear = str(items[0].get("year") or "").strip()
        if not re.fullmatch(r"\d{4}", stryear):
            stryear = ""
        # The item value may already carry the year (`Alien (1979)`): split it off.
        match_year = re.fullmatch(r"(.+?)\s*\((\d{4})\)", strvalue)
        if match_year:
            strvalue = match_year.group(1).strip()
            stryear = stryear or match_year.group(2)

        strplaceholder = f"{strprefix}1"
        dctextraction = {"question": "{{" + strplaceholder + "}}", "query_mode": "named_entity_query",
                         strplaceholder: strvalue}
        if stryear and strtype == "movie":
            dctextraction["question"] = "{{Movie_title1}} ({{Release_year1}})"
            dctextraction["Release_year1"] = stryear
        elif stryear and strtype == "serie":
            dctextraction["question"] = "{{Serie_title1}} ({{First_air_year1}})"
            dctextraction["First_air_year1"] = stryear
        elif stryear and strtype == "person":
            dctextraction["question"] = "{{Person_name1}} born in {{Birth_year1}}"
            dctextraction["Birth_year1"] = stryear
        return {"result_entity": strtype, "extraction": dctextraction}
    except Exception:
        # A seed that cannot be built leaves the retry on today's path, never breaks it.
        return None


# FASTAPI-TEXT2SQL-263. The entity-card patterns the stronger model is allowed to emit
# (`data/complex_question.md`). A rewrite that collapses to one of these has stopped asking
# anything: it identifies a thing. Kept in sync with the prompt's pattern list.
_RETRY_ENTITY_CARD_PREFIXES = (
    "movie", "movies", "serie", "series", "person", "persons", "people",
    "topic", "topics", "collection", "collections", "location", "locations",
    "company", "companies", "network", "networks", "award", "awards",
    "nomination", "nominations", "movement", "movements",
    "group", "groups", "death", "deaths", "items",
)
# "List"/"Lists" are deliberately absent. `List Criterion Collection` (the entity card) and
# `list movies happening in Paris` (a request) are the same first word, and no test of form
# separates them. Missing a genuine `List X` rewrite is the cheaper error: this signal can
# drive a warning or a refusal, so a false alarm costs more than a silence.

# Interrogative markers, English and French. A question carrying one of these asks about a
# RELATION of the entity, not about the entity's identity.
_RETRY_INTERROGATIVE_WORDS = (
    "who", "what", "which", "where", "when", "why", "how", "whose", "whom",
    "qui", "que", "quoi", "quel", "quelle", "quels", "quelles", "ou", "où",
    "quand", "pourquoi", "comment", "combien", "list", "give", "show", "name",
    "find", "liste", "donne", "montre", "cite", "trouve",
)


def f_retry_question_drops_intent(
    original_question: str,
    retry_question: str,
    expected_result_entity: str = "",
    retry_result_entity: str = "",
) -> bool:
    """True when the stronger model's rewrite replaced the question instead of repairing it.

    FASTAPI-TEXT2SQL-263. Not every rewrite is a loss. `Marion Morrison` -> `Person John
    Wayne` keeps the intention and serves it better, and `guess the movie with a rosebud` ->
    `Movie Citizen Kane (1941)` IS the answer, in entity-card form, which is exactly what the
    entity identification prompt exists to produce. But `In which city the action of movie Pulp
    Fiction takes place?` -> `Movie Pulp Fiction (1994)` REPLACES the question, and the API
    then answers something nobody asked, with no error and no signal. That is the one failure
    mode `data/complex_question.md` tells the model never to produce, applied to questions
    rather than to names.

    TWO conditions, both required, because neither carries it alone:

    1. **Form.** The original asks about a relation (an interrogative marker, or a question
       mark) and the rewrite has collapsed into a bare entity card. Alone, this flags the
       legitimate `which movie has a rosebud?` -> `Movie Citizen Kane`.
    2. **Type.** The answer entity the ORIGINAL question calls for is not the one the retry
       returned: asked for a city, given a movie. This is the discriminator, and it is free:
       `expected_result_entity` is already classified from the original question by the
       answer-entity guard (-117/-136), and `retry_result_entity` is on the retry response.

    Both classifications are required. When either is missing the function returns False:
    a silence is cheaper than a wrong alarm on a signal that may drive a refusal.
    """
    try:
        _orig = str(original_question or "").strip().lower()
        _retry = str(retry_question or "").strip().lower()
        _expected = str(expected_result_entity or "").strip().lower()
        _returned = str(retry_result_entity or "").strip().lower()
        if _orig == "" or _retry == "":
            return False
        # Condition 2 first: it is the cheap, decisive one.
        if _expected == "" or _returned == "" or _expected == _returned:
            return False

        def _words(text: str) -> list:
            return re.findall(r"[a-zà-ÿ]+", text)

        _orig_words = _words(_orig)
        _retry_words = _words(_retry)
        if not _orig_words or not _retry_words:
            return False

        original_asks = ("?" in _orig) or any(w in _RETRY_INTERROGATIVE_WORDS for w in _orig_words)
        if not original_asks:
            return False

        retry_asks = ("?" in _retry) or any(w in _RETRY_INTERROGATIVE_WORDS for w in _retry_words)
        if retry_asks:
            return False

        return _retry_words[0] in _RETRY_ENTITY_CARD_PREFIXES
    except Exception:
        # A guard that raises must not break the retry it is only meant to describe.
        return False


# FASTAPI-TEXT2SQL-355. The two identity patterns of data/complex_question.md, as the stronger
# model writes them: `Movie Taxi Driver (1976)`, `Serie The Diplomat (2023)`. Anything else
# (a list, a relation, a person, a criterion) is not one work and gets no identity check.
_COMPLEX_IDENTITY_PATTERN = re.compile(r"^(Movie|Serie)\s+(.+?)\s*\((\d{4})\)\s*$", re.IGNORECASE)
# FASTAPI-TEXT2SQL-372. The person identity pattern: `Person Michael Jackson born in 1958`. The
# birth year is optional (`Person Alan Parker`); without it every namesake is a candidate.
_COMPLEX_PERSON_IDENTITY_PATTERN = re.compile(
    r"^Person\s+(.+?)(?:\s+born\s+in\s+(\d{4}))?\s*$", re.IGNORECASE)


def f_build_complex_identity_target(resolved, retry_question: str):
    """The work an entity identification rewrite identifies, for the homonym check of the retry (-355).

    Returns ``{"type": "movie"|"serie"|"person", "title", "year", "known_credits"}`` when the rewritten
    question is ONE identity lookup and the model gave at least one credit, else None. The
    rewrite itself is never changed: the credits travel beside it, and the retry uses them only
    when several works share the title and the year (``vision_identity.pick_vision_identity``).
    """
    try:
        text = str(retry_question or "").strip()
        if not isinstance(resolved, dict):
            return None
        credits = _normalize_known_credits(resolved.get("known_credits"))
        if not credits:
            return None
        match = _COMPLEX_IDENTITY_PATTERN.match(text)
        if match:
            return {"type": match.group(1).lower(), "title": match.group(2).strip(),
                    "year": match.group(3), "known_credits": credits}
        # FASTAPI-TEXT2SQL-372: a person, told apart by what the model knows of them.
        match = _COMPLEX_PERSON_IDENTITY_PATTERN.match(text)
        if match and any(credits.get(k) for k in ("known_for", "department", "country_of_birth")):
            return {"type": "person", "title": match.group(1).strip(),
                    "year": match.group(2) or "", "known_credits": credits}
        return None
    except Exception:
        # A target that cannot be built leaves the retry on today's path, never breaks it.
        return None


# FASTAPI-TEXT2SQL-367. The -221 branch of complex_question.md defers to a database result,
# and on a descriptive identification that result does not exist: extraction routed the
# question here before any SQL was written. The model still answers `authoritative_empty`
# on part of the calls (2641 EN 2 of 4, 2718 EN, 2705 EN, 2711 EN), so the caller asks once
# more with this fact stated.
COMPLEX_NO_QUERY_RAN_NOTE = (
    "Note from the app: no database query has run for this question yet, so there is no "
    "database result for you to defer to, and `authoritative_empty` cannot apply. If the "
    "question describes one work or one person (a role, a plot, a premise), identify it and "
    "return it with the Movie, Serie or Person pattern. If it asks for the works of a named "
    "person, return a question the Text-to-SQL app can query for them (`Movies of <Name>`, "
    "with the year or the role the question gives). Keep `authoritative_empty` false."
)


def _normalize_unsupported_clues(raw) -> list:
    """Clean the ``unsupported_clues`` of an entity identification answer into a list of texts.

    The field is not typed in json_guardrails on purpose, like ``known_credits``: a malformed
    value must not cost the whole answer. A lone string counts as one clue; anything else that
    is not a list of non-empty texts counts as no clue, which leaves the answer as it was before
    the field existed."""
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [re.sub(r"\s+", " ", c).strip() for c in raw if isinstance(c, str) and c.strip()]


def f_apply_unsupported_clues_guard(resolved):
    """Turn a guess the model itself says does not fit into a question back to the user.

    FASTAPI-TEXT2SQL-442. "The 1973 mafia film by Martin Scorsese set in Naples, about a Russian
    hitman" describes a film that was never made (an internet meme). The stronger model answered
    `Movie Mean Streets (1973)` with the justification "it is not set in Naples and is not about
    a Russian hitman", and the pipeline, which reads the question line only, served the card.
    Measured on gpt-6.2-sol, the model in service, on 2026-12-12: the French wording failed this
    way twice out of two, the English one declined twice. A wording rule in the prompt depends on
    the model; this field does not: the model lists the clues its answer leaves unexplained, and
    a non-empty list means the answer is not served, whatever the question line says.

    Returns ``(resolved, clues)``. With no clue, or no question to withhold (an error, an
    authoritative empty), ``resolved`` is returned unchanged. Otherwise a copy where the question
    and the items are emptied, the guessed question is kept in ``guessed_question`` for the log,
    and ``error`` holds the model's own question back, or its justification when it wrote none,
    so question_decline reads it as a clarification.
    """
    if not isinstance(resolved, dict):
        return resolved, []
    clues = _normalize_unsupported_clues(resolved.get("unsupported_clues"))
    # The retry question the pipeline would build, not the question line alone: with an empty
    # question and filled items, f_build_retry_question_from_reasoning retries the items, and
    # a guard that read the question line only would let those candidates through.
    guessed = f_build_retry_question_from_reasoning(resolved)
    if not clues or not guessed or resolved.get("authoritative_empty"):
        return resolved, []
    guarded = dict(resolved)
    guarded["guessed_question"] = guessed
    guarded["question"] = ""
    guarded["items"] = []
    guarded["unsupported_clues"] = clues
    back = re.sub(r"\s+", " ", str(resolved.get("error") or "")).strip()
    if not back:
        back = re.sub(r"\s+", " ", str(resolved.get("justification") or "")).strip()
    if not back:
        back = "The closest match does not fit: " + "; ".join(clues) + "."
    guarded["error"] = back
    return guarded, clues


def f_second_complex_payload_wins(payload) -> bool:
    """Whether the -367 second entity identification call replaces the first answer.

    The second call runs when the first claimed an authoritative empty result although no SQL
    had run. A plain failure (has_error from a model error or a broken answer) keeps the first
    answer. A guess withheld by the FASTAPI-TEXT2SQL-442 guard also carries has_error, yet it is
    not a failure: its error is the model's question back ("Mean Streets is the closest film,
    but it is not set in Naples"), and keeping the first answer instead would replace that
    question with the generic fallback."""
    return isinstance(payload, dict) and (
        not payload.get("has_error") or bool(payload.get("unsupported_clues")))


def f_resolve_complex_question_retry_payload(user_question: str, strcomplexquestionmodel: str = "default",
                                             context_note: str = ""):
    """Run entity identification and package the retry payload used by the API flow."""
    resolved_complex = f_resolve_complex_question(user_question, strcomplexquestionmodel,
                                                  context_note=context_note)
    # FASTAPI-TEXT2SQL-442: a guess with clues it does not satisfy is never retried.
    resolved_complex, unsupported_clues = f_apply_unsupported_clues_guard(resolved_complex)
    retry_question = f_build_retry_question_from_reasoning(resolved_complex)
    try:
        reasoning_justification = str(resolved_complex.get("justification") or "").strip()
    except Exception:
        reasoning_justification = ""
    return {
        "resolved": resolved_complex,
        "retry_question": retry_question,
        # FASTAPI-TEXT2SQL-300: the type the resolver decided, as data, for an identity retry.
        "identity_seed": f_build_identity_retry_seed(resolved_complex, retry_question),
        # FASTAPI-TEXT2SQL-355: the work an identity rewrite names, with the credits the model
        # knows for it, so the retry can tell it apart from its namesakes. None otherwise.
        "identity_target": f_build_complex_identity_target(resolved_complex, retry_question),
        "justification": reasoning_justification,
        "has_error": not (isinstance(resolved_complex, dict) and not resolved_complex.get("error")),
        # FASTAPI-TEXT2SQL-221. Distinct from has_error on purpose: this is not a failure,
        # it is the model affirming that the empty database result stands. The caller has
        # to be able to tell the two apart, which is what -156 and -207 have been asking
        # for, and what an empty "question" alone could never express.
        "authoritative_empty": bool(
            isinstance(resolved_complex, dict) and resolved_complex.get("authoritative_empty")),
        # FASTAPI-TEXT2SQL-442: non-empty only when the guard withheld a guess (main.py logs it).
        "unsupported_clues": unsupported_clues,
    }


# ---------------------------------------------------------------------------
# Vision identification, the sixth LLM task (FASTAPI-TEXT2SQL-114)
# ---------------------------------------------------------------------------
# An image enters the pipeline as an `image_ref` on /search/text2sql, is read here, and
# leaves as a question in words. Everything downstream (entity extraction, text-to-SQL,
# resolution, cache, pagination) is untouched: only the MODALITY of the fuzzy input
# changes, which is what makes this feature much cheaper than it looks.
#
# Two boundaries worth knowing before editing this block.
#
# **This task identifies, it never composes the question that reaches the database.** The
# composition is deterministic, below, and that is a decision rather than an omission: the
# identification of an image does not depend on the question asked about it, so it is cached
# on the MD5 of the bytes (see vision_cache.py). A model-composed question would make the
# cached path and the fresh path produce different questions for the same photo, and the
# divergence would only show up in production, on the second turn of a conversation.
#
# **This task never answers a catalogue question.** "Who directed this?" is answered by the
# catalogue, from the work identified here. The prompt says so twice; the code enforces it by
# reading nothing but `hints`, `items`, `about_image`, `image_answer`, `authoritative_empty`.

# OpenAI bills an image by patches: a 1024x1024 photo at detail "high" is
# ceil(1024/32)^2 = 1024 patches, billed ceil(1024 * 1.2) = 1229 tokens, about $0.0123 at
# $10 per million. "low" divides that by twenty and loses the credits block of a poster,
# the most discriminating clue a poster carries. So: "high", and let the client
# bound the bill by resizing before the deposit (the front resizes to ~1024 px, q~0.8).
VISION_IMAGE_DETAIL = "high"

# Telling two candidates apart (FASTAPI-TEXT2SQL-114 point 8, arbitrage 5 of VOICE-AGENT-179).
# A candidate that clearly dominates opens its entry, with the alternative reported beside it;
# candidates that sit close are all presented, which is rule VOICE-AGENT-093.
#
# **These two values are PROVISIONAL and have not been measured.** The rule is that
# the threshold is settled on the twenty-image bench and not guessed, and that bench does not
# exist yet (FASTAPI-TEXT2SQL-277). They are named constants precisely so the measurement has
# somewhere to land: do not inline them, and do not tune them on a single bad photo.
VISION_CONFIDENCE_DOMINANT = 0.70
VISION_CONFIDENCE_MARGIN = 0.20

# At most this many candidates reach the composed question. Beyond it the model is listing
# rather than identifying, and a list question returns a page of unrelated rows.
VISION_MAX_CANDIDATES = 5

# The item types the composer knows how to phrase. Same vocabulary as complex_question.md,
# deliberately: f_build_retry_question_from_reasoning is shared with the entity identification retry path.
_VISION_ITEM_TYPES = (
    "movie", "serie", "person", "collection", "topic",
    "company", "network", "location", "other",
)

# How each type reads inside a user's own question. "who directed {phrase}?" must come out as
# a sentence, so these carry their article and stay lowercase. Per language, because the
# substitution happens INSIDE the user's own words: dropping "the movie Blade Runner" into
# "qui a realise ce film ?" would hand the pipeline a sentence no one wrote.
_VISION_TYPE_PHRASE = {
    "en": {
        "movie": "the movie",
        "serie": "the TV series",
        "person": "the person",
        "collection": "the collection",
        "topic": "the topic",
        "company": "the company",
        "network": "the network",
        "location": "the location",
    },
    "fr": {
        "movie": "le film",
        "serie": "la série",
        "person": "la personne",
        "collection": "la collection",
        "topic": "le sujet",
        "company": "la société",
        "network": "la chaîne",
        "location": "le lieu",
    },
}

# What is appended when the question carries no demonstrative to replace ("cast", "trivia").
#
# **Not a word of "image" or "picture" in here, and that is measured rather than tasteful.**
# The first wording was "the image shows {phrase}", and on 2026-09-20 the question "Movie?"
# came out as "Movie? (the image shows the movie The Big Sleep (1946))", which the
# answer-entity classifier read as a request for pictures OF a movie: it returned
# `movie_image` and the client got 50 posters instead of the film. The suffix had invented the
# very word the classifier keys on. "about" says the same thing and says nothing else.
#
# The French form avoids "a propos de" and "au sujet de" on purpose: both would have to
# contract in front of "le film", and the phrase is built elsewhere.
_VISION_SUBJECT_SUFFIX = {
    "en": "about {phrase}",
    "fr": "concernant {phrase}",
}

# A question that asks about the PIXELS, which no catalogue can answer: the tagline printed on
# a poster, the edition of a Blu-ray, whether the image is a poster or a frame. This list is a
# *may-call* gate and nothing more: when it fires the vision model is called even if the image
# is already in the recognition cache, because the answer depends on the question and the cache
# holds only the identification. When it does not fire and the model is called anyway (a cache
# miss), the model still has the final word through `about_image`. So a marker missing from
# this list costs one cached turn, never a wrong answer.
_VISION_IMAGE_QUESTION_MARKERS = (
    # English
    "poster", "cover", "sleeve", "jacket", "artwork", "blu-ray", "bluray", "dvd",
    "edition", "written", "writing", "tagline", "caption", "font", "typography",
    "logo", "colour of", "color of", "background", "screenshot",
    "in this image", "in this picture", "in this photo", "on this image",
    "what does it say", "what is written",
    # French
    "affiche", "jaquette", "pochette", "boitier", "couverture", "edition", "accroche",
    "police de caractere", "typographie", "couleur de", "arriere-plan", "capture",
    "photogramme", "sur cette image", "sur cette photo", "ecrit sur",
    "qu'est-ce qui est ecrit", "qu'y a-t-il d'ecrit",
)

# The demonstrative phrases a user actually types in front of a photo. The first match is
# replaced by the identified entity, which is the whole of "substituting the resolved entity
# into the user's question": "who directed this film?" becomes "who directed the movie Blade
# Runner (1982)?", keeping the interrogative form the catalogue needs (FASTAPI-TEXT2SQL-263).
_VISION_DEMONSTRATIVE_RE = re.compile(
    r"\b("
    r"(?:this|that|the)\s+(?:movie|film|picture|serie|series|show|tv\s+show|poster|image|photo|"
    r"person|actor|actress|director|character)"
    r"|(?:ce|cet|cette)\s+(?:film|long[-\s]m[eé]trage|s[eé]rie|affiche|image|photo|"
    r"personne|acteur|actrice|r[eé]alisateur|r[eé]alisatrice|personnage)"
    r"|celui[-\s]ci|celle[-\s]ci|ceux[-\s]ci|celles[-\s]ci"
    r")\b",
    re.IGNORECASE,
)

# The bare pronoun, handled apart because it must only fire when it stands alone at the end of
# a clause: "who directed this?" is a reference to the photo, "this movie" is already covered
# above, and "it is a comedy" is not a reference at all.
_VISION_PRONOUN_RE = re.compile(r"\b(this|it|ca|ça)\b(?=\s*[?!.,]|\s*$)", re.IGNORECASE)


# Which language the user actually wrote in, read off the demonstrative that matched rather
# than off `ui_language` (FASTAPI-TEXT2SQL-114). Measured on 2026-09-20: tmdb-front sends
# `ui_language=en` whatever the typed language, so "De quel film vient cette image ?" came back
# as "De quel film vient the movie The Shining (1980) ?", a sentence nobody wrote. The
# demonstrative that was replaced is the one piece of evidence available about the language of
# the QUESTION, and it costs nothing to read: a French alternative can only have matched French
# words. `ui_language` stays the fallback, for a question with no demonstrative at all.
_VISION_FRENCH_MATCH_RE = re.compile(
    r"^(?:ce|cet|cette|ces|celui|celle|ceux|celles|ça|ca)\b", re.IGNORECASE)


def _phrase_language(matched_text: str, ui_language: str) -> str:
    """Language to phrase the injected entity in: the question's own, else the UI's."""
    if matched_text and _VISION_FRENCH_MATCH_RE.match(matched_text.strip()):
        return "fr"
    if matched_text:
        return "en"
    return str(ui_language or "en").strip().lower()


# A question asking WHO IS IN THE PICTURE, which the faces answer better than a cast list
# (FASTAPI-TEXT2SQL-281). Measured on 2026-09-20: "who are the actors on this picture?" returned
# the 32 names of The Big Sleep, with Dorothy Malone at rank 11, while the vision model had read
# and named both visible faces. The names were in the response all along, in `hints.faces`, and
# thrown away.
_VISION_PERSON_QUESTION_MARKERS = (
    # English
    "who is this", "who is that", "who is he", "who is she", "who is the actor",
    "who is the actress", "who is the person", "who's this", "who's that", "who is it",
    "who are these", "who are those", "who are they", "who are the actors",
    "who are the actresses", "who are the people", "name the actors", "name these actors",
    "which actor", "which actress", "identify the actor", "identify the person",
    # French
    "qui est cet", "qui est cette", "qui est ce ", "qui est l'acteur", "qui est l'actrice",
    "qui est la personne", "c'est qui", "qui sont ces", "qui sont ils", "qui sont-ils",
    "qui sont les acteurs", "qui sont les actrices", "quel acteur", "quelle actrice",
)

# ... unless the question names a ROLE, in which case it asks about someone who is very
# probably not in the frame. "who directed this?" carries "who" and must never be answered by
# the faces: that person is found in the catalogue, from the work.
#
# Each entry is deliberately a WHOLE role word and not a stem. "film" was in the first draft
# and it would have disabled the feature in French on its own: "qui sont les acteurs de ce
# film ?" contains it, so every French person question would have fallen back to the cast, the
# exact behaviour this list exists to stop. Same reasoning removed "edit" (edition), "shot"
# and "score".
_VISION_ROLE_VERBS = (
    "directed", "director", "wrote", "writer", "written", "screenplay", "screenwriter",
    "produced", "producer", "composed", "composer", "music by", "score by", "filmed by",
    "edited by", "editor", "cinematograph",
    "realis", "r\u00e9alis", "sc\u00e9nariste", "scenariste", "sc\u00e9nario", "scenario",
    "\u00e9crit par", "ecrit par", "produit par", "producteur", "compositeur", "musique de",
    "monteur", "chef op\u00e9rateur", "chef operateur",
)


def question_targets_the_people_shown(user_question) -> bool:
    """True when the question asks who the people IN the image are.

    FASTAPI-TEXT2SQL-281, arbitrage of 2026-09-20 (option 1): when the model has read faces,
    such a question is answered by those faces rather than by the work's whole cast. Two
    conditions, and the second is what keeps it safe: a person-identity marker, and no role
    verb. "Who directed this?" carries "who" and is not about the visible people, so composing
    from the faces there would answer confidently and wrongly.

    Flattening an identity question into entity cards is NOT the -263 defect: -263 is about a
    question asking for a RELATION being replaced by a card. "Who is this?" asks for the card.
    """
    q = str(user_question or "").strip().lower()
    if not q:
        return False
    if any(verb in q for verb in _VISION_ROLE_VERBS):
        return False
    return any(marker in q for marker in _VISION_PERSON_QUESTION_MARKERS)


def question_targets_the_image(user_question) -> bool:
    """True when the question asks about the image itself rather than about the work.

    See ``_VISION_IMAGE_QUESTION_MARKERS``: this is a gate that decides whether the vision
    model MAY be called again on an image already recognised, never a verdict. The model
    itself answers that question, through ``about_image``, whenever it is called.
    """
    q = str(user_question or "").strip().lower()
    if not q:
        return False
    return any(marker in q for marker in _VISION_IMAGE_QUESTION_MARKERS)


def _normalize_known_credits(raw) -> dict:
    """Clean the ``known_credits`` block of one vision item (FASTAPI-TEXT2SQL-307).

    Returns ``{}`` when the block is absent or says nothing, so an empty block and a missing
    one are the same thing downstream.
    """
    if not isinstance(raw, dict):
        return {}

    def _names(values, cap):
        if not isinstance(values, list):
            return []
        out = []
        for v in values:
            s = str(v or "").strip()
            if s and s not in out:
                out.append(s)
        return out[:cap]

    credits = {
        "directors": _names(raw.get("directors"), 5),
        "lead_cast": _names(raw.get("lead_cast"), 3),
        "original_title": str(raw.get("original_title") or "").strip(),
        "original_language": str(raw.get("original_language") or "").strip().lower()[:2],
    }
    # FASTAPI-TEXT2SQL-372: what the entity identification model knows of a PERSON it rewrote as
    # `Person <name> born in <year>`. Absent from a work's block, so a vision item is unchanged.
    person = {
        "known_for": _names(raw.get("known_for"), 3),
        "department": str(raw.get("department") or "").strip()[:40],
        "country_of_birth": str(raw.get("country_of_birth") or "").strip().upper()[:2],
    }
    if any(person.values()):
        credits.update(person)
    return credits if any(credits.values()) else {}


def _normalize_vision_items(payload) -> list:
    """Return the payload's candidates as clean dicts, best first.

    Ranked on ``confidence`` with a stable sort, so the model's own order survives ties and
    a payload that omits confidence entirely keeps the order it was written in.
    """
    try:
        items = payload.get("items") if isinstance(payload, dict) else None
    except Exception:
        items = None
    if not isinstance(items, list):
        return []
    cleaned = []
    for it in items:
        if not isinstance(it, dict):
            continue
        value = str(it.get("value") or "").strip()
        if value == "":
            continue
        item_type = str(it.get("type") or "").strip().lower()
        if item_type not in _VISION_ITEM_TYPES:
            item_type = "other"
        year = str(it.get("year") or "").strip()
        if not re.fullmatch(r"\d{4}", year or ""):
            year = ""
        try:
            confidence = float(it.get("confidence"))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        raw_evidence = it.get("evidence")
        evidence = ([str(e).strip() for e in raw_evidence if str(e).strip()]
                    if isinstance(raw_evidence, list) else [])
        entry = {
            "type": item_type,
            "value": value,
            "year": year,
            "note": str(it.get("note") or "").strip(),
            "confidence": confidence,
            "evidence": evidence,
        }
        # FASTAPI-TEXT2SQL-307. Kept for works only, and only when the model said something:
        # a person or a collection has no namesake to tell apart by its credits, and an
        # identification cached before this field existed simply has none.
        credits = _normalize_known_credits(it.get("known_credits"))
        if item_type in ("movie", "serie") and credits:
            entry["known_credits"] = credits
        cleaned.append(entry)
    # No cap here: the cap is applied per KIND by select_vision_candidates, because a single
    # cap over a confidence-sorted list lets recognised faces evict the work
    # (FASTAPI-TEXT2SQL-281).
    cleaned.sort(key=lambda c: -c["confidence"])
    return cleaned


def select_vision_candidates(payload) -> dict:
    """Decide whether one candidate dominates, or whether they all have to be presented.

    Returns ``{"ranked": [...], "selected": item|None, "alternatives": [...],
    "dominant": bool}``. ``dominant`` is what tells the caller to compose the question from
    ONE candidate; otherwise the question lists them all and the ordinary same-name-cluster
    machinery (``name_ambiguity``) lets the client ask which one is meant.

    A single candidate is dominant by construction: there is nothing to be ambiguous with,
    and its own confidence is reported rather than used as a floor. Refusing it below a
    threshold would turn "one uncertain reading" into "no reading at all", which loses the
    evidence the user is entitled to see.
    """
    ranked = _normalize_vision_items(payload)
    # Works and people are capped SEPARATELY (FASTAPI-TEXT2SQL-281). A single cap over a list
    # sorted by confidence would let five recognised faces push the film out of a five-slot
    # list, and the photo would then be answered as if it showed nobody's film.
    works = [c for c in ranked if c["type"] != "person"][:VISION_MAX_CANDIDATES]
    people = [c for c in ranked if c["type"] == "person"][:VISION_MAX_CANDIDATES]
    # What the response reports is the union of the two capped lists, so `candidates` never
    # holds an item the composer could not have used.
    ranked = sorted(works + people, key=lambda c: -c["confidence"])
    # What a question about the SUBJECT is answered from: the work when there is one, the
    # people when the image shows no work at all (a portrait), which is the case that had no
    # answer before.
    pool = works or people
    if not pool:
        return {"ranked": ranked, "works": works, "people": people,
                "selected": None, "alternatives": [], "dominant": False}
    top = pool[0]
    if len(pool) == 1:
        return {"ranked": ranked, "works": works, "people": people,
                "selected": top, "alternatives": [], "dominant": True}
    runner_up = pool[1]
    dominant = (
        top["confidence"] >= VISION_CONFIDENCE_DOMINANT
        and (top["confidence"] - runner_up["confidence"]) >= VISION_CONFIDENCE_MARGIN
    )
    return {
        "ranked": ranked,
        "works": works,
        "people": people,
        "selected": top,
        "alternatives": pool[1:],
        "dominant": dominant,
    }


def vision_entity_phrase(item, ui_language: str = "en") -> str:
    """Phrase one identified candidate as it reads inside a sentence.

    ``{"type": "movie", "value": "Blade Runner", "year": "1982"}`` becomes
    ``the movie Blade Runner (1982)``, or ``le film Blade Runner (1982)`` in French.
    """
    if not isinstance(item, dict):
        return ""
    value = str(item.get("value") or "").strip()
    if value == "":
        return ""
    year = str(item.get("year") or "").strip()
    table = _VISION_TYPE_PHRASE.get(str(ui_language or "en").strip().lower(),
                                    _VISION_TYPE_PHRASE["en"])
    phrase = table.get(str(item.get("type") or "").strip().lower(), "")
    if re.fullmatch(r"\d{4}", year or ""):
        value = f"{value} ({year})"
    return f"{phrase} {value}".strip()


def compose_vision_question(payload, user_question: str = "", ui_language: str = "en",
                            subject_suffix=None) -> str:
    """Turn an identification into the question the rest of the pipeline will answer.

    Two shapes, one per case of the ticket:

    - **Photo alone.** ``f_build_retry_question_from_reasoning`` composes the canonical
      identity question, exactly as it does for the entity identification retry: ``Movie Blade
      Runner released in 1982``, or a list when several candidates are close.
    - **Photo plus a question.** The user's own question is kept and the identified entity is
      substituted into it, so ``who directed this film?`` becomes ``who directed the movie
      Blade Runner (1982)?``. Flattening it into a bare entity card would return the film and
      answer nothing, which is the defect recorded as FASTAPI-TEXT2SQL-263.

    With several close candidates AND a user question, the best candidate is substituted: a
    relation question needs one subject. The alternatives are not lost, they travel in
    ``vision_evidence`` and the client can re-ask on another one.

    ``subject_suffix`` (FASTAPI-TEXT2SQL-307) is ``{"en": ..., "fr": ...}``, the credit that
    told the identified work apart from its namesakes ("directed by Martin Scorsese"). It is
    appended to the substituted phrase, in the language the phrase is written in, so that a
    relation question about one of two 1976 *Taxi Driver* is asked about the right one.

    Returns "" when nothing was identified; the caller then treats the turn as an
    authoritative empty rather than searching for the user's raw words.
    """
    selection = select_vision_candidates(payload)
    ranked = selection["ranked"]
    if not ranked:
        return ""

    question = str(user_question or "").strip()

    # FASTAPI-TEXT2SQL-281, option 1. "Who are the actors on this picture?" is answered by the
    # faces the model read, not by the work's cast: the user pointed at two people and the cast
    # buried them among thirty-two. When no face was read, this does not fire and the question
    # falls through to the work, which is the pre-existing behaviour.
    if question and selection["people"] and question_targets_the_people_shown(question):
        return f_build_retry_question_from_reasoning(
            {"question": "", "items": selection["people"]})

    if question == "":
        items = [selection["selected"]] if selection["dominant"] else (selection["works"] or ranked)
        return f_build_retry_question_from_reasoning({"question": "", "items": items})

    # The demonstrative is located BEFORE the phrase is built, because the language it is
    # written in decides the language the phrase is written in.
    match = _VISION_DEMONSTRATIVE_RE.search(question) or _VISION_PRONOUN_RE.search(question)
    langue = _phrase_language(match.group(0) if match else "", ui_language)
    phrase = vision_entity_phrase(selection["selected"], langue)
    if phrase == "":
        return question
    if isinstance(subject_suffix, dict):
        suffix_text = str(subject_suffix.get(langue) or subject_suffix.get("en") or "").strip()
        if suffix_text:
            phrase = f"{phrase} {suffix_text}"

    if match:
        substituted = question[:match.start()] + phrase + question[match.end():]
    else:
        # No demonstrative to replace ("cast", "trivia", "awards"). Naming the subject beside
        # the question is the honest composition: it adds what the photo carried and removes
        # nothing of what was typed.
        suffix = _VISION_SUBJECT_SUFFIX.get(langue, _VISION_SUBJECT_SUFFIX["en"])
        substituted = f"{question} ({suffix.format(phrase=phrase)})"
    return substituted.strip()


# The strict schema is the primary path: the OpenAI documentation shows `response_format`
# json_schema and `reasoning_effort` together on chat.completions, which is exactly this call.
# The fallback below exists anyway, for two reasons and not out of superstition. AGENTS.md
# records a neighbouring refusal (function tools combined with `reasoning_effort` on
# gpt-5.6-sol), and this repository has never exercised structured outputs against the live
# API, so the first request of the first deployment is where a surprise would land. On a
# refusal this flag flips and every later call of the process goes straight to the plain-JSON
# contract the other five tasks use, cleaned and validated the same way. Same degrade-once
# idiom as sql_cache._RESULT_ENTITY_COLUMN_AVAILABLE.
_VISION_STRUCTURED_OUTPUTS_AVAILABLE = True

# The contract, as a strict JSON schema. Strict mode demands that every property be listed in
# `required` and that every object refuse additional properties, so an optional field is
# expressed as a field the model must emit empty, never as an absent one.
_VISION_RESPONSE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["hints", "items", "about_image", "image_answer",
                 "authoritative_empty", "justification", "error"],
    "properties": {
        "hints": {
            "type": "object",
            "additionalProperties": False,
            "required": ["kind", "title_text", "credits_block", "faces",
                         "era_cues", "genre_cues", "text_language"],
            "properties": {
                "kind": {"type": "string",
                         "enum": ["poster", "frame", "still", "physical_media", "other"]},
                "title_text": {"type": "string"},
                "credits_block": {"type": "string"},
                "faces": {"type": "array", "items": {"type": "string"}},
                "era_cues": {"type": "array", "items": {"type": "string"}},
                "genre_cues": {"type": "array", "items": {"type": "string"}},
                "text_language": {"type": "string"},
            },
        },
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["type", "value", "year", "note", "confidence", "evidence",
                             "known_credits"],
                "properties": {
                    "type": {"type": "string", "enum": list(_VISION_ITEM_TYPES)},
                    "value": {"type": "string"},
                    "year": {"type": "string"},
                    "note": {"type": "string"},
                    "confidence": {"type": "number"},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                    # FASTAPI-TEXT2SQL-307. What the model KNOWS of a work, used only to tell it
                    # apart from the works sharing its title and year. Emitted empty for every
                    # type other than movie and serie, as strict mode has no optional field.
                    "known_credits": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["directors", "lead_cast", "original_title",
                                     "original_language"],
                        "properties": {
                            "directors": {"type": "array", "items": {"type": "string"}},
                            "lead_cast": {"type": "array", "items": {"type": "string"}},
                            "original_title": {"type": "string"},
                            "original_language": {"type": "string"},
                        },
                    },
                },
            },
        },
        "about_image": {"type": "boolean"},
        "image_answer": {"type": "string"},
        "authoritative_empty": {"type": "boolean"},
        "justification": {"type": "string"},
        "error": {"type": "string"},
    },
}


def _is_structured_outputs_refusal(exc: Exception) -> bool:
    """True when this failure is the provider refusing the strict schema, and only then.

    The distinction is load-bearing. Flipping `_VISION_STRUCTURED_OUTPUTS_AVAILABLE` on any
    exception would let a rate limit, a timeout or a network blip disable structured outputs
    for the whole life of the process, and nothing would ever turn them back on. A refusal is
    a 400 that names the parameter; everything else is re-raised and surfaces to the caller
    like any other provider failure, which is what keeps a 429 retryable for the client.
    """
    status = getattr(exc, "status_code", None)
    if status is not None and status != 400:
        return False
    text = str(exc).lower()
    return any(marker in text for marker in (
        "response_format", "json_schema", "structured output",
        "unsupported parameter", "unsupported value",
    ))


# FASTAPI-TEXT2SQL-375. The Anthropic route keeps its own structured-outputs switch: a schema
# refusal there (an organisation under customer-managed encryption keys has no structured
# outputs on Fable) must not turn them off for the OpenAI route, and the reverse.
_VISION_ANTHROPIC_STRUCTURED_OUTPUTS_AVAILABLE = True

# The Claude API refuses an image over 10 MB once base64-encoded, and over 8000 px a side
# (platform.claude.com/docs/en/build-with-claude/vision, read 2026-11-10; 5 MB on Bedrock).
# The upload endpoint accepts 25 MB, so the gap is checked here and named, instead of letting
# the provider answer a bare 400.
_ANTHROPIC_IMAGE_MAX_BASE64_BYTES = 10 * 1024 * 1024


def _call_vision_llm_anthropic(*, model_norm: str, system_prompt: str, user_prompt: str,
                               imagebytes: bytes, media_type: str, cache_label: str) -> str:
    """Read one image with a Claude model through the Messages API (FASTAPI-TEXT2SQL-375).

    Same contract as the OpenAI route: one user message (the image block first, then the
    prompt, the order Anthropic recommends), the strict `_VISION_RESPONSE_SCHEMA`, the raw JSON
    text returned to `f_identify_from_image`, which parses and guards it as before.

    - **Structured outputs, not tool use.** Fable 5.2, Opus 5.5 and Sonnet 5.5 answer 400 to a
      forced `tool_choice`, so the schema goes in `output_config.format`. It uses nothing
      Anthropic's strict mode refuses (enums and numbers, no numerical or length constraint).
    - **Effort, not temperature.** `_anthropic_sampling_kwargs` gives the effort of the task
      tier (`vision_identification` is `cheapest`: `low`, the counterpart of gpt-6-astra's
      `reasoning_effort` `low`), and a `temperature` to the 4.x models that still take one.
    - **No server-side fallback**, as in the text tasks: an evaluation row must be scored under
      the model that answered it. A refusal or a cut-off answer raises in `_anthropic_text`.
    - **No cache breakpoint**: the recognition cache (-114) already covers the same-photo case,
      and the prompt alone is below the minimum cacheable prefix of these models.
    """
    global _VISION_ANTHROPIC_STRUCTURED_OUTPUTS_AVAILABLE
    if anthropic_sdk is None:
        raise RuntimeError("anthropic package is not installed")
    stranthropickey = openai_key.provider_key("anthropic", anthropic_api_key)
    if not stranthropickey:
        raise RuntimeError("No Anthropic key on this request (header X-Anthropic-Key); the server key is not used since 2026-12-15")
    image_b64 = base64.standard_b64encode(imagebytes).decode("ascii")
    if len(image_b64) > _ANTHROPIC_IMAGE_MAX_BASE64_BYTES:
        raise RuntimeError(
            f"Image too large for {model_norm}: {len(imagebytes)} bytes, "
            f"{len(image_b64)} once base64-encoded; the Claude API accepts "
            f"{_ANTHROPIC_IMAGE_MAX_BASE64_BYTES} (10 MB) per image. Resize it before sending."
        )

    user_prompt_plain = user_prompt.replace(CACHE_BOUNDARY_MARKER, "")
    messages = [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
        {"type": "text", "text": user_prompt_plain},
    ]}]
    sampling_kwargs = _anthropic_sampling_kwargs(model_norm, 0, cache_label)
    client = anthropic_sdk.Anthropic(api_key=stranthropickey)

    def _send(output_format: Optional[dict]):
        kwargs = dict(sampling_kwargs)
        if output_format is not None:
            kwargs["output_config"] = {**kwargs.get("output_config", {}), "format": output_format}
        message = client.messages.create(
            model=model_norm,
            max_tokens=_CLAUDE_MAX_TOKENS,
            system=system_prompt,
            messages=messages,
            **kwargs,
        )
        _log_anthropic_cache_usage(message, model_norm=model_norm, label=cache_label)
        return _anthropic_text(message, model_norm=model_norm, label=cache_label)

    if _VISION_ANTHROPIC_STRUCTURED_OUTPUTS_AVAILABLE:
        try:
            return _send({"type": "json_schema", "schema": _VISION_RESPONSE_SCHEMA})
        except RuntimeError:
            raise
        except Exception as structured_error:
            if not _is_structured_outputs_refusal(structured_error):
                raise
            _VISION_ANTHROPIC_STRUCTURED_OUTPUTS_AVAILABLE = False
            print(f"[vision] Anthropic structured outputs refused ({structured_error}); falling "
                  "back to the plain-JSON contract on this route for the rest of this process.")
    return _send(None)


def _call_vision_llm_gemini(*, model_norm: str, system_prompt: str, user_prompt: str,
                            imagebytes: bytes, media_type: str, cache_label: str) -> str:
    """Gemini reads the image as an inline Part and answers JSON (2026-12-14).

    Paid with the request's Google key only, like the text tasks. The answer is asked as JSON
    (response_mime_type) but without the strict schema: the caller parses and checks the same
    fields it reads from the OpenAI route, and Google's schema dialect differs from the one
    _VISION_RESPONSE_SCHEMA is written in. Not yet measured on the vision bench.
    """
    if genai is None or genai_types is None:
        raise RuntimeError("google-genai is not installed")
    strgooglekey = openai_key.provider_key("google", google_api_key)
    if not strgooglekey:
        raise RuntimeError(f"No Google key on this request (header {openai_key.PROVIDER_HEADERS['google']}).")
    client = genai.Client(api_key=strgooglekey)
    res = _gemini_generate(client, model_norm=model_norm, api_key=strgooglekey,
                           system_prompt=system_prompt, user_prompt=user_prompt,
                           cache_label=cache_label, temperature=0,
                           image_part=genai_types.Part.from_bytes(data=imagebytes, mime_type=media_type),
                           response_mime_type="application/json")
    if getattr(res, "text", None):
        return res.text
    raise RuntimeError("No text in Google GenAI API response")


# OpenRouter models that refused the strict schema in this process, so they go straight to the
# plain-JSON contract. A set, not one flag as on the OpenAI route: support for structured outputs
# varies per model (and per host behind OpenRouter), and one model's refusal must not take the
# schema away from the others.
_VISION_OPENROUTER_NO_SCHEMA_MODELS: set = set()


def _is_openrouter_schema_refusal(exc: Exception) -> bool:
    """A 400 naming the schema, or OpenRouter's 404 when no host of the model takes it.

    With `require_parameters`, OpenRouter answers 404 "No endpoints found that can handle the
    requested parameters" (openrouter.ai docs, provider routing, read 2026-12-22) instead of
    sending the request to a host that would drop the schema.
    """
    if _is_structured_outputs_refusal(exc):
        return True
    return (getattr(exc, "status_code", None) == 404
            and "no endpoints found" in str(exc).lower())


def _call_vision_llm_openrouter(*, model_norm: str, system_prompt: str, user_prompt: str,
                                imagebytes: bytes, media_type: str, cache_label: str) -> str:
    """Read one image with an OpenRouter model (2026-12-22, open-weight vision models).

    OpenAI's Chat Completions shape: the image as a base64 data URL in an `image_url` block, the
    strict `_VISION_RESPONSE_SCHEMA` in `response_format`. `require_parameters` keeps the request
    off hosts that would ignore the schema; when no host of the model takes it, the model is
    remembered and asked for plain JSON, which `f_identify_from_image` parses and guards as on
    the other routes. No `detail` field: it is OpenAI's own. Not yet measured on the vision bench.
    """
    client = _openrouter_client()
    user_prompt_plain = user_prompt.replace(CACHE_BOUNDARY_MARKER, "")
    data_url = f"data:{media_type};base64,{base64.b64encode(imagebytes).decode('ascii')}"
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": [
            {"type": "text", "text": user_prompt_plain},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]},
    ]
    dictreasoning = _openrouter_reasoning(cache_label)

    def _send(with_schema: bool):
        kwargs = {}
        extra_body = dict(dictreasoning)
        if with_schema:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "vision_identification", "strict": True,
                                "schema": _VISION_RESPONSE_SCHEMA},
            }
            extra_body["provider"] = {"require_parameters": True}
        response = client.chat.completions.create(
            model=model_norm, temperature=0, messages=messages, extra_body=extra_body, **kwargs)
        _log_openai_cache_usage(response, model_norm=model_norm, label=cache_label, provider="openrouter")
        if not response.choices or not response.choices[0].message or not response.choices[0].message.content:
            raise RuntimeError("No content in OpenRouter API response")
        return response.choices[0].message.content

    if model_norm not in _VISION_OPENROUTER_NO_SCHEMA_MODELS:
        try:
            return _send(True)
        except RuntimeError:
            raise
        except Exception as structured_error:
            if not _is_openrouter_schema_refusal(structured_error):
                raise
            _VISION_OPENROUTER_NO_SCHEMA_MODELS.add(model_norm)
            print(f"[vision] OpenRouter {model_norm}: structured outputs refused ({structured_error}); "
                  "plain-JSON contract for this model for the rest of this process.")
    return _send(False)


def _call_vision_llm(*, model: str, system_prompt: str, user_prompt: str,
                     imagebytes: bytes, media_type: str,
                     cache_label: str = "vision_identification") -> str:
    """Call a vision-capable LLM with one image and return its raw text content.

    Deliberately NOT folded into ``_call_chat_llm``: that dispatcher takes a string prompt and
    every provider encodes an image differently, so merging them would put three content
    builders behind one signature for the benefit of one caller.

    **OpenAI, Anthropic and Google, and the error says so for anything else.** `gpt-4o` and the
    GPT-5.x / GPT-6 families read images through `chat.completions` with an `image_url` content
    block; the o-series would need the Responses API and is not wired. `claude-*` models go
    through `_call_vision_llm_anthropic` (FASTAPI-TEXT2SQL-375, written to compare
    claude-fable-5-2 with gpt-6-astra). `gemini-*` models go through `_call_vision_llm_gemini`
    since 2026-12-14, so a visitor with only a Google key can search by image; the vision bench
    on Gemini is still to run. A `<vendor>/<model>` name goes through
    `_call_vision_llm_openrouter` since 2026-12-22 (open-weight models; not benched either).
    """
    global _VISION_STRUCTURED_OUTPUTS_AVAILABLE
    model_norm = str(model).strip()
    if model_norm.startswith("claude-"):
        return _call_vision_llm_anthropic(model_norm=model_norm, system_prompt=system_prompt,
                                          user_prompt=user_prompt, imagebytes=imagebytes,
                                          media_type=media_type, cache_label=cache_label)
    if model_norm.startswith("gemini-"):
        return _call_vision_llm_gemini(model_norm=model_norm, system_prompt=system_prompt,
                                       user_prompt=user_prompt, imagebytes=imagebytes,
                                       media_type=media_type, cache_label=cache_label)
    if _is_openrouter_model(model_norm):
        return _call_vision_llm_openrouter(model_norm=model_norm, system_prompt=system_prompt,
                                           user_prompt=user_prompt, imagebytes=imagebytes,
                                           media_type=media_type, cache_label=cache_label)
    if not (model_norm.startswith("gpt-") or model_norm.startswith("chatgpt-")):
        raise RuntimeError(
            f"Unsupported vision model: {model_norm}. The vision task reads images through the "
            "OpenAI chat.completions route (gpt-4o, gpt-5.x, gpt-6-astra), the Anthropic "
            "Messages API (claude-*), Google's generate_content (gemini-*) and OpenRouter "
            "(<vendor>/<model>, an image-capable model)."
        )
    api_key = openai_key.require()  # FASTAPI-TEXT2SQL-409

    # FASTAPI-TEXT2SQL-304: deliberately NOT given the explicit cache breakpoint of the text tasks.
    # Measured 2026-09-29 on gpt-6-astra with a real film frame: with an image in the message, the
    # explicit breakpoint produced no cache read at all (0 of 4 calls on new questions), while the
    # same static block without the image was read at 2,541 tokens; the implicit cache still reuses
    # an identical request (same image, same question: 4,864 read). Explicit mode would stop that
    # implicit write, and the recognition cache (-114) already covers the same-photo case.
    user_prompt_plain = user_prompt.replace(CACHE_BOUNDARY_MARKER, "")
    data_url = f"data:{media_type};base64,{base64.b64encode(imagebytes).decode('ascii')}"
    client = openai.OpenAI(api_key=api_key)
    sampling_kwargs = _openai_sampling_kwargs(model_norm, 0, cache_label)
    sampling_kwargs.update(_openai_cache_routing_kwargs(cache_label))
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": [
            {"type": "text", "text": user_prompt_plain},
            {"type": "image_url", "image_url": {"url": data_url, "detail": VISION_IMAGE_DETAIL}},
        ]},
    ]

    # Speed of the picture task (2026-11-15), same rules as the text tasks (FASTAPI-TEXT2SQL-347,
    # -410): Ultrafast on the Responses API for gpt-6-astra / gpt-6.1-sol, else or on a refusal
    # Fast on chat.completions; nothing asked, nothing sent.
    if _uses_openai_ultrafast(model_norm, cache_label):
        ultrafast_kwargs = dict(_as_responses_api_kwargs(sampling_kwargs))
        if _VISION_STRUCTURED_OUTPUTS_AVAILABLE:
            ultrafast_kwargs["text"] = {"format": {"type": "json_schema", "name": "vision_identification",
                                                   "strict": True, "schema": _VISION_RESPONSE_SCHEMA}}
        try:
            response = client.responses.create(
                model=model_norm,
                input=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": [
                        {"type": "input_text", "text": user_prompt_plain},
                        {"type": "input_image", "image_url": data_url, "detail": VISION_IMAGE_DETAIL},
                    ]},
                ],
                service_tier="ultrafast",
                **ultrafast_kwargs,
            )
            _record_service_tier(cache_label, model_norm, response)
            _log_openai_cache_usage(response, model_norm=model_norm, label=cache_label)
            out_text = getattr(response, "output_text", None)
            if out_text:
                return out_text
            raise RuntimeError("No output_text in OpenAI Ultrafast response")
        except openai.BadRequestError as ultrafast_error:
            print(f"[ultrafast] {cache_label} {model_norm}: refused ({ultrafast_error}); "
                  "falling back to Fast.")
    if _uses_openai_fast(model_norm, cache_label):
        sampling_kwargs["service_tier"] = "fast"

    if _VISION_STRUCTURED_OUTPUTS_AVAILABLE:
        try:
            response = client.chat.completions.create(
                model=model_norm,
                messages=messages,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "vision_identification",
                        "strict": True,
                        "schema": _VISION_RESPONSE_SCHEMA,
                    },
                },
                **sampling_kwargs,
            )
            if sampling_kwargs.get("service_tier"):
                _record_service_tier(cache_label, model_norm, response)
            _log_openai_cache_usage(response, model_norm=model_norm, label=cache_label)
            if (response.choices and response.choices[0].message
                    and response.choices[0].message.content):
                return response.choices[0].message.content
            raise RuntimeError("No content in OpenAI API response")
        except RuntimeError:
            raise
        except Exception as structured_error:
            if not _is_structured_outputs_refusal(structured_error):
                raise
            _VISION_STRUCTURED_OUTPUTS_AVAILABLE = False
            print(f"[vision] Structured outputs refused ({structured_error}); falling back to "
                  "the plain-JSON contract for the rest of this process.")

    response = client.chat.completions.create(
        model=model_norm,
        messages=messages,
        **sampling_kwargs,
    )
    if sampling_kwargs.get("service_tier"):
        _record_service_tier(cache_label, model_norm, response)
    _log_openai_cache_usage(response, model_norm=model_norm, label=cache_label)
    if not response.choices or not response.choices[0].message or not response.choices[0].message.content:
        raise RuntimeError("No content in OpenAI API response")
    return response.choices[0].message.content


def f_identify_from_image(imagebytes: bytes, media_type: str, user_question: str = "",
                          strvisionmodel: str = "default", ui_language: str = "en"):
    """Read an image and return what it points at, in the ``items[]`` contract.

    Args:
        imagebytes: The deposited image, read back from ``uploads/vision/``.
        media_type: Its media type, decided by the magic number at deposit time.
        user_question: What the user asked alongside the photo, "" when the photo is alone.
            It is passed to the model for ONE purpose, deciding ``about_image`` and answering
            it; the identification itself does not depend on it, which is what makes the
            recognition cache sound.
        strvisionmodel: Model override; "default" resolves to ``strvisionmodeldefault``.
        ui_language: Language of ``image_answer``, the only user-facing string here.

    Returns:
        dict: the parsed contract (``hints``, ``items``, ``about_image``, ``image_answer``,
        ``authoritative_empty``, ``justification``), or ``{"error": ...}``. Never raises:
        a vision failure degrades to a turn the user can retype, not to a 500.
    """
    model_to_use = _normalize_llm_model(strvisionmodel, strvisionmodeldefault)
    print("Vision identification LLM model:", model_to_use)

    try:
        question_for_prompt = str(user_question or "").strip()
        if question_for_prompt == "":
            question_for_prompt = "(none: the user sent the photo alone, with no question)"
        formatted_prompt = vision_identification_prompt_template.replace(
            "{user_question}", question_for_prompt)
        formatted_prompt = formatted_prompt.replace("{ui_language}", ui_language or "en")

        json_content = _call_vision_llm(
            model=model_to_use,
            system_prompt=("You are a film and television image reader. Respond only with the "
                           "JSON content, no explanations."),
            user_prompt=formatted_prompt,
            imagebytes=imagebytes,
            media_type=media_type,
        ).strip()
    except Exception as e:
        print(f"Error in vision identification: {str(e)}")
        return {"error": f"Vision identification failed: {str(e)}"}

    if json_content.startswith("```json"):
        json_content = json_content[7:].strip()
    if json_content.startswith("```"):
        json_content = json_content[3:].strip()
    if json_content.endswith("```"):
        json_content = json_content[:-3].strip()

    cleaned_content = json_content.strip()
    if not cleaned_content.startswith('{') or not cleaned_content.endswith('}'):
        return {"error": "Incomplete JSON response from the vision model",
                "raw_content": json_content}

    try:
        parsed = json.loads(cleaned_content)
    except json.JSONDecodeError as json_error:
        print(f"JSON parsing error in vision identification: {str(json_error)}")
        return {"error": f"JSON parsing failed: {str(json_error)}", "raw_content": json_content}

    ok, guard_error = json_guardrails.validate_llm_json(parsed, "vision_identification")
    if not ok:
        print(f"JSON guardrail failed in vision identification: {guard_error}")
        return {"error": f"JSON guardrail: {guard_error}", "raw_content": json_content}
    return parsed
