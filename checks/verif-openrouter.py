"""Offline check of the OpenRouter route (2026-12-22): open-weight models named <vendor>/<model>.

What it proves, without a server, a database or a network call:
  1. model_catalogue.provider_of: any name with a slash is OpenRouter (qwen/, deepseek/,
     moonshotai/, openai/gpt-oss...), the three direct providers keep their names, "gemma-4" stays
     OpenRouter and "gemma-4-google" stays Google.
  2. _call_chat_llm: a slash name reaches the OpenRouter endpoint with the request's key, the
     cache marker stripped, `reasoning.effort` at the task tier (`low` on the 100 % tasks,
     `medium` on entity identification), an explicit effort honoured, "default" sending none;
     no key on the request raises before any call.
  3. _call_vision_llm: a slash name reaches OpenRouter with the image as a data URL and the strict
     schema plus `require_parameters`; a schema refusal (400, or OpenRouter's 404 "no endpoints
     found") falls back to plain JSON for that model only; any other error is raised.

The functions are read from text2sql.py on disk and run against stand-ins, as in verif-274.py:
importing text2sql would need the database and every SDK.

Run: uv run --no-project checks/verif-openrouter.py
"""
import ast
import base64
import io
import os
import sys
import types
from typing import Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
failures = []


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


# 1. Catalogue ---------------------------------------------------------------------------------
fake_t2s = types.ModuleType("text2sql")
for strname in ("strtext2sqlmodeldefault", "strcomplexquestionmodeldefault",
                "strresultentitymodeldefault", "strvisionmodeldefault"):
    setattr(fake_t2s, strname, "gpt-6-sol")
fake_entity = types.ModuleType("entity")
fake_entity.strentityextractionmodeldefault = "gpt-6-sol"
_saved = {k: sys.modules.get(k) for k in ("text2sql", "entity")}
sys.modules.update({"text2sql": fake_t2s, "entity": fake_entity})
import model_catalogue as mc  # noqa: E402
for k, v in _saved.items():
    if v is None:
        sys.modules.pop(k, None)

for name, want in (("qwen/qwen4-35b-a3b", "openrouter"), ("deepseek/deepseek-v4.1-flash-1214", "openrouter"),
                   ("moonshotai/kimi-k3.1-pro", "openrouter"), ("openai/gpt-oss-120b", "openrouter"),
                   ("google/gemma-4-26b-a4b-it:free", "openrouter"), ("gemma-4", "openrouter"),
                   ("gemma-4-google", "google"), ("gpt-6-sol", "openai"), ("claude-opus-5-5", "anthropic"),
                   ("gemini-3.8-flash", "google"), ("text-embedding-3-large", "openai"), ("mystery", "")):
    check(mc.provider_of(name) == want, f"provider_of({name!r}) == {want!r}")

# 2-3. The code of text2sql.py, read from disk -------------------------------------------------
SOURCE = os.path.join(ROOT, "text2sql.py")
src = io.open(SOURCE, encoding="utf-8").read()
tree = ast.parse(src)
WANTED = {"_OPENROUTER_BASE_URL", "_OPENROUTER_EFFORT_BY_TIER", "_OPENROUTER_EFFORT_VALUES",
          "_DEFAULT_EFFORT_TIER", "_VISION_OPENROUTER_NO_SCHEMA_MODELS",
          "_is_openrouter_model", "_openrouter_client", "_openrouter_reasoning", "_call_chat_llm",
          "_is_structured_outputs_refusal", "_is_openrouter_schema_refusal",
          "_call_vision_llm_openrouter", "_call_vision_llm"}
found = set()
chunks = []
for node in tree.body:
    names = []
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        names = [node.name]
    elif isinstance(node, ast.Assign):
        names = [t.id for t in node.targets if isinstance(t, ast.Name)]
    elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        names = [node.target.id]
    if set(names) & WANTED:
        found.update(set(names) & WANTED)
        chunks.append(ast.get_source_segment(src, node))
check(found == WANTED, f"every piece found in text2sql.py (missing: {sorted(WANTED - found)})")

calls = []


class FakeError(Exception):
    def __init__(self, status_code, text):
        super().__init__(text)
        self.status_code = status_code


class FakeClient:
    """Records each chat.completions.create call; `script` gives the answers in turn."""
    script = []

    def __init__(self, api_key=None, base_url=None):
        self.api_key, self.base_url = api_key, base_url
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        calls.append({"api_key": self.api_key, "base_url": self.base_url, **kwargs})
        answer = FakeClient.script.pop(0) if FakeClient.script else "{}"
        if isinstance(answer, Exception):
            raise answer
        msg = types.SimpleNamespace(content=answer)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=None)


fake_openai = types.SimpleNamespace(OpenAI=FakeClient)
request_keys = {}
fake_key = types.SimpleNamespace(
    provider_key=lambda p, env: request_keys.get(p, ""),
    PROVIDER_HEADERS={"openrouter": "X-OpenRouter-Key", "google": "X-Google-Key"},
    require=lambda: (_ for _ in ()).throw(AssertionError("the OpenAI key must not be asked")),
)
logged = []
space = {
    "Optional": Optional, "openai": fake_openai, "openai_key": fake_key, "base64": base64,
    "openrouter_api_key": "sk-or-SERVER-must-not-be-used", "CACHE_BOUNDARY_MARKER": "<!--CACHE_BOUNDARY-->",
    "_VISION_RESPONSE_SCHEMA": {"type": "object"},
    "_log_openai_cache_usage": lambda r, **kw: logged.append(kw),
}
exec(compile("\n\n".join(chunks), SOURCE, "exec"), space)
chat = space["_call_chat_llm"]
vision = space["_call_vision_llm"]

