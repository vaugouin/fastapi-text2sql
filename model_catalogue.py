"""The models a client may offer for each task, per provider, and the default of each provider.

Why (2026-12-14): a visitor can bring an OpenAI key, a Google key, or both. Each task then runs
on a model of a provider whose key came with the request, and the embeddings model became a
choice like the others. The clients (voice-agent, t2s-front, text2sql-eval) used to keep their
own hard-coded lists, two copies to keep in step; they now read GET /models, built from here.

The API itself does not gate on these lists: any model name is still accepted in a llm_model_*
field, so a campaign can try a model before it is listed. The lists are what a Settings page
offers. Change a list or a default here, with its date and the reason.

Defaults per provider. OpenAI: the module defaults of entity.py and text2sql.py, which carry the
history of every measured switch; they are read from there, never copied. Gemini: chosen on
2026-12-14 from Google's model list of that day (ai.google.dev, read through aistudio.google.com),
before any bench of ours. The Cinephile Bench on Gemini decides whether they stay:
  - entity extraction and text-to-SQL: gemini-3.8-flash, the current stable Flash
    ($0.75 / $3.75 per million tokens until 2026-12-31, $1.50 / $7.50 from 2027-01-01);
  - entity identification (the escalation): gemini-4-neon, the middle of the Gemini 4 line,
    as gpt-6.2-sol is the strong model on the OpenAI side;
  - answer-entity classifier: gemini-3.5-flash-lite, the cheap one, as gpt-6-luna;
  - vision: gemini-3.8-flash.
Embeddings: text-embedding-3-large (OpenAI, 3 072 dimensions) or gemini-embedding-2 at 768
dimensions, searched in the <collection>_gemini768 copies (gemini_embeddings.py). On the bench of
2026-12-13 the two put the right title in the top 10 as often (0.985 against 0.984 on films).
"""
import entity
import text2sql as t2s

# Provider of a model name, by prefix: the same rule as text2sql._call_chat_llm.
_PREFIXES = (
    ("text-embedding-", "openai"),
    ("gemini-embedding-", "google"),
    ("gpt-", "openai"),
    ("chatgpt-", "openai"),
    ("o1", "openai"),
    ("o3", "openai"),
    ("o4", "openai"),
    ("claude-", "anthropic"),
    ("gemini-", "google"),
    ("gemma-", "google"),
    ("google/", "openrouter"),
)


def provider_of(model: str) -> str:
    """openai, google, anthropic or openrouter; "" for a name no rule knows."""
    name = str(model or "").strip().lower()
    if name == "gemma-4":
        # The bare name is rewritten by _call_chat_llm to an OpenRouter model, paid with the
        # server's OpenRouter key; only gemma-4-* names go to Google.
        return "openrouter"
    for prefix, provider in _PREFIXES:
        if name.startswith(prefix):
            return provider
    return ""


OPENAI_TEXT_MODELS = ["gpt-6-sol", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6.2-astra", "gpt-6-luna"]
# Every Gemini text model of Google's list on 2026-12-14 that is not deprecated, strongest first.
# Left out: gemini-4-argon (routed to gemini-4-carbon from 2026-12-15), gemini-3-flash-preview
# (called legacy by Google), the 2.5 line (deprecated or routed elsewhere), Live and robotics models.
GEMINI_TEXT_MODELS = ["gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-3.1-pro-preview",
                      "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]

# task key -> request field, models per provider, Gemini default. The OpenAI default is read below.
TASKS = {
    "entity_extraction": {
        "field": "llm_model_entity_extraction",
        "models": {"openai": OPENAI_TEXT_MODELS, "google": GEMINI_TEXT_MODELS},
        "default_google": "gemini-3.8-flash",
    },
    "text2sql": {
        "field": "llm_model_text2sql",
        "models": {"openai": OPENAI_TEXT_MODELS, "google": GEMINI_TEXT_MODELS},
        "default_google": "gemini-3.8-flash",
    },
    "complex": {
        "field": "llm_model_complex",
        "models": {"openai": OPENAI_TEXT_MODELS, "google": GEMINI_TEXT_MODELS},
        "default_google": "gemini-4-neon",
    },
    "result_entity": {
        "field": "llm_model_result_entity",
        "models": {"openai": OPENAI_TEXT_MODELS + ["gpt-6-luna-decisions"], "google": GEMINI_TEXT_MODELS},
        "default_google": "gemini-3.5-flash-lite",
    },
    "vision": {
        "field": "llm_model_vision",
        "models": {"openai": ["gpt-6.2-sol", "gpt-6.2-astra"], "google": GEMINI_TEXT_MODELS},
        "default_google": "gemini-3.8-flash",
    },
    "embeddings": {
        "field": "embedding_model",
        "models": {"openai": ["text-embedding-3-large"], "google": ["gemini-embedding-2"]},
        "default_google": "gemini-embedding-2",
    },
}


def openai_default(strtask: str) -> str:
    return {
        "entity_extraction": entity.strentityextractionmodeldefault,
        "text2sql": t2s.strtext2sqlmodeldefault,
        "complex": t2s.strcomplexquestionmodeldefault,
        "result_entity": t2s.strresultentitymodeldefault,
        "vision": t2s.strvisionmodeldefault,
        "embeddings": "text-embedding-3-large",
    }[strtask]


def default_for(strtask: str, setproviders) -> str:
    """The model a "default" field resolves to, given the providers whose key came.

    OpenAI first when its key is there (nothing changes for today's clients), then Google; with
    neither, the OpenAI default, which the key check then refuses with its usual message.
    """
    if "openai" in setproviders:
        return openai_default(strtask)
    if "google" in setproviders:
        return TASKS[strtask]["default_google"]
    return openai_default(strtask)


def catalogue() -> dict:
    """The body of GET /models."""
    dicttasks = {}
    for strtask, cfg in TASKS.items():
        dicttasks[strtask] = {
            "field": cfg["field"],
            "models": {p: list(m) for p, m in cfg["models"].items()},
            "defaults": {"openai": openai_default(strtask), "google": cfg["default_google"]},
        }
    return {
        "tasks": dicttasks,
        "key_headers": {"openai": "X-OpenAI-Key", "google": "X-Google-Key"},
        "rule": ("A field left at \"default\" takes the OpenAI default when an OpenAI key came, "
                 "else the Google default when a Google key came. A request is refused (401) "
                 "when the key of a chosen model's provider is missing."),
    }
