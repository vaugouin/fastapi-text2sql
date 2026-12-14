"""Which embeddings model searches the ChromaDB collections, chosen per request.

Why: every entity search in ChromaDB embedded the question with OpenAI's text-embedding-3-large,
so an OpenAI outage ended the question in an HTTP 500, and a visitor with only a Google key could
not search at all. Since 2026-12-13 the job embedding-update also keeps <name>_gemini768 copies:
the same ids, documents and metadata, embedded by Google's gemini-embedding-2 at 768 dimensions
(every collection except t2scharacters since 2026-12-14). On the bench of 2026-12-13, Gemini at
768 dimensions put the right title in the top 10 as often as OpenAI at 3 072 (0.985 against 0.984
on films, 0.986 against 0.983 on topics).

Since 2026-12-14 the choice is made per request, by the request field `embedding_model`
(text-embedding-3-large or gemini-embedding-2; "default" resolves in model_catalogue.default_for).
Every collection of CHROMADB_COLLECTIONS_BY_NAME is a RoutedCollection that queries the OpenAI
collection or its Gemini copy for the provider set on the request (set_request_provider).

EMBEDDING_PROVIDER in the .env now says only whether a failed query may fall back to the other
provider, when the request also carries that provider's key (the visitor pays both ways):
  openai         (default) no fallback;
  gemini         a failed Gemini query falls back to OpenAI;
  openai+gemini  a failed OpenAI query falls back to Gemini (key refused, quota, outage).
After an outage (no connection, timeout, 5xx), that provider is skipped for
FALLBACK_COOLDOWN_SECONDS, so an outage costs one slow query, not one per placeholder; any other
error (a key refused, a quota, a bad filter) concerns that request only and starts no cooldown. A missing key is not a failure: the key check of main.py
refuses the request before any search when the chosen provider's key did not come.

When no provider can answer (no copy of that collection, or the query failed with nothing to fall
back to), the search returns no candidate instead of raising: entity resolution then falls through
to its next strategy, and the question still gets an answer. Before 2026-12-14 the error ended the
question in an HTTP 500 (PROVIDER-INDEP-009, measured during the OpenAI outage of 2026-12-12).

The copies have no embedding function in ChromaDB: they are queried with query_embeddings that
this module computes. Gemini Embedding 2 ignores task_type, so the instruction goes in the text:
the documents were embedded as "title: none | text: <document>", and a query must be embedded as
"task: search result | query: <query>". Below 3 072 dimensions the vectors come back
unnormalised; they are scaled to norm 1, as the documents were. A copy is used only when its
metadata names gemini-embedding-2 and the expected dimension: one collection never mixes models.
"""
import contextvars
import os
import time

import numpy as np

import logs
import openai_key
import text2sql as t2s

try:
    from google import genai
    from google.genai import types as genai_types
except ImportError:  # the API runs without google-genai; the copies are then never opened
    genai = None
    genai_types = None

OPENAI_EMBEDDING_MODEL = "text-embedding-3-large"
GEMINI_EMBEDDING_MODEL = "gemini-embedding-2"
GEMINI_EMBEDDING_DIM = 768
GEMINI_QUERY_PREFIX = "task: search result | query: "
EMBEDDING_PROVIDERS = ("openai", "gemini", "openai+gemini")
FALLBACK_COOLDOWN_SECONDS = 120
# Gemini's embed_content reports no token count. Estimated at 4 characters per token, the usual
# rule for Latin scripts, so the request's embeddings cost is not left blank. About 6 tokens per
# query at $0.20 per million: the error does not matter at that price.
CHARS_PER_TOKEN_ESTIMATE = 4

MODEL_BY_PROVIDER = {"openai": OPENAI_EMBEDDING_MODEL, "google": GEMINI_EMBEDDING_MODEL}
PROVIDER_BY_MODEL = {v: k for k, v in MODEL_BY_PROVIDER.items()}

_request_provider: "contextvars.ContextVar[str]" = contextvars.ContextVar("embedding_provider", default="openai")
# Shared by every request on purpose: an outage is the provider's state, not the request's. Set
# ONLY by an outage (_is_outage): a visitor's revoked key, an exhausted quota or a bad filter is
# that request's problem, and must not blind every other visitor's searches for two minutes.
_skip_until = {"openai": 0.0, "google": 0.0}


