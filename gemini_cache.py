"""Gemini explicit context cache for the static prefix of each prompt (PROVIDER-INDEP-004).

Why it exists. On 2026-12-15 a Gemini-only campaign on gemini-3.8-flash read 0 tokens from
Google's implicit cache on all 6 text2sql calls (about 60,000 prompt tokens each) and 15 % on
entity extraction: $0.051 of the $0.064 per question went to re-reading the same SQL prompt.
Implicit caching is best effort; an explicit cache is a resource we create once and name on
every call, so the hit is certain.

How it works. Every prompt file splits at <!--CACHE_BOUNDARY-->: what comes before is the same
for every question. For a Gemini 3 model, that prefix and the system prompt are stored once with
`client.caches.create`, then each call sends only the part after the boundary with
`cached_content=<name>`. Cached tokens are billed at a tenth of the input price, plus a storage
fee per million tokens per hour.

What it does not cover, from Google's caching page read 2026-12-15:
- Gemini 4 models (carbon, neon, hydrogen) have no explicit caching, implicit only. They keep
  the plain call, prefix first, which is what implicit caching needs.
- A prefix under 4,096 tokens cannot be cached (Google's floor for Gemini 3 and 4). The
  result_entity prompt (about 1,500 tokens) and the vision prefix (about 3,700 before the
  system prompt) sit at or under it. A creation Google refuses is not retried for an hour.

Scope. A cache belongs to the Google project of the key that created it, and the visitor pays
for it, so the registry is keyed by a hash of the key (never the key itself), the model and a
hash of the cached text. Each cache lives GEMINI_CACHE_TTL_SECONDS (default 900 s) and is
extended by another TTL once half of it has passed, so a steady campaign keeps one cache alive
while a visitor who asks one question pays at most one TTL of storage. A prompt file edited by
the hot reload hashes differently and gets a new cache; the old one expires on its own.
"""

import hashlib
import os
import threading
import time
from typing import Optional

GEMINI_EXPLICIT_CACHE = os.getenv("GEMINI_EXPLICIT_CACHE", "on").strip().lower() not in (
    "off", "0", "false", "no")
TTL_SECONDS = max(300, int(os.getenv("GEMINI_CACHE_TTL_SECONDS", "900") or 900))
MIN_TOKENS = 4096
# A text cache is estimated at 4 characters per token before creation; Google counts exactly
# and refuses a cache under MIN_TOKENS, which then marks the key as failed for _RETRY_AFTER.
_CHARS_PER_TOKEN = 4
_RETRY_AFTER = 3600
_TRANSIENT_RETRY_AFTER = 120
_PRUNE_EVERY = 600
# google-genai 3.9 talks to the Gemini API on v1 by default, and v1 has no cachedContents: every
# creation came back "404 Not Found" with an empty message, and v1 generateContent refuses the
# cachedContent field (400 "Unknown name"). Both work on v1beta (measured 2026-12-15 on
# gemini-3.8-flash: 16,901 of 16,908 prompt tokens read from the cache). The caller builds the
# client for the cache path with this version: creation, extension and the cached call.
API_VERSION = "v1beta"

# _guard covers every read and write of _registry and _failed (short sections, no network).
# Creation is serialized per key by a fixed pool of striped locks: a pool never shrinks, so no
# thread can be left holding a lock another thread has already replaced (review of #60), and
# the memory stays bounded however many visitor keys come.
_registry: dict = {}
_failed: dict = {}
_failed_reason: dict = {}  # key -> Google's refusal, repeated in the event of the paused calls
_guard = threading.Lock()
_stripes = [threading.Lock() for _ in range(64)]
_last_prune = [0.0]


def supports(model: str) -> bool:
    """Explicit caching exists on the Gemini 3 line only (Gemini 4: implicit only)."""
    return str(model or "").startswith("gemini-3")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _key(api_key: str, model: str, system_prompt: str, static_prefix: str) -> str:
    return f"{_sha(api_key)}|{model}|{_sha(system_prompt + chr(0) + static_prefix)}"


def _lock_for(key: str) -> threading.Lock:
    return _stripes[int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % len(_stripes)]


def _prune(now: float) -> None:
    """Drop expired caches and elapsed refusals, at most every _PRUNE_EVERY seconds."""
    with _guard:
        if now - _last_prune[0] < _PRUNE_EVERY:
            return
        _last_prune[0] = now
        for k in [k for k, v in _registry.items() if v["expires"] <= now]:
            del _registry[k]
        for k in [k for k, until in _failed.items() if until <= now]:
            del _failed[k]
            _failed_reason.pop(k, None)


def _is_failed(key: str, now: float) -> bool:
    with _guard:
        return _failed.get(key, 0) > now


def _paused_event(key: str, now: float) -> str:
    """The event of a call sent plain because its key is paused: says why, in the request log."""
    with _guard:
        until = _failed.get(key, now)
        reason = _failed_reason.get(key, "")
    return (f"paused {int(until - now)} s more after: {reason}" if reason
            else f"paused {int(until - now)} s more")


