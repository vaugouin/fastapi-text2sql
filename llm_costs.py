"""What one request cost in provider fees, in US dollars (FASTAPI-TEXT2SQL-337).

The response already reported the tokens of every LLM task (`llm_usage`, FASTAPI-TEXT2SQL-296),
but turning tokens into money was left to whoever read them, with a price table copied into
each analysis script. This module is that table, kept once, and the arithmetic that goes with
it, so that every response, every log file and every campaign carries its own cost.

The figure is a list-price ESTIMATE, not an invoice line: the bill stays the reference, and
the evaluator's campaigns are what check the two agree (Sol within 1.4 % on 2026-10-03, Opus
within 0.6 % on 2026-10-10). Three rules:

- **Unknown is not zero.** A model missing from PRICES gets `cost_usd: None` on its task and
  is named in `unpriced_models`; the request total then covers the priced tasks only, and says
  so. A guessed price would be worse than a hole, because nothing downstream would show it.
- **Flex is half price, and only when every call of the task was served Flex.** A task whose
  calls mixed tiers (`service_tier` = "flex,default") is priced at the standard tier: the
  accumulator sums the calls, so the split is lost, and the higher figure is the safe one.
- **Change a price here, with its source and date.** A restart applies it; nothing is cached.
"""
from datetime import date
from typing import Optional

