"""The OpenAI key of the current request (bring your own key).

The API holds no OpenAI key of its own: every client sends one in the ``X-OpenAI-Key``
header, and every OpenAI call made for that request (chat, Responses, vision, the
``decisions`` classifier and the ChromaDB query embeddings) is paid with it. A visitor of
the public voice-agent demo therefore pays for their own questions.

The key lives in a ContextVar, never in a module global: a global swapped per request
would let two concurrent requests pay for each other. ``asyncio.to_thread`` and
``asyncio.create_task`` copy the context, so the worker threads of one request see that
request's key and no other. Same lifecycle as the per-request buffers of ``text2sql.py``
and ``feedback.py``: set by the outer pass of ``/search/text2sql``, inherited by the
entity identification retry's inner pass.

The key is never logged, never stored, never echoed: use ``fingerprint()`` when a trace
needs to tell two keys apart.
"""

import contextvars
import hashlib
import re

HEADER_NAME = "X-OpenAI-Key"

_request_key: "contextvars.ContextVar[str]" = contextvars.ContextVar("openai_request_key", default="")

# OpenAI keys are printable ASCII without spaces (sk-..., sk-proj-..., sk-svcacct-...).
# Anything else is refused before it reaches an HTTP header of ours or theirs.
_KEY_PATTERN = re.compile(r"^[A-Za-z0-9_\-]{20,512}$")


class OpenAIKeyMissing(RuntimeError):
    """Raised by require() when the request carries no OpenAI key."""


def is_well_formed(key: str) -> bool:
    """True when the string can be an OpenAI key (shape only, not validity)."""
    return bool(key) and bool(_KEY_PATTERN.match(key))


def set_request_key(key) -> None:
    """Store the key of the current request; an empty or malformed value stores nothing."""
    strkey = key.strip() if isinstance(key, str) else ""
    _request_key.set(strkey if is_well_formed(strkey) else "")


def current() -> str:
    """The key of the current request, or "" when it carries none."""
    return _request_key.get()


def require() -> str:
    """The key of the current request; raises OpenAIKeyMissing when there is none."""
    strkey = _request_key.get()
    if not strkey:
        raise OpenAIKeyMissing(f"No OpenAI key on this request (header {HEADER_NAME}).")
    return strkey


# The other providers (2026-11-15). A client may send its own key in these headers, and that request
# is then paid with it: the evaluator does, so a campaign on a Claude model bills the evaluator's
# account. Google (since 2026-12-14), Anthropic and OpenRouter (since 2026-12-15) are request only,
# see REQUEST_ONLY_PROVIDERS. Same ContextVar rule as the OpenAI key; a malformed value counts as none.
PROVIDER_HEADERS = {
    "anthropic": "X-Anthropic-Key",
    "google": "X-Google-Key",
    "openrouter": "X-OpenRouter-Key",
}
_provider_keys: "contextvars.ContextVar[dict]" = contextvars.ContextVar("provider_request_keys", default={})


def set_provider_keys(keys) -> None:
    """Store the other providers' keys of the current request: {provider: key}, malformed dropped."""
    clean = {}
    for provider, value in (keys or {}).items():
        strkey = value.strip() if isinstance(value, str) else ""
        if provider in PROVIDER_HEADERS and is_well_formed(strkey):
            clean[provider] = strkey
    _provider_keys.set(clean)


# 2026-12-14: Google is paid by the visitor only, like OpenAI. A request without X-Google-Key
# gets no Gemini call, whatever GOOGLE_API_KEY the server holds: otherwise the public demo could
# run Gemini on the owner's account. 2026-12-15: Anthropic too, for the same reason, once the public
# front ends let a visitor pick a Claude model: a request without X-Anthropic-Key gets no Claude
# call, whatever ANTHROPIC_API_KEY holds. Owner clients (voice-agent owner mode, t2s-front outside
# the demo, the evaluator, MCP) send the owner's key in the header when they choose such a model.
# OpenRouter too (2026-12-15): a gemma-4 or <vendor>/<model> name (any name with a slash since
# 2026-12-22) in any request field reached OpenRouter on the server's OPENROUTER_API_KEY. No provider is paid with a key of the server.
REQUEST_ONLY_PROVIDERS = ("google", "anthropic", "openrouter")


def provider_key(provider: str, env_value) -> str:
    """The request's key for this provider, else the server's own (env_value), else "".

    For a provider in REQUEST_ONLY_PROVIDERS the server's key is never used.
    """
    strkey = _provider_keys.get().get(provider)
    if strkey or provider in REQUEST_ONLY_PROVIDERS:
        return strkey or ""
    return env_value or ""


def request_providers() -> list:
    """The providers whose key came WITH this request, sorted (for the response and the logs)."""
    setproviders = set(_provider_keys.get())
    if current():
        setproviders.add("openai")
    return sorted(setproviders)


def has_key(provider: str, env_value=None) -> bool:
    """True when a call to this provider can be paid on this request."""
    if provider == "openai":
        return bool(current())
    return bool(provider_key(provider, env_value))


def fingerprint(key: str = None) -> str:
    """A short, non-reversible tag of a key, for traces ("" when there is no key)."""
    strkey = current() if key is None else key
    if not strkey:
        return ""
    return hashlib.sha256(strkey.encode("utf-8")).hexdigest()[:8]
