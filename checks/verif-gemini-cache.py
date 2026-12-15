"""Offline check of the Gemini explicit cache (gemini_cache.py, 2026-12-15).

What it proves, without a network call:
  1. Only Gemini 3 models are cached, and only a prefix over Google's 4,096-token floor.
  2. The first call creates the cache and reports its write and storage; the next calls reuse
     it without any Google call; past half of the TTL it is extended, once.
  3. Two keys, two models or two prompt versions get distinct caches; the key itself is never
     kept in the registry, only a hash.
  4. A refused creation is not retried for an hour (a transient one, two minutes);
     forget() drops a cache Google no longer honours.
  5. llm_costs: a creation is priced at the input rate, storage per token-hour, and the
     3.8 Flash storage rate doubles on 2027-01-01 with the rest of its row.
  6. text2sql.py (source): the chat and vision Gemini paths both go through _gemini_generate,
     which leaves system_instruction out of a cached call.

Run: uv run --no-project checks/verif-gemini-cache.py
"""
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
failures = []


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


import gemini_cache as gc  # noqa: E402
import llm_costs  # noqa: E402


class FakeTypes:
    class CreateCachedContentConfig(dict):
        def __init__(self, **kw):
            super().__init__(**kw)

    class UpdateCachedContentConfig(dict):
        def __init__(self, **kw):
            super().__init__(**kw)

    class Content(dict):
        def __init__(self, **kw):
            super().__init__(**kw)

    class Part(dict):
        def __init__(self, **kw):
            super().__init__(**kw)


class FakeCaches:
    def __init__(self, refuse=None):
        self.created, self.updated, self.refuse = [], [], refuse

    def create(self, model, config):
        if self.refuse:
            raise self.refuse
        self.created.append((model, config))
        usage = types.SimpleNamespace(total_token_count=50_000)
        return types.SimpleNamespace(name=f"cachedContents/{len(self.created)}", usage_metadata=usage)

    def update(self, name, config):
        self.updated.append((name, config))


def client(refuse=None):
    return types.SimpleNamespace(caches=FakeCaches(refuse))


SYSTEM = "rules " * 100
BIG = "schema " * 4000           # about 7,000 estimated tokens, over the floor
SMALL = "short prompt " * 200    # about 650, under it
KEY_A, KEY_B = "a" * 39, "b" * 39


def get(c, model="gemini-3.8-flash", key=KEY_A, prefix=BIG, system=SYSTEM):
    return gc.get(c, FakeTypes, model=model, api_key=key, system_prompt=system,
                  static_prefix=prefix, label="text2sql")


# 1. Scope
c = client()
check(get(c, model="gemini-4-neon")[0] is None and not c.caches.created, "Gemini 4: no explicit cache")
check(get(c, prefix=SMALL)[0] is None and not c.caches.created, "prefix under 4,096 tokens: no cache")
check(get(c, key="")[0] is None, "no key: no cache")

# 2. Create, reuse, extend
gc._registry.clear()
c = client()
name, acct = get(c)
check(name == "cachedContents/1" and acct["event"] == "created", "first call creates the cache")
check(acct["write_tokens"] == 50_000, "creation reports the tokens Google stored")
check(abs(acct["storage_token_hours"] - 50_000 * gc.TTL_SECONDS / 3600) < 1e-6,
      "creation reports one TTL of storage")
cfg = c.caches.created[0][1]
check(cfg["system_instruction"] == SYSTEM and cfg["ttl"] == f"{gc.TTL_SECONDS}s",
      "the system prompt and the TTL go into the cache")
name2, acct2 = get(c)
check(name2 == name and acct2["event"] == "hit" and len(c.caches.created) == 1
      and acct2["write_tokens"] == 0 and acct2["storage_token_hours"] == 0, "second call reuses it, at no extra cost")
entry = next(iter(gc._registry.values()))
entry["expires"] -= gc.TTL_SECONDS * 0.6
_, acct3 = get(c)
check(acct3["event"] == "extended" and len(c.caches.updated) == 1, "past half the TTL, the cache is extended")
check(acct3["storage_token_hours"] > 0, "the extension reports the storage it buys")
_, acct4 = get(c)
check(acct4["event"] == "hit" and len(c.caches.updated) == 1, "extended once, not on every call")