# US dollars per MILLION tokens, standard tier, prompts under 272K tokens (all of ours: the
# largest, text2sql on Opus, is about 55K). Keys are matched on the model name as the pipeline
# normalizes it, longest prefix first, so "gpt-6.1-sol" never falls into "gpt-6-sol"'s row.
# Sources, checked 2026-10-21: openai.com/api/pricing as reported by morphllm.com and
# aipricing.guru (GPT-6 family, cache-write rates included), developers.openai.com model page
# (text-embedding-3-large), Anthropic's pricing page (Opus 5.5, 5-minute cache write). The
# gpt-6-sol cached rate ($0.20) was confirmed by the 2026-10-03 invoice to 1.4 %.
# gpt-6.1-terra (released 2026-10-26), added 2026-10-28 so a campaign on it is priced live:
# input, cached and output from OpenAI's launch page as quoted by eesel.ai and datacamp.com;
# cache write is the 30-minute retention rate ($2.50 for 12 hours), eesel.ai only.
PRICES = {
    # GPT-6.2 (released 2026-11-17), from OpenAI's launch page read 2026-11-17
    # (openai.com/index/introducing-gpt-6-2-astra-sol): Astra $8 input, $0.40 cached, $40 output;
    # Sol keeps gpt-6.1-sol's $2 / $0.10 / $10. Cache write is not on that page: 1.25 x input,
    # the rate of every other GPT-6 row, to be checked against the invoice.
    "gpt-6.2-astra": {"input": 8.00, "cached": 0.40, "cache_write": 10.00, "output": 40.00},
    "gpt-6.2-sol": {"input": 2.00, "cached": 0.10, "cache_write": 2.50, "output": 10.00},
    "gpt-6.1-terra": {"input": 1.00, "cached": 0.05, "cache_write": 1.25, "output": 5.00},
    "gpt-6.1-sol": {"input": 2.00, "cached": 0.10, "cache_write": 2.50, "output": 10.00},
    "gpt-6-sol": {"input": 2.00, "cached": 0.20, "cache_write": 2.50, "output": 10.00},
    "gpt-6-luna": {"input": 0.10, "cached": 0.01, "cache_write": 0.125, "output": 0.50},
    "gpt-6-astra": {"input": 10.00, "cached": 1.00, "cache_write": 12.50, "output": 50.00},
    "gpt-4o-mini": {"input": 0.15, "cached": 0.075, "cache_write": 0.15, "output": 0.60},
    "gpt-4o": {"input": 2.50, "cached": 1.25, "cache_write": 2.50, "output": 10.00},
    "claude-opus-5-5": {"input": 4.00, "cached": 0.20, "cache_write": 5.00, "output": 20.00},
    # 2026-12-22, platform.claude.com/docs/en/models/opus-5-6/overview and sonnet-5-6/overview
    # (both released 2026-12-21): same rates as Opus 5.5 and Sonnet 5.5, 5-minute cache write at
    # 1.25 x input, cache read at 0.05 x input.
    "claude-opus-5-6": {"input": 4.00, "cached": 0.20, "cache_write": 5.00, "output": 20.00},
    "claude-sonnet-5-6": {"input": 2.00, "cached": 0.10, "cache_write": 2.50, "output": 10.00},
    # FASTAPI-TEXT2SQL-375, 2026-11-10: platform.claude.com/docs/en/models/fable-5-2/overview
    # ($8 input, $40 output, 5-minute cache write $10, cache read $0.20).
    "claude-fable-5-2": {"input": 8.00, "cached": 0.20, "cache_write": 10.00, "output": 40.00},
    # 2026-12-11, platform.claude.com/docs/en/about-claude/pricing, so an all-Claude campaign is
    # priced live (before this, Sonnet and Haiku tasks came back unpriced). Sonnet 5.5: cache read
    # at 0.05 x input. Haiku 5.5: the rates of prompts up to 100,000 tokens; above that Anthropic
    # bills $0.50 / $0.05 / $0.625 / $2.50, which none of our prompts reaches (largest about 55K).
    "claude-sonnet-5-5": {"input": 2.00, "cached": 0.10, "cache_write": 2.50, "output": 10.00},
    "claude-haiku-5-5": {"input": 0.10, "cached": 0.01, "cache_write": 0.125, "output": 0.50},
    "text-embedding-3-large": {"input": 0.13, "cached": 0.13, "cache_write": 0.13, "output": 0.0},
    # Gemini, 2026-12-14, Google's pricing page (ai.google.dev, now served from
    # aistudio.google.com/docs/pricing), paid tier, standard, prompts up to 200K tokens. Gemini's
    # caching is implicit and bills no write, so cache_write is the input rate. The 3.8 and 3.6
    # Flash rows carry introductory rates until 2026-12-31; "until"/"after" switch them by date.
    # The 3.5 and 3.1 Flash-Lite, 3.1 Pro and embedding figures came from a summary of the page,
    # not a verbatim read: to be checked against the first Google invoice.
    "gemini-4-carbon": {"input": 4.00, "cached": 0.20, "cache_write": 4.00, "output": 20.00},
    "gemini-4-neon": {"input": 3.00, "cached": 0.15, "cache_write": 3.00, "output": 15.00},
    "gemini-4-hydrogen": {"input": 1.50, "cached": 0.075, "cache_write": 1.50, "output": 7.50},
    # storage_hour: explicit cache storage, $ per million tokens per hour (gemini_cache.py,
    # Gemini 3 only). 3.8 and 3.6 Flash read verbatim 2026-12-15; 3.1 Pro and Flash-Lite from
    # the same summary as above.
    "gemini-3.1-pro-preview": {"input": 2.00, "cached": 0.20, "cache_write": 2.00, "output": 12.00,
                               "storage_hour": 4.50},
    "gemini-3.8-flash": {"input": 0.75, "cached": 0.075, "cache_write": 0.75, "output": 3.75,
                         "storage_hour": 0.50, "until": "2026-12-31",
                         "after": {"input": 1.50, "cached": 0.15, "cache_write": 1.50, "output": 7.50,
                                   "storage_hour": 1.00}},
    "gemini-3.6-flash": {"input": 0.75, "cached": 0.075, "cache_write": 0.75, "output": 3.75,
                         "storage_hour": 0.50, "until": "2026-12-31",
                         "after": {"input": 1.50, "cached": 0.15, "cache_write": 1.50, "output": 7.50,
                                   "storage_hour": 1.00}},
    "gemini-3.5-flash-lite": {"input": 0.30, "cached": 0.03, "cache_write": 0.30, "output": 2.50,
                              "storage_hour": 1.00},
    "gemini-3.1-flash-lite": {"input": 0.25, "cached": 0.025, "cache_write": 0.25, "output": 1.50,
                              "storage_hour": 1.00},
    "gemini-embedding-2": {"input": 0.20, "cached": 0.20, "cache_write": 0.20, "output": 0.0},
    # OpenRouter, 2026-12-23, openrouter.ai/api/v1/models/<name>/endpoints. OpenRouter bills the
    # rate of the host that served the call, and hosts differ widely: $0.02 to $0.90 input for this
    # DeepSeek, $0.30 to $5 for this Kimi. The row is the standard rate of the model's own vendor
    # (hosts "DeepSeek" and "Moonshot AI"), so the figure is indicative and the OpenRouter activity
    # page is the bill. DeepSeek doubles its rates on weekdays 01:00-04:00 and 06:00-10:00 UTC, not
    # modelled here. Neither vendor lists a cache-write rate: it is the input rate.
    "deepseek/deepseek-v4.1-flash-1214": {"input": 0.15, "cached": 0.003, "cache_write": 0.15, "output": 0.60},
    "moonshotai/kimi-k3.1-pro": {"input": 2.00, "cached": 0.20, "cache_write": 2.00, "output": 10.00},
}

# Anthropic 1-hour cache write: 2 x the input rate on every Claude model (the `cache_write`
# column is the 5-minute rate, 1.25 x). Anthropic's pricing page, read 2026-12-11.
CACHE_WRITE_1H_FACTOR = 2.0