def _is_transient(err: Exception) -> bool:
    """A server error, a network error or a rate limit (429): worth a retry in two minutes."""
    code = getattr(err, "code", None) or getattr(err, "status_code", None)
    try:
        if code is not None and (int(code) >= 500 or int(code) == 429):
            return True
    except (TypeError, ValueError):
        pass
    text = f"{type(err).__name__} {err}"
    return any(s in text for s in ("Connection", "Timeout", "ServerError", "Unavailable",
                                   "RESOURCE_EXHAUSTED", "429"))


def get(client, genai_types, *, model: str, api_key: str, system_prompt: str,
        static_prefix: str, label: str) -> tuple:
    """Return (cache name or None, accounting dict).

    The accounting dict carries what the caller adds to the task's usage:
    `write_tokens` (tokens stored by a creation, billed at the input rate as Google bills
    the creation request; to be checked against the first invoice) and
    `storage_token_hours` (tokens x hours of storage bought by a creation or an extension).
    """
    acct = {"write_tokens": 0, "storage_token_hours": 0.0, "event": ""}
    if not GEMINI_EXPLICIT_CACHE or not supports(model) or not api_key or not static_prefix:
        return None, acct
    if (len(system_prompt) + len(static_prefix)) // _CHARS_PER_TOKEN < MIN_TOKENS:
        return None, acct
    key = _key(api_key, model, system_prompt, static_prefix)
    now = time.time()
    _prune(now)
    if _is_failed(key, now):
        acct["event"] = _paused_event(key, now)
        return None, acct
    with _lock_for(key):
        now = time.time()
        # Checked again: the threads queued behind a refused creation must not each retry it.
        if _is_failed(key, now):
            acct["event"] = _paused_event(key, now)
            return None, acct
        with _guard:
            entry = _registry.get(key)
        if entry and entry["expires"] - now > 60:
            if entry["expires"] - now < TTL_SECONDS / 2:
                try:
                    client.caches.update(
                        name=entry["name"],
                        config=genai_types.UpdateCachedContentConfig(ttl=f"{TTL_SECONDS}s"))
                    new_expires = now + TTL_SECONDS
                    acct["storage_token_hours"] = entry["tokens"] * (new_expires - entry["expires"]) / 3600
                    entry["expires"] = new_expires
                    acct["event"] = "extended"
                except Exception as err:
                    print(f"[gemini-cache][{label}] extending {entry['name']} failed "
                          f"({type(err).__name__}: {err}); creating a new one.")
                    with _guard:
                        _registry.pop(key, None)
                    entry = None
            if entry:
                acct["event"] = acct["event"] or "hit"
                return entry["name"], acct
        try:
            cache = client.caches.create(
                model=model,
                config=genai_types.CreateCachedContentConfig(
                    system_instruction=system_prompt,
                    contents=[genai_types.Content(role="user",
                                                  parts=[genai_types.Part(text=static_prefix)])],
                    ttl=f"{TTL_SECONDS}s",
                    display_name=f"t2s-{label}"[:120],
                ),
            )
        except Exception as err:
            strreason = f"{type(err).__name__}: {err}"[:300]
            with _guard:
                _failed[key] = now + (_TRANSIENT_RETRY_AFTER if _is_transient(err) else _RETRY_AFTER)
                _failed_reason[key] = f"creation refused ({strreason})"
            print(f"[gemini-cache][{label}] creation refused on {model} "
                  f"({strreason}); plain calls for now.")
            # In the request's JSON log too, not only in the container output: on 2026-12-15 a
            # whole campaign ran without a cache and its logs said nothing of the refusal.
            acct["event"] = f"creation refused ({strreason}), plain calls for now"
            return None, acct
        usage = getattr(cache, "usage_metadata", None)
        tokens = int(getattr(usage, "total_token_count", 0) or 0) or (
            (len(system_prompt) + len(static_prefix)) // _CHARS_PER_TOKEN)
        with _guard:
            _registry[key] = {"name": cache.name, "expires": now + TTL_SECONDS, "tokens": tokens}
        acct.update(write_tokens=tokens, storage_token_hours=tokens * TTL_SECONDS / 3600,
                    event="created")
        print(f"[gemini-cache][{label}] created {cache.name} on {model}: {tokens} tokens, "
              f"TTL {TTL_SECONDS} s.")
    return cache.name, acct


def forget(name: Optional[str]) -> None:
    """Drop a cache a call was refused on, and pause its key for two minutes.

    The pause matters: a cache refused for a reason that is not an expiry would otherwise be
    recreated, written and stored for nothing, on every request (review of #60). An expired
    cache costs two minutes of plain calls, then is recreated."""
    if not name:
        return
    now = time.time()
    with _guard:
        for k in [k for k, v in _registry.items() if v["name"] == name]:
            del _registry[k]
            _failed[k] = now + _TRANSIENT_RETRY_AFTER
            _failed_reason[k] = "a call was refused on the cache"