def _is_outage(exc) -> bool:
    """True for a provider-side failure: no connection, a timeout, or a 5xx answer."""
    for strattr in ("status_code", "code", "status"):
        value = getattr(exc, strattr, None)
        if isinstance(value, int) and value >= 500:
            return True
    strname = type(exc).__name__
    return any(s in strname for s in ("Connection", "Timeout", "ServerError", "InternalServer", "ServiceUnavailable"))


def embedding_provider() -> str:
    """EMBEDDING_PROVIDER from the environment; an unknown value falls back to openai, loudly."""
    strvalue = (os.getenv("EMBEDDING_PROVIDER") or "openai").strip().lower()
    if strvalue not in EMBEDDING_PROVIDERS:
        print(f"[startup] EMBEDDING_PROVIDER '{strvalue}' unknown (expected one of {', '.join(EMBEDDING_PROVIDERS)}); using openai.", flush=True)
        return "openai"
    return strvalue


EMBEDDING_FALLBACK = {
    "openai": {},
    "gemini": {"google": "openai"},
    "openai+gemini": {"openai": "google"},
}[embedding_provider()]


def set_request_provider(strprovider: str) -> None:
    """openai or google: what the collections of the current request are searched with."""
    _request_provider.set(strprovider if strprovider in MODEL_BY_PROVIDER else "openai")


def request_provider() -> str:
    return _request_provider.get()


def gemini_collection_name(strsource: str) -> str:
    return f"{strsource}_gemini{GEMINI_EMBEDDING_DIM}"


def embed_queries(arrtexts):
    """One unit-norm vector per query text, paid with the request's Google key (never the server's)."""
    strkey = openai_key.provider_key("google", None)
    if not strkey:
        raise RuntimeError(f"No Google key on this request (header {openai_key.PROVIDER_HEADERS['google']}).")
    started = time.perf_counter()
    client = genai.Client(api_key=strkey)
    # One Content per text: given a plain list of strings, the SDK merges them into ONE Content
    # and gemini-embedding-2 returns a single embedding for the whole list.
    arrprefixed = [GEMINI_QUERY_PREFIX + t for t in arrtexts]
    arrcontents = [genai_types.Content(parts=[genai_types.Part(text=t)]) for t in arrprefixed]
    response = client.models.embed_content(
        model=GEMINI_EMBEDDING_MODEL, contents=arrcontents,
        config=genai_types.EmbedContentConfig(output_dimensionality=GEMINI_EMBEDDING_DIM))
    logs.record_embedding_wait(time.perf_counter() - started)
    t2s.record_embedding_usage(GEMINI_EMBEDDING_MODEL,
                               sum(len(t) for t in arrprefixed) // CHARS_PER_TOKEN_ESTIMATE + 1,
                               estimated=True)
    if len(response.embeddings) != len(arrtexts):
        raise RuntimeError(f"gemini returned {len(response.embeddings)} embeddings for {len(arrtexts)} texts")
    arrvec = np.array([e.values for e in response.embeddings], dtype=np.float32)
    arrnorm = np.linalg.norm(arrvec, axis=1, keepdims=True)
    arrnorm[arrnorm == 0] = 1.0
    return (arrvec / arrnorm).tolist()


class GeminiCollection:
    """A Gemini copy that answers query(query_texts=...) like an OpenAI collection does."""

    def __init__(self, collection, strsource):
        self._collection = collection
        self.source_name = strsource

    def query(self, query_texts=None, **kwargs):
        if query_texts is None:
            return self._collection.query(**kwargs)
        return self._collection.query(query_embeddings=embed_queries(list(query_texts)), **kwargs)

    def __getattr__(self, strname):
        return getattr(self._collection, strname)


def _empty_result(intqueries: int) -> dict:
    return {key: [[] for _ in range(intqueries)] for key in ("ids", "documents", "metadatas", "distances")}


