"""Offline check of the per-request providers (2026-12-14): Google key, Gemini defaults, embeddings.

What it proves, without a server, a database or a network call:
  1. model_catalogue: the provider of each model name, the defaults a "default" field takes
     with an OpenAI key, a Google key, both or none, and the shape GET /models returns.
  2. gemini_embeddings.RoutedCollection: a request is searched with its own provider; a
     collection with no copy goes to the other provider only when its key came; a failure
     falls back only as EMBEDDING_PROVIDER allows and only with the other key; with nothing
     to answer, the search returns no candidate instead of raising (no more HTTP 500).
  3. llm_costs: Gemini rows are priced, the introductory Flash rate switches on 2027-01-01,
     and an embeddings accumulator that holds two models is priced per model.
  4. main.py (source): the key check names every chosen model, embeddings included.

Run: uv run --no-project --with numpy checks/verif-provider-keys.py
"""
import os
import sys
import types
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
failures = []


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


# Stand-ins for the heavy modules (database, ChromaDB, OpenAI SDK): only what is read here.
_usage = {"embedding": None, "failures": []}
fake_t2s = types.ModuleType("text2sql")
fake_t2s.strtext2sqlmodeldefault = "gpt-6-sol"
fake_t2s.strcomplexquestionmodeldefault = "gpt-6.2-sol"
fake_t2s.strresultentitymodeldefault = "gpt-6-luna"
fake_t2s.strvisionmodeldefault = "gpt-6.2-sol"
SERVER_SIDE_PLACEHOLDER = "x" * 39  # stands for the server's GOOGLE_API_KEY, which must never be used
fake_t2s.google_api_key = SERVER_SIDE_PLACEHOLDER
fake_t2s.record_embedding_usage = lambda *a, **k: None
fake_t2s.record_embedding_failure = lambda c, w: _usage["failures"].append((c, w))
fake_entity = types.ModuleType("entity")
fake_entity.strentityextractionmodeldefault = "gpt-6-sol"
fake_logs = types.ModuleType("logs")
fake_logs.record_embedding_wait = lambda s: None
sys.modules.update({"text2sql": fake_t2s, "entity": fake_entity, "logs": fake_logs})

os.environ["EMBEDDING_PROVIDER"] = "openai+gemini"
import openai_key  # noqa: E402
import model_catalogue as mc  # noqa: E402
import gemini_embeddings as ge  # noqa: E402
import llm_costs  # noqa: E402

# 1. Catalogue -------------------------------------------------------------------------------
for name, want in (("gpt-6-sol", "openai"), ("gpt-6-luna-decisions", "openai"), ("gemini-3.8-flash", "google"),
                   ("gemini-embedding-2", "google"), ("text-embedding-3-large", "openai"),
                   ("claude-opus-5-5", "anthropic"), ("google/gemma-4", "openrouter"), ("gemma-4", "openrouter"),
                   ("gemma-4-google", "google"), ("mystery", "")):
    check(mc.provider_of(name) == want, f"provider_of({name}) = {want!r}")
check(mc.default_for("text2sql", {"openai"}) == "gpt-6-sol", "OpenAI key: OpenAI default")
check(mc.default_for("text2sql", {"openai", "google"}) == "gpt-6-sol", "both keys: OpenAI default (nothing changes for today's clients)")
check(mc.default_for("text2sql", {"google"}) == "gemini-3.8-flash", "Google key only: Gemini default")
check(mc.default_for("embeddings", {"google"}) == "gemini-embedding-2", "Google key only: Gemini embeddings")
check(mc.default_for("complex", set()) == "gpt-6.2-sol", "no key: OpenAI default (the key check then refuses)")
# 2026-12-15: Anthropic.
check(mc.default_for("text2sql", {"anthropic"}) == "claude-sonnet-5-5", "Anthropic key only: Claude default (text2sql)")
check(mc.default_for("complex", {"anthropic"}) == "claude-opus-5-5", "Anthropic key only: Opus for the escalation")
check(mc.default_for("result_entity", {"anthropic"}) == "claude-haiku-5-5", "Anthropic key only: Haiku for the classifier")
check(mc.default_for("vision", {"anthropic"}) == "claude-sonnet-5-5", "Anthropic key only: Sonnet for vision")
check(mc.default_for("embeddings", {"anthropic"}) == "text-embedding-3-large",
      "Anthropic key only: embeddings fall to the OpenAI default, which the key check refuses")
check(mc.default_for("text2sql", {"google", "anthropic"}) == "gemini-3.8-flash", "Google + Anthropic: Google first")
check(mc.default_for("text2sql", {"openai", "anthropic"}) == "gpt-6-sol", "OpenAI + Anthropic: OpenAI first")
cat = mc.catalogue()
check(set(cat["tasks"]) == {"entity_extraction", "text2sql", "complex", "result_entity", "vision", "embeddings"},
      "GET /models lists the five tasks and the embeddings")