# OpenAI Flex processing bills at Batch API rates: half the standard price on the GPT-6 line.
FLEX_FACTOR = 0.5
# OpenAI Fast mode (FASTAPI-TEXT2SQL-347): about twice the standard price, from aggregators only
# (2026-10-28); OpenAI's own figure is to be checked against the invoice. A task with any call
# served Fast is priced at the Fast rate: the higher figure is the safe one.
FAST_FACTOR = 2.0
# FASTAPI-TEXT2SQL-410. Ultrafast: six times the standard rates on input and output, from the
# developers.openai.com pricing table read 2026-11-15 (gpt-6.1-sol $12 / $60 against $2 / $10,
# gpt-6-astra $60 / $300 against $10 / $50). Applied to the cached and cache-write rates too,
# which that table does not list separately for Ultrafast: the higher figure is the safe one.
ULTRAFAST_FACTOR = 6.0

# Names that would fall into a priced row by prefix but are billed differently and at a price we
# do not know: the Decisions API (FASTAPI-TEXT2SQL-310) is not a Luna chat call.
_UNPRICED_MODELS = ("gpt-6-luna-decisions",)

# The server, in euros excluding VAT (FASTAPI-TEXT2SQL-338). OVH VPS Elite 8-32-640
# (vps-adacb908.vps.ovh.net, 8 vCores, 32 GB, 640 GB), 93.50 € a month on the October 2026
# invoice, committed until 2028-06-01. A fixed cost: a call adds nothing to the bill until the
# server saturates, so a call's share is an ALLOCATION of a cost already paid, by the CPU
# seconds it occupied, priced at the capacity of an average month.
VPS_EUR_PER_MONTH = 93.50
VPS_VCORES = 8
EUR_PER_CPU_SECOND = VPS_EUR_PER_MONTH / (VPS_VCORES * 30.4375 * 86_400)

_PRICE_KEYS = sorted(PRICES, key=len, reverse=True)


def price_for(model: str) -> Optional[dict]:
    """Return the price row of `model` ($ per million tokens), None when it is not listed."""
    name = str(model or "").strip().lower()
    if name in _UNPRICED_MODELS:
        return None
    for key in _PRICE_KEYS:
        if name.startswith(key):
            row = PRICES[key]
            if row.get("until") and date.today().isoformat() > row["until"]:
                return row["after"]
            return row
    return None


# What one question costs per task, as Settings shows it next to each model (GET /models,
# 2026-12-15). Measured on the 5,913 most recent requests of pv7's logs that carried llm_usage
# (2026-12-15, mostly gpt-6-sol / gpt-6-luna / gpt-6.2-sol): median tokens per call, calls per
# question, and the share of questions where the task runs at all ("fires"). The prompts are the
# same whatever the model, so the prompt size is the task's; the output is the task's median too,
# except where a provider was measured apart (Gemini thinks aloud: 1,612 output tokens on
# text2sql and 284 on extraction, 20 requests each, before its explicit cache existed). Claude is
# not measured yet: it takes the task's figures. Every cached prefix is assumed warm (95 % of the
# prompt read from cache): a visitor's first question writes the cache and costs more.
# vision fires only with a photo: its figure is per photo, not per question.
TASK_PROFILES = {
    "entity_extraction": {"prompt": 13445, "output": 42, "calls": 1.14, "fires": 0.996,
                          "output_by_provider": {"google": 284}},
    "text2sql": {"prompt": 40726, "output": 336, "calls": 1.11, "fires": 0.911,
                 "output_by_provider": {"google": 1612}},
    "complex": {"prompt": 3855, "output": 170, "calls": 1.08, "fires": 0.217},
    "result_entity": {"prompt": 1276, "output": 52, "calls": 1.07, "fires": 0.911},
    "vision": {"prompt": 4810, "output": 350, "calls": 1.0, "fires": 1.0, "cached_share": 0.0,
               "per": "photo"},
}
CACHED_SHARE_ASSUMED = 0.95
# Embeddings: the query texts of one question, a few dozen tokens across its searches; priced at
# 50 tokens per question, which stays far below a hundredth of a cent with either model.
EMBEDDING_TOKENS_PER_QUESTION = 50


def _provider_of(model: str) -> str:
    name = str(model or "").lower()
    if name.startswith("gemini-") or name.startswith("gemma-4-"):
        return "google"
    if name.startswith("claude-"):
        return "anthropic"
    return "openai"


