"""Offline check of the Gemini thinking levels (text2sql.py, 2026-12-22).

What it proves, without a network call:
  1. Each task gets the level of its tier: `low` on gemini-3.8-flash and Gemini 4 for the
     cheapest tasks (they refuse `minimal`), `minimal` on the models that accept it, `medium`
     for complex_question.
  2. No Gemini text model of model_catalogue.py is ever sent a level Google lists as refused.
  3. Overrides: a Gemini level is honoured (`minimal` degrades to `low` where refused),
     "default" sends nothing, an OpenAI value such as "none" falls back to the tier.
  4. Gemma and non-Gemini models get no level.
  5. text2sql.py (source): both generate_content calls of _gemini_generate carry
     thinking_config, and the chat path passes reasoning_effort through.

Run: uv run --no-project checks/verif-gemini-thinking.py
"""
import ast
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
failures = []


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


# text2sql.py imports the whole stack (database, ChromaDB): take only the pieces under test.
src = (ROOT / "text2sql.py").read_text(encoding="utf-8")
tree = ast.parse(src)
wanted = {"_DEFAULT_EFFORT_TIER", "_GEMINI_EFFORT_BY_TIER", "_GEMINI_MINIMAL_PREFIXES",
          "_GEMINI_THINKING_LEVELS", "_gemini_thinking_level"}
ns = {"Optional": Optional}
for node in tree.body:
    names = ({t.id for t in node.targets if isinstance(t, ast.Name)} if isinstance(node, ast.Assign)
             else {node.name} if isinstance(node, ast.FunctionDef) else set())
    if names & wanted:
        exec(compile(ast.Module(body=[node], type_ignores=[]), "text2sql.py", "exec"), ns)
level = ns["_gemini_thinking_level"]

# model_catalogue.py imports entity.py (RapidFuzz): read the list from its source instead.
GEMINI_TEXT_MODELS = next(
    ast.literal_eval(n.value) for n in ast.parse((ROOT / "model_catalogue.py").read_text(encoding="utf-8")).body
    if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "GEMINI_TEXT_MODELS" for t in n.targets))

# Google's thinking guide, read 2026-12-22: levels each model refuses.
REFUSED = {"gemini-3.8-flash": {"minimal"}, "gemini-4-": {"minimal"}, "gemini-3.1-pro-preview": {"minimal"}}

# 1. Tiers
check(level("gemini-3.8-flash", "entity_extraction") == "low", "3.8 Flash, entity_extraction: low")
check(level("gemini-3.8-flash", "text2sql") == "low", "3.8 Flash, text2sql: low")
check(level("gemini-3.8-flash", "vision_identification") == "low", "3.8 Flash, vision: low")
check(level("gemini-3.5-flash-lite", "result_entity") == "minimal", "3.5 Flash-Lite, result_entity: minimal")
check(level("gemini-3.6-flash", "text2sql") == "minimal", "3.6 Flash, text2sql: minimal")
check(level("gemini-4-neon", "complex_question") == "medium", "Gemini 4 Neon, complex_question: medium")
check(level("gemini-4-neon", "text2sql") == "low", "Gemini 4 Neon, text2sql: low")

# 2. Never a refused level, on any task and any override
for model in GEMINI_TEXT_MODELS:
    refused = next((v for k, v in REFUSED.items() if model.startswith(k)), set())
    sent = {level(model, task, override)
            for task in ("entity_extraction", "text2sql", "result_entity", "complex_question",
                         "vision_identification", "unknown_task")
            for override in (None, "minimal", "low", "none", "default")}
    check(not (sent & refused), f"{model}: never sent {sorted(refused) or 'a refused level'}")

# 3. Overrides
check(level("gemini-3.8-flash", "text2sql", "high") == "high", "override high is honoured")
check(level("gemini-3.8-flash", "text2sql", "minimal") == "low", "override minimal degrades to low on 3.8 Flash")
check(level("gemini-3.6-flash", "text2sql", "minimal") == "minimal", "override minimal kept on 3.6 Flash")
check(level("gemini-3.8-flash", "text2sql", "default") is None, "override default sends nothing")
check(level("gemini-3.8-flash", "complex_question", "none") == "medium", "OpenAI 'none' falls back to the tier")

# 4. Not Gemini
check(level("gemma-4-27b-it", "text2sql") is None, "Gemma: no level")
check(level("gpt-6-sol", "text2sql") is None, "OpenAI model: no level")

# 5. Source
body = src.split("def _gemini_generate", 1)[1].split("\ndef ", 1)[0]
check(body.count("thinking_config=thinking_config") == 2, "both generate_content calls carry thinking_config")
check("_gemini_thinking_level(model_norm, cache_label, reasoning_effort)" in body,
      "_gemini_generate resolves the level from the task")
chat = src.split("def _call_chat_llm", 1)[1].split("\ndef ", 1)[0]
check("reasoning_effort=reasoning_effort)" in chat.split("_gemini_generate(client", 1)[1][:400],
      "the chat path passes reasoning_effort to _gemini_generate")

print()
print("All checks passed" if not failures else f"{len(failures)} check(s) FAILED")
sys.exit(1 if failures else 0)
