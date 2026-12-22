"""Where a cache row comes from: the caller, the prompts and the cost of a search request.

FASTAPI-TEXT2SQL-454. A row of T_WC_T2S_CACHE outlives its request by weeks. These helpers give
the three values that the models alone do not say; sql_cache.py stores them.

- **Caller.** A client names itself in the ``X-T2S-Client`` header (t2s-front, voice-agent,
  text2sql-eval, mcp...). It is a label for statistics, never an authorization: any holder of an
  API key can send any name. No header, or an ill-formed one, gives "" (stored NULL). The value
  lives in a ContextVar set by the outer pass, because the stronger-model retry re-enters the
  endpoint as a plain function call, without headers.
- **Prompts.** A prompt is named by its git blob id, cut to 12 characters: `git log
  --find-object=<id>` gives the commit that shipped it, which a home-made hash would not.
- **Cost.** The whole request at list prices, or None when one model has no price: a partial sum
  would pass for the cost.
"""
import contextvars
import hashlib
import re
from typing import Optional

HEADER_NAME = "X-T2S-Client"
_CLIENT_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")
_client: "contextvars.ContextVar" = contextvars.ContextVar("cache_provenance_client", default="")


def set_client(value) -> None:
    """Record the caller of the current request; anything but a short lower-case label is dropped."""
    name = value.strip().lower() if isinstance(value, str) else ""
    _client.set(name if _CLIENT_RE.fullmatch(name) else "")


def current_client() -> str:
    """The caller of the current request, "" when it did not name itself."""
    return _client.get()


def prompt_id(content: str) -> str:
    """The first 12 characters of the git blob id of a prompt file, "" for an empty prompt."""
    if not content:
        return ""
    data = content.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()[:12]


def prompt_fingerprint(text2sql_id: str, extraction_id: str) -> str:
    """"text2sql=<id>;entity_extraction=<id>", without the part that is unknown or not involved."""
    parts = (("text2sql", text2sql_id), ("entity_extraction", extraction_id))
    return ";".join(f"{name}={value}" for name, value in parts if value)


def text2sql_prompt_id(fingerprint: Optional[str]) -> str:
    """The text2sql part of a stored fingerprint, "" when it has none."""
    for part in (fingerprint or "").split(";"):
        name, _, value = part.partition("=")
        if name == "text2sql":
            return value
    return ""


def request_cost_usd(llm_cost: Optional[dict]) -> Optional[float]:
    """The request's total in dollars, None when nothing was priced or a model has no price."""
    if not llm_cost or llm_cost.get("unpriced_models"):
        return None
    return llm_cost.get("total_usd")