def estimate_usd(task: str, model: str) -> Optional[float]:
    """Expected dollars per question (per photo for vision) of one task on one model, None when
    the model has no price. A list-price estimate from TASK_PROFILES, never a bill."""
    row = price_for(model)
    if row is None:
        return None
    if task == "embeddings":
        return EMBEDDING_TOKENS_PER_QUESTION * row["input"] / 1e6
    profile = TASK_PROFILES.get(task)
    if profile is None:
        return None
    cached_share = profile.get("cached_share", CACHED_SHARE_ASSUMED)
    prompt = profile["prompt"]
    output = profile.get("output_by_provider", {}).get(_provider_of(model), profile["output"])
    per_call = (prompt * (1 - cached_share) * row["input"] + prompt * cached_share * row["cached"]
                + output * row["output"]) / 1e6
    return per_call * profile["calls"] * profile["fires"]


def task_cost_usd(entry: dict) -> Optional[float]:
    """Cost in dollars of one `llm_usage` entry, None when its model has no price.

    The entry follows OpenAI's convention, which the Anthropic and Gemini loggers also fill:
    prompt_tokens INCLUDES cached_tokens and cache_write_tokens, completion_tokens INCLUDES
    reasoning_tokens (billed at the output rate). An entry served by two models (the Gemini
    fallback chain, "a,b") cannot be split and is left unpriced.
    """
    model = str(entry.get("model") or "")
    if "," in model:
        return None
    price = price_for(model)
    if price is None:
        return None
    prompt = int(entry.get("prompt_tokens") or 0)
    cached = int(entry.get("cached_tokens") or 0)
    write = int(entry.get("cache_write_tokens") or 0)
    write_1h = min(int(entry.get("cache_write_1h_tokens") or 0), write)
    output = int(entry.get("completion_tokens") or 0)
    uncached = max(prompt - cached - write, 0)
    cost = (uncached * price["input"] + cached * price["cached"]
            + (write - write_1h) * price["cache_write"]
            + write_1h * price["input"] * CACHE_WRITE_1H_FACTOR
            + output * price["output"]) / 1_000_000
    # Gemini explicit cache storage bought by this request (gemini_cache.py): token-hours.
    cost += float(entry.get("cache_storage_token_hours") or 0) * price.get("storage_hour", 0) / 1_000_000
    tiers = str(entry.get("service_tier") or "")
    if "ultrafast" in tiers.split(","):
        cost *= ULTRAFAST_FACTOR
    elif "fast" in tiers.split(","):
        cost *= FAST_FACTOR
    elif tiers == "flex":
        cost *= FLEX_FACTOR
    return cost


def server_cost_eur(cpu_time, sql_time=0.0, chroma_time=0.0) -> Optional[float]:
    """The server's share of a request in euros: its CPU seconds at EUR_PER_CPU_SECOND.

    cpu_time is the API process; sql_time and chroma_time stand in for MariaDB and ChromaDB,
    which run in other containers and whose own CPU the API cannot read (an upper bound: see
    logs.server_usage). None when the request clock did not run.
    """
    if not isinstance(cpu_time, (int, float)):
        return None
    return (cpu_time + (sql_time or 0.0) + (chroma_time or 0.0)) * EUR_PER_CPU_SECOND


def request_cost(llm_usage: Optional[dict], embedding_usage: Optional[dict]) -> Optional[dict]:
    """Price a request: cost_usd added to each task entry, and the request summary.

    Returns None when nothing was called (a cache hit costs no tokens: its summary would be
    all zeros and would be read as "measured free" in places where None means "no call").
    The summary is {"total_usd", "llm_usd", "embeddings_usd", "unpriced_models"}.
    Mutates the entries of `llm_usage` (a snapshot copy) by adding their "cost_usd".
    """
    if not llm_usage and not embedding_usage:
        return None
    unpriced = []
    llm_total = 0.0
    for entry in (llm_usage or {}).values():
        cost = task_cost_usd(entry)
        entry["cost_usd"] = cost
        if cost is None:
            unpriced.append(str(entry.get("model")))
        else:
            llm_total += cost
    embeddings_total = 0.0
    if embedding_usage:
        # 2026-12-14: priced per model when the accumulator kept them apart (by_model), so a
        # request that embedded with Gemini and OpenAI is priced, not left blank as "a,b".
        # An accumulator holding only failures (no call made) has no model and nothing to price.
        arrentries = (list((embedding_usage.get("by_model") or {}).values())
                      or ([embedding_usage] if embedding_usage.get("model") else []))
        boolallpriced = True
        for entry in arrentries:
            cost = task_cost_usd(entry)
            entry["cost_usd"] = cost
            if cost is None:
                boolallpriced = False
                unpriced.append(str(entry.get("model")))
            else:
                embeddings_total += cost
        # The total covers the priced models only, like the request total; None says a hole.
        embedding_usage["cost_usd"] = embeddings_total if boolallpriced else None
    return {
        "total_usd": llm_total + embeddings_total,
        "llm_usd": llm_total,
        "embeddings_usd": embeddings_total,
        "unpriced_models": sorted(set(unpriced)),
    }