check(all(t["defaults"]["google"] in t["models"]["google"] and t["defaults"]["openai"] in t["models"]["openai"]
          for t in cat["tasks"].values()), "every default is one of its provider's listed models")
check(all(mc.provider_of(m) == p for t in cat["tasks"].values() for p, ms in t["models"].items() for m in ms),
      "every listed model belongs to the provider it is listed under")
check(all(set(t["defaults"]) == set(t["models"]) and t["defaults"][p] in t["models"][p]
          for t in cat["tasks"].values() for p in t["models"]), "one listed default per provider of each task")
check(all("anthropic" in t["models"] for k, t in cat["tasks"].items() if k != "embeddings")
      and "anthropic" not in cat["tasks"]["embeddings"]["models"], "Claude for every LLM task, never for the embeddings")
check(cat["key_headers"].get("anthropic") == "X-Anthropic-Key", "GET /models names the Anthropic header")
# 2026-12-15: a cost estimate for every model Settings offers (the Decisions pseudo-model excepted).
arrunpriced = [(t, m) for t, c in cat["tasks"].items() for m, v in c["estimated_usd"].items()
               if v is None and m != "gpt-6-luna-decisions"]
check(not arrunpriced, f"every listed model has a cost estimate ({arrunpriced})")
check(cat["tasks"]["vision"]["estimated_per"] == "photo" and cat["tasks"]["text2sql"]["estimated_per"] == "question",
      "vision is estimated per photo, the other tasks per question")
check(0.001 < cat["tasks"]["text2sql"]["estimated_usd"]["gpt-6-sol"] < 0.1, "text2sql on gpt-6-sol: between a tenth of a cent and ten cents")

# 2. Routed collections ------------------------------------------------------------------------
class FakeCollection:
    def __init__(self, name, fail=False):
        self.name, self.fail, self.calls = name, fail, 0

    def query(self, **kwargs):
        self.calls += 1
        if self.fail:
            raise RuntimeError(f"{self.name} down")
        return {"ids": [[self.name]], "documents": [[self.name]], "metadatas": [[None]], "distances": [[0.1]]}


def run(provider, keys, openai_coll, gemini_coll):
    ge._skip_until.update({"openai": 0.0, "google": 0.0})
    openai_key.set_request_key(keys.get("openai", ""))
    openai_key.set_provider_keys({"google": keys.get("google", "")})
    ge.set_request_provider(provider)
    return ge.RoutedCollection(openai_coll, gemini_coll, "topics").query(query_texts=["x"], n_results=10)


KO, KG = "sk-" + "o" * 40, "AIza" + "g" * 35
r = run("openai", {"openai": KO}, FakeCollection("oa"), FakeCollection("gm"))
check(r["ids"] == [["oa"]], "openai request: the OpenAI collection answers")
r = run("google", {"google": KG}, FakeCollection("oa"), FakeCollection("gm"))
check(r["ids"] == [["gm"]], "google request: the Gemini copy answers")
r = run("google", {"google": KG, "openai": KO}, FakeCollection("oa"), None)
check(r["ids"] == [[]], "no Gemini copy, OpenAI key present: no candidate, never the model not chosen")
_usage["failures"].clear()
r = run("google", {"google": KG}, FakeCollection("oa"), None)
check(r["ids"] == [[]] and _usage["failures"], "no Gemini copy, no OpenAI key: no candidate, noted, no exception")
r = run("openai", {"openai": KO, "google": KG}, FakeCollection("oa", fail=True), FakeCollection("gm"))
check(r["ids"] == [[]], "a failed OpenAI search never falls back to Gemini, even with the Google key")
r = run("openai", {"openai": KO}, FakeCollection("oa", fail=True), FakeCollection("gm"))
check(r["ids"] == [[]], "openai+gemini without a Google key: no fallback, no candidate, no exception")
r = run("google", {"google": KG, "openai": KO}, FakeCollection("oa"), FakeCollection("gm", fail=True))
check(r["ids"] == [[]], "openai+gemini never falls back from Gemini to OpenAI")
class ServerError(Exception):
    status_code = 503


class OutageCollection(FakeCollection):
    def query(self, **kwargs):
        raise ServerError("503 unavailable")


