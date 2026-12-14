"""Gemini Embedding 2 copies of the movies, series and topics collections.

Why (2026-12-13): every entity search in ChromaDB embedded the question with OpenAI's
text-embedding-3-large, so an OpenAI outage ended the question in an HTTP 500. Since 2026-12-13
the job embedding-update also keeps movies_gemini768, series_gemini768 and topics_gemini768:
the same ids, documents and metadata, embedded by Google's gemini-embedding-2 at 768 dimensions.
On the bench of that day, Gemini at 768 dimensions put the right title in the top 10 as often as
OpenAI at 3 072 (0.985 against 0.984 on films, 0.986 against 0.983 on topics).

EMBEDDING_PROVIDER in the .env chooses what entity resolution queries for those three names:
  openai         (default) the OpenAI collections, as before;
  gemini         the Gemini copies first, and OpenAI only when the Gemini query raises;
  openai+gemini  OpenAI first, and the Gemini copy when the OpenAI query raises (key missing,
                 quota, outage).
After a failure of the first choice, the next queries go straight to the second one for
FALLBACK_COOLDOWN_SECONDS, so an outage costs one slow query, not one per placeholder.
The other collections stay on OpenAI.

The copies have no embedding function in ChromaDB: they are queried with query_embeddings that
this module computes. Gemini Embedding 2 ignores task_type, so the instruction goes in the text:
the documents were embedded as "title: none | text: <document>", and a query must be embedded as
"task: search result | query: <query>". Below 3 072 dimensions the vectors come back
unnormalised; they are scaled to norm 1, as the documents were. A copy is used only when its
metadata names gemini-embedding-2 and the expected dimension: one collection never mixes models.
"""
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

GEMINI_EMBEDDING_MODEL = "gemini-embedding-2"
GEMINI_EMBEDDING_DIM = 768
GEMINI_QUERY_PREFIX = "task: search result | query: "
GEMINI_COLLECTION_SOURCES = ("movies", "series", "topics")
EMBEDDING_PROVIDERS = ("openai", "gemini", "openai+gemini")
FALLBACK_COOLDOWN_SECONDS = 120


def embedding_provider() -> str:
    """EMBEDDING_PROVIDER from the environment; an unknown value falls back to openai, loudly."""
    strvalue = (os.getenv("EMBEDDING_PROVIDER") or "openai").strip().lower()
    if strvalue not in EMBEDDING_PROVIDERS:
        print(f"[startup] EMBEDDING_PROVIDER '{strvalue}' unknown (expected one of {', '.join(EMBEDDING_PROVIDERS)}); using openai.", flush=True)
        return "openai"
    return strvalue


def gemini_collection_name(strsource: str) -> str:
    return f"{strsource}_gemini{GEMINI_EMBEDDING_DIM}"


def embed_queries(arrtexts):
    """One unit-norm vector per query text, with the request's Google key, else the server's."""
    strkey = openai_key.provider_key("google", t2s.google_api_key)
    if not strkey:
        raise RuntimeError("No Google key: neither header X-Google-Key nor GOOGLE_API_KEY.")
    started = time.perf_counter()
    client = genai.Client(api_key=strkey)
    # One Content per text: given a plain list of strings, the SDK merges them into ONE Content
    # and gemini-embedding-2 returns a single embedding for the whole list.
    arrcontents = [genai_types.Content(parts=[genai_types.Part(text=GEMINI_QUERY_PREFIX + t)]) for t in arrtexts]
    response = client.models.embed_content(
        model=GEMINI_EMBEDDING_MODEL, contents=arrcontents,
        config=genai_types.EmbedContentConfig(output_dimensionality=GEMINI_EMBEDDING_DIM))
    logs.record_embedding_wait(time.perf_counter() - started)
    # Not counted in t2s.record_embedding_usage: that accumulator holds ONE model per request,
    # labelled by its first call, so a Gemini call there would relabel the OpenAI tokens of the
    # other collections (and the Gemini API reports no token count anyway). A Gemini query costs
    # about 6 tokens at $0.20 per million.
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


