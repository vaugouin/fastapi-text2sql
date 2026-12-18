"""Offline check of FASTAPI-TEXT2SQL-451: an expired key ends the request at the first refusal.

No API, no database, no model call. Run from the repository root:

    uv run --no-project checks/verif-451.py

Checks:
1. `_refuse_on_expired_key`, taken from main.py and run with stand-ins: OpenAI's and Google's
   "expired" texts raise 401 with `openai_key_expired` / `provider_key_expired` and close the
   connection; a quota error, a 500, an empty text and a malformed-key text return untouched.
2. main.py calls it right after a failed entity extraction and a failed SQL generation, before
   the fallbacks that would call the models again.
"""

import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

failures = []


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


with open(os.path.join(ROOT, "main.py"), encoding="utf-8") as fh:
    main_src = fh.read()

# 1. The helper, run alone
tree = ast.parse(main_src)
nodes = [n for n in tree.body
         if (isinstance(n, ast.FunctionDef) and n.name == "_refuse_on_expired_key")
         or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "_EXPIRED_KEY_PATTERN" for t in n.targets))]
check(len(nodes) == 2, "main.py defines _EXPIRED_KEY_PATTERN and _refuse_on_expired_key")


class HTTPException(Exception):
    def __init__(self, status_code, detail):
        self.status_code, self.detail = status_code, detail


class _Catalogue:
    @staticmethod
    def provider_of(model):
        return "google" if model.startswith("gemini") else ("anthropic" if model.startswith("claude") else "openai")


class _Keys:
    HEADER_NAME = "X-OpenAI-Key"
    PROVIDER_HEADERS = {"google": "X-Google-Key", "anthropic": "X-Anthropic-Key"}


class _Conn:
    closed = False

    def close(self):
        self.closed = True


ns = {"re": re, "HTTPException": HTTPException, "model_catalogue": _Catalogue, "openai_key": _Keys}
exec(compile(ast.Module(body=nodes, type_ignores=[]), "main.py", "exec"), ns)
refuse = ns["_refuse_on_expired_key"]


def run(text, model="gpt-6-sol"):
    conn = _Conn()
    try:
        refuse(conn, text, model)
    except HTTPException as exc:
        return exc.status_code, exc.detail, conn.closed
    return None, None, conn.closed


s, d, c = run("LLM API call failed: Error code: 401 - Your API key has expired. Create a new API key to continue.")
check(s == 401 and d["error_code"] == "openai_key_expired" and d["expired_providers"] == ["openai"] and c,
      "OpenAI's expired text (entity extraction): 401 openai_key_expired, connection closed")
s, d, c = run("Error: Error code: 401 - Your API key has expired. Create a new API key to continue.")
check(s == 401 and d["error_code"] == "openai_key_expired", "OpenAI's expired text (SQL generation)")
s, d, c = run("400 API key expired. Please renew the API key.", "gemini-4-carbon")
check(s == 401 and d["error_code"] == "provider_key_expired" and d["expired_providers"] == ["google"]
      and "X-Google-Key" in d["error"], "Google's expired text: provider_key_expired, google, its header named")
for text in ("Error code: 429 - Rate limit reached", "Error code: 500 - server error", "",
             "Error code: 401 - Incorrect API key provided: sk-proj-***", None):
    s, d, c = run(text)
    check(s is None and not c, f"not an expired key, left alone: {text!r}")

# 2. Where it is called
i_extract = main_src.find("_refuse_on_expired_key(connection, entity_extraction['error'], strentityextractionmodel)")
i_fallback = main_src.find("input_text_anonymized = input_text  # Use original question as fallback")
check(0 < i_extract < i_fallback, "called after a failed entity extraction, before the fallback without anonymization")
i_sql = main_src.find("_refuse_on_expired_key(connection, error_text2sql, strtext2sqlmodel)")
check(i_sql > 0, "called after a failed SQL generation")

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