# 3. Separation, and no key in the registry
get(c, key=KEY_B)
get(c, model="gemini-3.6-flash")
get(c, prefix=BIG + "edited by the hot reload")
check(len(c.caches.created) == 4, "another key, model or prompt version gets its own cache")
check(not any(KEY_A in k or KEY_B in k for k in gc._registry), "the registry holds a hash, never the key")

# 4. Refusals and forget
gc._registry.clear()
gc._failed.clear()
c = client(refuse=ValueError("400 INVALID_ARGUMENT: too few tokens"))
name, acct = get(c)
check(name is None, "a refused creation falls back to the plain call")
check("creation refused" in acct["event"] and "too few tokens" in acct["event"],
      "the refusal and Google's reason reach the request log (event), not only stdout")
c.caches.refuse = None
name, acct = get(c)
check(name is None and not c.caches.created, "and is not retried within the hour")
check(acct["event"].startswith("paused") and "too few tokens" in acct["event"],
      "a paused call says why in the request log")
gc._failed.clear()
name, _ = get(c)
gc.forget(name)
check(not gc._registry, "forget() drops a cache Google no longer honours")
created_before = len(c.caches.created)
check(get(c)[0] is None and len(c.caches.created) == created_before,
      "and pauses its key, so a cache refused for good is not recreated on every request")
gc._failed.clear()
gc._registry.clear()
before = time.time()
get(client(refuse=type("ClientError", (Exception,), {})("429 RESOURCE_EXHAUSTED")))
check(max(gc._failed.values()) - before <= gc._TRANSIENT_RETRY_AFTER + 1, "a 429 is transient, not an hour off")
check(len(gc._stripes) == 64 and not hasattr(gc, "_locks"), "a fixed pool of locks, never replaced")
err = type("ServiceUnavailable", (Exception,), {})("503")
gc._failed.clear()
gc._registry.clear()
before = time.time()
get(client(refuse=err))
key = next(iter(gc._failed))
check(gc._failed[key] - before <= gc._TRANSIENT_RETRY_AFTER + 1, "a transient refusal retries after two minutes")

# 5. Prices
entry = {"model": "gemini-3.8-flash", "prompt_tokens": 50_000 + 60_000, "cached_tokens": 50_000,
         "cache_write_tokens": 50_000, "completion_tokens": 1_000, "cache_storage_token_hours": 12_500.0}
price = llm_costs.price_for("gemini-3.8-flash")
expected = (10_000 * price["input"] + 50_000 * price["cached"] + 50_000 * price["cache_write"]
            + 1_000 * price["output"] + 12_500 * price["storage_hour"]) / 1e6
check(abs(llm_costs.task_cost_usd(entry) - expected) < 1e-12, "write, read, storage and output are all priced")
row = llm_costs.PRICES["gemini-3.8-flash"]
check(row["storage_hour"] == 0.50 and row["after"]["storage_hour"] == 1.00,
      "3.8 Flash storage: $0.50, then $1.00 from 2027-01-01")
check(all("storage_hour" not in llm_costs.PRICES[m] for m in ("gemini-4-neon", "gemini-4-carbon")),
      "no storage price on Gemini 4 (no explicit cache there)")

# 6. Source
src = (ROOT / "text2sql.py").read_text(encoding="utf-8")
check(src.count("= _gemini_generate(client") == 2, "chat and vision Gemini paths both use _gemini_generate")
body = src.split("def _gemini_generate", 1)[1].split("\ndef ", 1)[0]
cached_call = body.split("if strcachename:", 1)[1].split("except", 1)[0]
check("system_instruction" not in cached_call and "cached_content=strcachename" in cached_call,
      "a cached call carries cached_content and no system_instruction")
check("import gemini_cache" in src, "text2sql imports gemini_cache")
check(gc.API_VERSION == "v1beta", "the cache path talks to v1beta (v1 has no cachedContents: 404)")
check("api_version=gemini_cache.API_VERSION" in body and "cache_client.models.generate_content" in body
      and "gemini_cache.get(cache_client" in body,
      "creation, extension and the cached call all go through the v1beta client")

print()
print("All checks passed" if not failures else f"{len(failures)} check(s) FAILED")
sys.exit(1 if failures else 0)