class FallbackCollection:
    """The first choice; when its query raises, the same query on the second one.

    After a failure, the first choice is skipped for FALLBACK_COOLDOWN_SECONDS: a provider that
    is down answers slowly (the OpenAI client retries, and a hung connection waits for its
    timeout), and paying that again on every placeholder of every question would defeat the
    fallback.
    """

    def __init__(self, primary, secondary, strsource, strprimary, strsecondary):
        self._primary = primary
        self._secondary = secondary
        self.source_name = strsource
        self._strprimary = strprimary
        self._strsecondary = strsecondary
        self._dblskipuntil = 0.0

    def query(self, **kwargs):
        if time.monotonic() < self._dblskipuntil:
            return self._secondary.query(**kwargs)
        try:
            return self._primary.query(**kwargs)
        except Exception as exc:
            self._dblskipuntil = time.monotonic() + FALLBACK_COOLDOWN_SECONDS
            print(f"[embeddings] {self.source_name}: {self._strprimary} query failed ({type(exc).__name__}: {str(exc)[:200]}); "
                  f"{self._strsecondary} for the next {FALLBACK_COOLDOWN_SECONDS} s", flush=True)
            return self._secondary.query(**kwargs)

    def __getattr__(self, strname):
        return getattr(self._primary, strname)


def open_gemini_collection(chroma_client, strsource):
    """The Gemini copy of a source collection, or None with the reason printed."""
    strname = gemini_collection_name(strsource)
    if genai is None:
        print(f"[startup] {strname}: google-genai is not installed; staying on OpenAI.", flush=True)
        return None
    if not t2s.google_api_key:
        print(f"[startup] {strname}: no GOOGLE_API_KEY; queries will need an X-Google-Key header.", flush=True)
    try:
        # get_collection, never get_or_create: embedding-update creates the copies with their
        # HNSW configuration and metadata, and an empty copy made here would answer nothing.
        collection = chroma_client.get_collection(name=strname, embedding_function=None)
    except Exception as exc:
        print(f"[startup] {strname} unavailable ({exc}); staying on OpenAI for {strsource}.", flush=True)
        return None
    dictmeta = collection.metadata or {}
    if dictmeta.get("embedding_model") != GEMINI_EMBEDDING_MODEL or int(dictmeta.get("embedding_dim") or 0) != GEMINI_EMBEDDING_DIM:
        print(f"[startup] {strname}: metadata {dictmeta} does not name {GEMINI_EMBEDDING_MODEL}@{GEMINI_EMBEDDING_DIM}; staying on OpenAI for {strsource}.", flush=True)
        return None
    try:
        lngcount = collection.count()
    except Exception as exc:
        print(f"[startup] {strname}: count failed ({exc}); staying on OpenAI for {strsource}.", flush=True)
        return None
    if not lngcount:
        print(f"[startup] {strname} is empty (backfill not run yet); staying on OpenAI for {strsource}.", flush=True)
        return None
    print(f"[startup] {strname} ready ({lngcount} documents).", flush=True)
    return GeminiCollection(collection, strsource)


def apply_embedding_provider(chroma_client, collections_by_name: dict) -> str:
    """Swap movies, series and topics for their Gemini copies as EMBEDDING_PROVIDER asks."""
    strprovider = embedding_provider()
    print(f"[startup] Embedding provider for {', '.join(GEMINI_COLLECTION_SOURCES)}: {strprovider}.", flush=True)
    if strprovider == "openai":
        return strprovider
    for strsource in GEMINI_COLLECTION_SOURCES:
        gemini = open_gemini_collection(chroma_client, strsource)
        if gemini is None:
            continue
        openaicollection = collections_by_name.get(strsource)
        if openaicollection is None:
            collections_by_name[strsource] = gemini
        elif strprovider == "gemini":
            collections_by_name[strsource] = FallbackCollection(gemini, openaicollection, strsource, "Gemini", "OpenAI")
        else:
            collections_by_name[strsource] = FallbackCollection(openaicollection, gemini, strsource, "OpenAI", "Gemini")
    return strprovider