class RoutedCollection:
    """One entity collection, searched with the embeddings model chosen for the current request."""

    def __init__(self, openaicollection, geminicollection, strsource):
        self._by_provider = {"openai": openaicollection, "google": geminicollection}
        self.source_name = strsource

    def _try(self, strprovider, kwargs):
        collection = self._by_provider.get(strprovider)
        if collection is None:
            return None, "no collection"
        if time.monotonic() < _skip_until[strprovider]:
            return None, f"{strprovider} skipped after a recent failure"
        try:
            return collection.query(**kwargs), ""
        except Exception as exc:
            if _is_outage(exc):
                _skip_until[strprovider] = time.monotonic() + FALLBACK_COOLDOWN_SECONDS
            return None, f"{type(exc).__name__}: {str(exc)[:200]}"

    def query(self, **kwargs):
        strprovider = request_provider()
        result, strwhy = self._try(strprovider, kwargs)
        if result is not None:
            return result
        strother = EMBEDDING_FALLBACK.get(strprovider)
        if strwhy == "no collection":
            # No copy of this collection for the chosen provider (t2scharacters has no Gemini copy,
            # pv8 keeps the copies out): the other provider answers if its key came, whatever
            # EMBEDDING_PROVIDER says, since nothing failed.
            strother = "google" if strprovider == "openai" else "openai"
        if strother and openai_key.has_key(strother):
            print(f"[embeddings] {self.source_name}: {strprovider} unavailable ({strwhy}); trying {strother}", flush=True)
            result, strwhy2 = self._try(strother, kwargs)
            if result is not None:
                return result
            strwhy = f"{strwhy}; {strother}: {strwhy2}"
        print(f"[embeddings] {self.source_name}: no candidate, {strwhy}", flush=True)
        t2s.record_embedding_failure(self.source_name, strwhy)
        return _empty_result(len(kwargs.get("query_texts") or [None]))

    def __getattr__(self, strname):
        # Reads that embed nothing (get, count, metadata) go to the OpenAI collection, as before;
        # it holds the same ids and documents as the copy.
        return getattr(self._by_provider["openai"] or self._by_provider["google"], strname)


def open_gemini_collection(chroma_client, strsource):
    """The Gemini copy of a source collection, or None with the reason printed."""
    strname = gemini_collection_name(strsource)
    if genai is None:
        print(f"[startup] {strname}: google-genai is not installed; this collection is searched with OpenAI only.", flush=True)
        return None
    try:
        # get_collection, never get_or_create: embedding-update creates the copies with their
        # HNSW configuration and metadata, and an empty copy made here would answer nothing.
        collection = chroma_client.get_collection(name=strname, embedding_function=None)
    except Exception as exc:
        print(f"[startup] {strname} unavailable ({exc}); {strsource} is searched with OpenAI only.", flush=True)
        return None
    dictmeta = collection.metadata or {}
    if dictmeta.get("embedding_model") != GEMINI_EMBEDDING_MODEL or int(dictmeta.get("embedding_dim") or 0) != GEMINI_EMBEDDING_DIM:
        print(f"[startup] {strname}: metadata {dictmeta} does not name {GEMINI_EMBEDDING_MODEL}@{GEMINI_EMBEDDING_DIM}; {strsource} is searched with OpenAI only.", flush=True)
        return None
    # get(limit=1) and not count(): in Chroma 1.x count() loads the collection's HNSW index into
    # memory, and doing it for every copy at startup would warm about 2 GB that most requests never
    # read (pv8 ran out of memory that way on 2026-12-12). get() reads the SQLite side only.
    try:
        boolempty = not collection.get(limit=1, include=[])["ids"]
    except Exception as exc:
        print(f"[startup] {strname}: read failed ({exc}); {strsource} is searched with OpenAI only.", flush=True)
        return None
    if boolempty:
        print(f"[startup] {strname} is empty (backfill not run yet); {strsource} is searched with OpenAI only.", flush=True)
        return None
    print(f"[startup] {strname} ready.", flush=True)
    return GeminiCollection(collection, strsource)


def route_collections(chroma_client, collections_by_name: dict) -> list:
    """Wrap every entity collection in a RoutedCollection; returns the names that have a Gemini copy."""
    arrwithcopy = []
    for strsource in list(collections_by_name):
        gemini = open_gemini_collection(chroma_client, strsource)
        if gemini is not None:
            arrwithcopy.append(strsource)
        collections_by_name[strsource] = RoutedCollection(collections_by_name[strsource], gemini, strsource)
    print(f"[startup] Embeddings per request (text-embedding-3-large or gemini-embedding-2); Gemini copies for "
          f"{len(arrwithcopy)} of {len(collections_by_name)} collections; fallback {embedding_provider()}.", flush=True)
    return arrwithcopy