r = run("openai", {"openai": KO}, FakeCollection("oa", fail=True), None)
check(ge._skip_until["openai"] == 0.0, "a request-side error (bad key, quota, filter) starts no cooldown for everyone")
ge._skip_until.update({"openai": 0.0, "google": 0.0})
openai_key.set_request_key(KO)
ge.set_request_provider("openai")
ge.RoutedCollection(OutageCollection("oa"), None, "topics").query(query_texts=["x"])
check(ge._skip_until["openai"] > 0.0, "a 5xx from the provider starts the cooldown")
ge._skip_until.update({"openai": 0.0, "google": 0.0})
openai_key.set_provider_keys({"google": KG})
check(openai_key.provider_key("google", fake_t2s.google_api_key) == KG, "a Gemini call takes the request's Google key")
openai_key.set_provider_keys({})
check(openai_key.provider_key("google", fake_t2s.google_api_key) == "", "no request key: the server's Google key is never used")
check(openai_key.provider_key("anthropic", "sk-ant-" + "s" * 40) == "", "no request key: the server's Anthropic key is never used")
check(not openai_key.has_key("anthropic", "sk-ant-" + "s" * 40), "has_key(anthropic) ignores the server key")
KA = "sk-ant-" + "a" * 40
openai_key.set_request_key("")
openai_key.set_provider_keys({"anthropic": KA})
check(openai_key.provider_key("anthropic", None) == KA and openai_key.request_providers() == ["anthropic"],
      "a Claude call takes the request's Anthropic key, logged as provider anthropic")
openai_key.set_provider_keys({"anthropic": KA, "google": KG})
check(openai_key.request_providers() == ["anthropic", "google"], "Anthropic + Google: both providers logged")
openai_key.set_provider_keys({})

# 3. Prices -----------------------------------------------------------------------------------
row = llm_costs.price_for("gemini-3.8-flash")
want = 0.75 if date.today().isoformat() <= "2026-12-31" else 1.50
check(row and row["input"] == want, f"gemini-3.8-flash input rate today = {want}")
check(llm_costs.price_for("gemini-3.5-flash-lite")["output"] == 2.50, "gemini-3.5-flash-lite is priced")
check(llm_costs.price_for("gemini-embedding-2")["input"] == 0.20, "gemini-embedding-2 is priced")
emb = {"model": "gemini-embedding-2,text-embedding-3-large", "calls": 3, "prompt_tokens": 3000,
       "by_model": {"gemini-embedding-2": {"model": "gemini-embedding-2", "calls": 2, "prompt_tokens": 2000},
                    "text-embedding-3-large": {"model": "text-embedding-3-large", "calls": 1, "prompt_tokens": 1000}}}
summary = llm_costs.request_cost({}, emb)
check(abs(summary["embeddings_usd"] - (2000 * 0.20 + 1000 * 0.13) / 1e6) < 1e-12,
      "two embeddings models in one request are priced per model")

summary = llm_costs.request_cost({}, {"failures": [{"collection": "t2scharacters", "reason": "no collection"}]})
check(summary["unpriced_models"] == [], "an accumulator holding only failures prices nothing and lists no model")

# 3b. text2sql.record_embedding_usage after a failure (the KeyError 'calls' of the review): the
# real functions are read from the source and run on a fresh accumulator.
import contextvars, threading  # noqa: E401,E402
t2s_src = (ROOT / "text2sql.py").read_text(encoding="utf-8")
ns = {"contextvars": contextvars, "_llm_usage_lock": threading.Lock()}
for fname in ("record_embedding_usage", "record_embedding_failure"):
    start = t2s_src.index(f"def {fname}(")
    end = t2s_src.index("\n\n\n", start)
    exec(t2s_src[start:end], ns)
acc = {}
ns["_embedding_usage"] = contextvars.ContextVar("u", default=acc)
ns["record_embedding_failure"]("t2scharacters", "no collection")
try:
    ns["record_embedding_usage"]("gemini-embedding-2", 7, estimated=True)
    check(acc["calls"] == 1 and acc["by_model"]["gemini-embedding-2"]["prompt_tokens"] == 7,
          "a failure noted first, then a call: counted, no KeyError")
except KeyError as exc:
    check(False, f"a failure noted first, then a call: KeyError {exc}")

# 4. main.py source ---------------------------------------------------------------------------
src = (ROOT / "main.py").read_text(encoding="utf-8")
check('embedding_model: Optional[str] = "default"' in src, "the request has an embedding_model field")
check("strresultentitymodel, strembeddingmodel], strembeddingmodel=strembeddingdefaulted)" in src,
      "the key check covers the four text tasks and the embeddings, and knows which one is the embeddings")
check('dictdetail["embeddings_need_one_of"] = arrembeddingsoneof' in src,
      "an Anthropic-only request is told the embeddings need an OpenAI or a Google key")