# 2. Text
request_keys["openrouter"] = "sk-or-REQUEST"
FakeClient.script = ["SELECT 1"]
out = chat(model="qwen/qwen4-35b-a3b", system_prompt="S", user_prompt="static<!--CACHE_BOUNDARY-->q",
           temperature=0, cache_label="text2sql")
c = calls[-1]
check(out == "SELECT 1", "text: the answer comes back")
check(c["base_url"] == "https://openrouter.ai/api/v1", "text: OpenRouter endpoint")
check(c["api_key"] == "sk-or-REQUEST", "text: paid with the request's key, never the server's")
check(c["model"] == "qwen/qwen4-35b-a3b", "text: model name sent unchanged")
check(c["messages"][1]["content"] == "staticq", "text: cache marker stripped")
check(c["extra_body"] == {"reasoning": {"effort": "low", "exclude": True}}, "text: text2sql at effort low")
check(logged and logged[-1].get("provider") == "openrouter", "text: usage logged as provider=openrouter")

chat(model="moonshotai/kimi-k3.1-pro", system_prompt="S", user_prompt="q", temperature=0,
     cache_label="complex_question")
check(calls[-1]["extra_body"]["reasoning"]["effort"] == "medium", "text: entity identification at medium")
chat(model="deepseek/deepseek-v4.1-flash-1214", system_prompt="S", user_prompt="q", temperature=0,
     cache_label="text2sql", reasoning_effort="high")
check(calls[-1]["extra_body"]["reasoning"]["effort"] == "high", "text: an explicit effort is honoured")
chat(model="deepseek/deepseek-v4.1-flash-1214", system_prompt="S", user_prompt="q", temperature=0,
     cache_label="text2sql", reasoning_effort="default")
check(calls[-1]["extra_body"] == {}, "text: 'default' sends no reasoning object")
chat(model="gemma-4", system_prompt="S", user_prompt="q", temperature=0, cache_label="text2sql")
check(calls[-1]["model"] == "google/gemma-4-26b-a4b-it:free", "text: bare gemma-4 still rewritten to OpenRouter")

request_keys.clear()
n = len(calls)
try:
    chat(model="qwen/qwen4-35b-a3b", system_prompt="S", user_prompt="q", temperature=0)
    check(False, "text: no key on the request raises")
except RuntimeError as e:
    check("X-OpenRouter-Key" in str(e) and len(calls) == n, "text: no key raises before any call, naming the header")

# 3. Vision
request_keys["openrouter"] = "sk-or-REQUEST"
img = b"\x89PNG fake"
FakeClient.script = ['{"items": []}']
out = vision(model="qwen/qwen3.8-27b", system_prompt="S", user_prompt="what film?",
             imagebytes=img, media_type="image/png")
c = calls[-1]
part = c["messages"][1]["content"][1]
check(out == '{"items": []}', "vision: the answer comes back")
check(part["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(img).decode(), "vision: image as data URL")
check("detail" not in part["image_url"], "vision: no OpenAI-only detail field")
check(c["response_format"]["type"] == "json_schema" and c["response_format"]["json_schema"]["strict"],
      "vision: strict schema asked")
check(c["extra_body"].get("provider") == {"require_parameters": True}, "vision: require_parameters with the schema")
check(c["extra_body"]["reasoning"]["effort"] == "low", "vision: effort low")

FakeClient.script = [FakeError(404, "No endpoints found that can handle the requested parameters."), '{"items": []}']
out = vision(model="nvidia/nemotron-3.5-super-vl", system_prompt="S", user_prompt="q",
             imagebytes=img, media_type="image/jpeg")
check(out == '{"items": []}' and "response_format" not in calls[-1] and "provider" not in calls[-1]["extra_body"],
      "vision: 404 no endpoints -> plain JSON")
check("nvidia/nemotron-3.5-super-vl" in space["_VISION_OPENROUTER_NO_SCHEMA_MODELS"], "vision: that model remembered")
n = len(calls)
vision(model="nvidia/nemotron-3.5-super-vl", system_prompt="S", user_prompt="q", imagebytes=img, media_type="image/jpeg")
check(len(calls) == n + 1 and "response_format" not in calls[-1], "vision: remembered model goes straight to plain JSON")
FakeClient.script = ['{}']
vision(model="qwen/qwen3.8-27b", system_prompt="S", user_prompt="q", imagebytes=img, media_type="image/png")
check("response_format" in calls[-1], "vision: another model keeps the schema")

FakeClient.script = [FakeError(429, "rate limited")]
try:
    vision(model="qwen/qwen3.8-27b", system_prompt="S", user_prompt="q", imagebytes=img, media_type="image/png")
    check(False, "vision: a 429 is raised")
except FakeError:
    check("qwen/qwen3.8-27b" not in space["_VISION_OPENROUTER_NO_SCHEMA_MODELS"],
          "vision: a 429 is raised and does not drop the schema")

print()
print("All checks passed" if not failures else f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