check('"identify the image", [\n                strvisionmodel, strentityextractionmodel, strtext2sqlmodel, strcomplexquestionmodel,\n                strresultentitymodel, strembeddingmodel]' in src,
      "the vision key check names every chosen model (no vision call that the search then refuses)")
t2s_now = (ROOT / "text2sql.py").read_text(encoding="utf-8")
check("_complex_fallback_for" not in t2s_now and "strcomplexquestionfallbackmodel" not in t2s_now,
      "the escalation has no substitute model any more")
check(openai_key.provider_key("openrouter", "sk-or-" + "s" * 40) == "", "no request key: the server's OpenRouter key is never used")

# 4b. The refusal itself, run from the source of main.py on each combination of keys.
class FakeHTTPException(Exception):
    def __init__(self, status_code, detail):
        self.status_code, self.detail = status_code, detail


class FakeConnection:
    def close(self):
        pass


nsr = {"model_catalogue": mc, "openai_key": openai_key, "t2s": fake_t2s, "HTTPException": FakeHTTPException}
fake_t2s.anthropic_api_key = "sk-ant-" + "s" * 40  # the server's key, which must never count
fake_t2s.openrouter_api_key = ""
for marker in ("_PROVIDER_ENV_KEYS = ", "def _missing_key_providers(", "def _refuse_without_openai_key("):
    start = src.index(marker)
    end = src.index("\n\n\n", start) if marker.startswith("def") else src.index("\n", start)
    exec(src[start:end], nsr)


def refusal(keys, models, emb_default=True):
    openai_key.set_request_key(keys.get("openai", ""))
    openai_key.set_provider_keys({p: k for p, k in keys.items() if p != "openai"})
    emb = models[-1]
    try:
        nsr["_refuse_without_openai_key"](FakeConnection(), "answer", models, strembeddingmodel=emb if emb_default else "")
        return None
    except FakeHTTPException as exc:
        return exc.detail


def resolved(keys):
    setp = {p for p in keys}
    return [mc.default_for(t, setp) for t in ("entity_extraction", "text2sql", "complex", "result_entity", "embeddings")]


for keys, label in (({"openai": KO}, "OpenAI only"), ({"google": KG}, "Google only"),
                    ({"openai": KO, "google": KG}, "OpenAI + Google"), ({"google": KG, "anthropic": KA}, "Google + Anthropic"),
                    ({"openai": KO, "google": KG, "anthropic": KA}, "all three")):
    check(refusal(keys, resolved(keys)) is None, f"{label}, default fields: no refusal")
d = refusal({"anthropic": KA}, resolved({"anthropic": KA}))
check(d and d["error_code"] == "provider_key_required" and d["embeddings_need_one_of"] == ["google", "openai"]
      and d["missing_providers"] == ["openai"], "Anthropic only: provider_key_required, embeddings need Google or OpenAI")
d = refusal({"anthropic": KA}, ["claude-sonnet-5-5", "gpt-6-sol", "text-embedding-3-large"])
check(d and "also need" in d["error"] and "X-OpenAI-Key" in d["error"], "Anthropic only with a GPT model: the message names that key too")
d = refusal({"anthropic": KA}, ["claude-sonnet-5-5", "gemini-embedding-2"], emb_default=False)
check(d and d["missing_providers"] == ["google"] and "embeddings_need_one_of" not in d,
      "explicit Gemini embeddings, Anthropic key only: Google is missing, no one-of")
check(refusal({"anthropic": KA, "google": KG}, ["claude-opus-5-5", "claude-haiku-5-5", "gemini-embedding-2"], emb_default=False) is None,
      "Claude LLMs + Gemini embeddings with exactly the Anthropic and Google keys: accepted")
d = refusal({"openai": KO}, ["claude-sonnet-5-5", "text-embedding-3-large"])
check(d and d["error_code"] == "provider_key_required" and d["missing_providers"] == ["anthropic"],
      "a Claude model with an OpenAI key only: Anthropic missing (the server key does not count)")
d = refusal({}, resolved({}))
check(d and d["error_code"] == "openai_key_required", "no key at all: openai_key_required, as today's clients expect")
openai_key.set_request_key("")
openai_key.set_provider_keys({})
mcp_src = (ROOT / "mcp_auth.py").read_text(encoding="utf-8")
check('MCP_OWNER_ANTHROPIC_KEY = os.getenv("MCP_OWNER_ANTHROPIC_KEY"' in mcp_src
      and 'headers["X-Anthropic-Key"] = mcp_auth.MCP_OWNER_ANTHROPIC_KEY' in src, "MCP sql_search sends the owner's Anthropic key")
check(src.count("key_providers=openai_key.request_providers(),") == 4, "every response says which providers' keys came")
check('@app.get("/models"' in src, "GET /models exists")

print()
if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("All checks passed")
