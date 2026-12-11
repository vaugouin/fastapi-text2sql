#!/usr/bin/env python3
"""Prompt-cache bench: how often does a model actually read the text2sql prefix from cache?

PROMPT-CACHING-010. The 2026-09-27 campaign of gpt-6-sol on text2sql read nothing from cache on
57 % of its calls, at about ten requests a minute, where gpt-4o reads 98.7 % of the same prefix
at the same pace. On gpt-5.6 and later a miss is not just an uncached token: the prefix is
written to cache at 1.25 times the input price. At that miss rate Sol costs what gpt-4o costs,
and the whole saving of the GPT-6 line depends on this one number. This bench measures it, and
nothing else, without the API server, the database or the evaluator.

What it sends is what production sends for the text2sql task: the same system prompt, the same
`data/text_to_sql.md` template with its 25 K-token static prefix, a real anonymized question in
the dynamic tail, and the same sampling rule (temperature 0 for gpt-4o, reasoning_effort low for
GPT-6). Output is not capped by default, like production (`--output-cap` adds one; it does
not change caching, tested 2026-09-29).

READ THIS BEFORE TRUSTING A HIT RATE. On gpt-5.6 and later the implicit cache only reuses an
IDENTICAL full prompt (FASTAPI-TEXT2SQL-304). This bench draws the same questions in the same
order at every run, so a run that re-sends questions already sent within 30 minutes hits, and a
run on new questions misses: that, not the output cap nor any provider "streak", is what the
2026-09-28/29 runs measured. To measure the production cache, use questions never sent before.

Arms run INTERLEAVED, one call of each arm in turn, so the time of day (OpenAI load, which the
Sol campaign showed moving the hit rate from 9 % to 69 % from one hour to the next) hits every
arm alike. An arm is `model:key` or `model:nokey`, optionally `:en` / `:fr` for the value put in
`{ui_language}` (default en); `key` sends `prompt_cache_key`, the routing hint the API now sends
by default. Alternating `:en` and `:fr` arms reproduces what a two-language campaign sends.

Usage:
  uv run --no-project --with openai --with python-dotenv checks/bench-prompt-cache.py \\
      --arms gpt-6-sol:nokey,gpt-6-sol:key,gpt-4o:key --n 30 --rpm 10 --out checks/data/bench/pc-YYYYMMDD.json

CLAUDE ARMS (PROMPT-CACHING-011, 2026-12-11). An arm whose model starts with `claude-` goes to
the Anthropic Messages API exactly as production sends it: the static prefix before
<!--CACHE_BOUNDARY--> carries a `cache_control` breakpoint, the question tail does not, effort
`low`, max_tokens 16000. The second field is the cache lifetime instead of the routing key:
`5m` (production today) or `1h` (Anthropic's 1-hour cache, written at 2 x input instead of
1.25 x: it pays when the same prefix is read more than five minutes after the last read, the
open question of production traffic at a few questions an hour). `--rpm` far below 12 per
arm (one call every 5 minutes or more) is how the bench shows the 5-minute cache expiring.

  uv run --no-project --with anthropic --with openai --with python-dotenv checks/bench-prompt-cache.py \\
      --arms claude-opus-5-5:5m:en,claude-opus-5-5:5m:fr,claude-sonnet-5-5:5m,claude-haiku-5-5:5m --n 20 --rpm 6

`--batch` sends the Claude arms through the Message Batches API instead (half price, no
latency figure): every request of an arm in one batch, with the same breakpoint. Anthropic
only promises cache hits "on a best-effort basis" in a batch (30 to 98 % in its docs), and
with a 50 K-token prefix the hit rate decides whether a batch bench is cheaper than live
calls at all, so this mode measures it before any large batch is sent.

Reads OPENAI_API_KEY and ANTHROPIC_API_KEY from the repository .env. Prints a per-arm table: calls, share of calls
served from cache (>= 90 % of the prompt cached), cached share of all prompt tokens, cache-write
tokens, and the cost of the arm at list prices.
"""
import argparse
import glob
import json
import os
import statistics
import sys
import time

from dotenv import load_dotenv
import openai

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
load_dotenv(os.path.join(REPO, ".env"))
EXPORTS_DIR = os.environ.get("TEXT2SQL_EVAL_EXPORT_DIR") or os.path.join(os.path.dirname(REPO), "shared_data", "text2sql-eval")

SYSTEM_PROMPT = "You are a MariaDB SQL query generator. Respond only with the JSON content, no explanations."
CACHE_BOUNDARY_MARKER = "<!--CACHE_BOUNDARY-->"

# Per million tokens: uncached input, cached input, cache write, output.
# GPT-6 Sol and Luna: OpenAI model pages, read 2026-09-26/27; writes at 1.25x input from gpt-5.6 on.
# gpt-4o: NOT recorded in the repo, public list price assumed; no cache-write charge before gpt-5.6.
PRICES = {
    "gpt-6-sol": (2.00, 0.20, 2.50, 10.00),
    "gpt-6-luna": (0.10, 0.01, 0.125, 0.50),
    "gpt-4o": (2.50, 1.25, 2.50, 10.00),
    # Anthropic pricing page, read 2026-12-11. Cache write here is the 5-minute rate (1.25 x input);
    # a 1-hour write is billed 2 x input, see cost(). Haiku 5.5: prompts up to 100,000 tokens.
    "claude-opus-5-5": (4.00, 0.20, 5.00, 20.00),
    "claude-sonnet-5-5": (2.00, 0.10, 2.50, 10.00),
    "claude-haiku-5-5": (0.10, 0.01, 0.125, 0.50),
    "claude-fable-5-2": (8.00, 0.20, 10.00, 40.00),
}
BATCH_FACTOR = 0.5


def load_questions(limit):
    """Real anonymized questions from the latest execution exports, deduplicated, in bank order."""
    seen, out = set(), []
    for folder in sorted(glob.glob(os.path.join(EXPORTS_DIR, "evaluation_execution", "001.001.019_en_*"))):
        for f in sorted(glob.glob(os.path.join(folder, "*.json"))):
            try:
                o = (json.load(open(f, encoding="utf-8")).get("api_output") or {})
            except Exception:
                continue
            q = (o.get("question_anonymized") or o.get("question") or "").strip()
            if q and q not in seen:
                seen.add(q)
                out.append(q)
            if len(out) >= limit:
                return out
    return out


OUTPUT_CAP = False


def sampling_kwargs(model):
    if model.startswith("gpt-6") or model.startswith("gpt-5") or model.startswith("o"):
        return {"reasoning_effort": "low", **({"max_completion_tokens": 400} if OUTPUT_CAP else {})}
    return {"temperature": 0, **({"max_tokens": 200} if OUTPUT_CAP else {})}


def one_call(client, template, model, key, question, lang="en"):
    prompt = template.replace("{user_question}", question).replace("{ui_language}", lang)
    prompt = prompt.replace(CACHE_BOUNDARY_MARKER, "")
    kwargs = sampling_kwargs(model)
    if key:
        kwargs["extra_body"] = {"prompt_cache_key": "t2s-text2sql"}
    t0 = time.time()
    r = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}],
        **kwargs,
    )
    u = r.usage
    d = getattr(u, "prompt_tokens_details", None)
    od = getattr(u, "completion_tokens_details", None)
    return {
        "model": model, "key": key, "lang": lang, "question": question, "t": time.strftime("%H:%M:%S"),
        "latency": round(time.time() - t0, 2),
        "prompt_tokens": u.prompt_tokens,
        "cached_tokens": (getattr(d, "cached_tokens", 0) or 0) if d else 0,
        "cache_write_tokens": (getattr(d, "cache_write_tokens", 0) or 0) if d else 0,
        "completion_tokens": u.completion_tokens,
        "reasoning_tokens": (getattr(od, "reasoning_tokens", 0) or 0) if od else 0,
    }


def claude_params(template, model, ttl, question, lang="en"):
    """The production text2sql request for a Claude model (text2sql._build_anthropic_user_content)."""
    prompt = template.replace("{user_question}", question).replace("{ui_language}", lang)
    control = {"type": "ephemeral"} if ttl == "5m" else {"type": "ephemeral", "ttl": "1h"}
    if CACHE_BOUNDARY_MARKER in prompt:
        static_prefix, dynamic_suffix = prompt.split(CACHE_BOUNDARY_MARKER, 1)
        content = [{"type": "text", "text": static_prefix, "cache_control": control},
                   {"type": "text", "text": dynamic_suffix}]
    else:
        content = prompt
    return {"model": model, "max_tokens": 16000, "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": content}],
            "output_config": {"effort": "low"}}


def claude_row(usage, model, ttl, lang, question, latency):
    read = getattr(usage, "cache_read_input_tokens", 0) or 0
    write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    return {
        "model": model, "key": ttl, "lang": lang, "question": question, "t": time.strftime("%H:%M:%S"),
        "latency": latency,
        # Anthropic reports the three parts apart; prompt_tokens is their sum, as OpenAI counts it.
        "prompt_tokens": (usage.input_tokens or 0) + read + write,
        "cached_tokens": read,
        "cache_write_tokens": write,
        "completion_tokens": usage.output_tokens or 0,
        "reasoning_tokens": 0,
    }


def one_call_claude(aclient, template, model, ttl, question, lang="en"):
    t0 = time.time()
    m = aclient.messages.create(**claude_params(template, model, ttl, question, lang))
    return claude_row(m.usage, model, ttl, lang, question, round(time.time() - t0, 2))


def run_batch(aclient, template, arms, questions):
    """One Message Batch per Claude arm, all submitted at once, then polled to the end."""
    import anthropic  # noqa: F401  (the client is already built; import kept for the types)
    batches = {}
    for model, ttl, lang in arms:
        reqs = [{"custom_id": f"q{i:04d}", "params": claude_params(template, model, ttl, q, lang)}
                for i, q in enumerate(questions)]
        b = aclient.messages.batches.create(requests=reqs)
        batches[(model, ttl, lang)] = b.id
        print(f"  batch {b.id}: {model} {ttl} {lang}, {len(reqs)} requests")
    rows = []
    pending = dict(batches)
    while pending:
        time.sleep(30)
        for arm, bid in list(pending.items()):
            b = aclient.messages.batches.retrieve(bid)
            if b.processing_status != "ended":
                continue
            del pending[arm]
            model, ttl, lang = arm
            for res in aclient.messages.batches.results(bid):
                if res.result.type != "succeeded":
                    print(f"  {model} {res.custom_id}: {res.result.type}")
                    continue
                q = questions[int(res.custom_id[1:])]
                rows.append({**claude_row(res.result.message.usage, model, ttl, lang, q, 0.0), "batch": True})
            print(f"  batch {bid} ended: {b.request_counts}")
    return rows


def cost(rows, model):
    p_in, p_cached, p_write, p_out = PRICES.get(model, PRICES["gpt-6-sol"])
    total = 0.0
    for r in rows:
        uncached = r["prompt_tokens"] - r["cached_tokens"]
        write = min(r["cache_write_tokens"], uncached)
        p_w = 2 * p_in if r.get("key") == "1h" else p_write
        c = ((uncached - write) * p_in + write * p_w + r["cached_tokens"] * p_cached
             + r["completion_tokens"] * p_out) / 1e6
        total += c * (BATCH_FACTOR if r.get("batch") else 1.0)
    return total


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--arms", default="gpt-6-sol:nokey,gpt-6-sol:key,gpt-4o:key")
    ap.add_argument("--n", type=int, default=30, help="Calls per arm.")
    ap.add_argument("--rpm", type=float, default=10.0, help="Calls per minute PER ARM.")
    ap.add_argument("--out", default=None)
    ap.add_argument("--output-cap", action="store_true",
                    help="Cap the output (max_completion_tokens 400 / max_tokens 200). Production sends no cap; "
                         "the cap does not change caching (tested 2026-09-29).")
    ap.add_argument("--same-question", action="store_true",
                    help="Repeat the first question: the whole prompt is identical from call to call.")
    ap.add_argument("--batch", action="store_true",
                    help="Send the Claude arms through the Message Batches API (OpenAI arms are refused).")
    args = ap.parse_args()
    global OUTPUT_CAP
    OUTPUT_CAP = args.output_cap

    arms = []
    for a in args.arms.split(","):
        parts = a.strip().split(":")
        model = parts[0]
        k = parts[1] if len(parts) > 1 else "key"
        lang = parts[2] if len(parts) > 2 else "en"
        if model.startswith("claude-"):
            ttl = k if k in ("5m", "1h") else "5m"
            arms.append((model, ttl, lang))
        else:
            arms.append((model, k != "nokey", lang))
    template = open(os.path.join(REPO, "data", "text_to_sql.md"), encoding="utf-8").read()
    questions = load_questions(args.n)
    if args.same_question and questions:
        questions = [questions[0]] * args.n
    if len(questions) < args.n:
        sys.exit(f"only {len(questions)} questions found in {EXPORTS_DIR}/evaluation_execution; need {args.n}")
    client = openai.OpenAI(api_key=os.getenv("OPENAI_API_KEY")) if any(
        not m.startswith("claude-") for m, _, _ in arms) else None
    aclient = None
    if any(m.startswith("claude-") for m, _, _ in arms):
        import anthropic
        aclient = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    if args.batch:
        if client is not None:
            sys.exit("--batch takes Claude arms only")
        rows = run_batch(aclient, template, arms, questions[:args.n])
        report(arms, rows, args.out)
        return

    gap = 60.0 / (args.rpm * len(arms))
    print(f"{len(arms)} arms x {args.n} calls, {args.rpm:g}/min per arm, one call every {gap:.1f} s")
    rows = []
    for i in range(args.n):
        for model, key, lang in arms:
            t0 = time.time()
            try:
                if model.startswith("claude-"):
                    r = one_call_claude(aclient, template, model, key, questions[i], lang)
                else:
                    r = one_call(client, template, model, key, questions[i], lang)
                rows.append(r)
                ratio = r["cached_tokens"] / r["prompt_tokens"] if r["prompt_tokens"] else 0
                tag = key if isinstance(key, str) else ('key  ' if key else 'nokey')
                print(f"  {i+1:3d} {model:11s} {tag:5s} {lang} cached {ratio:6.1%} "
                      f"write {r['cache_write_tokens']:6d} out {r['completion_tokens']:4d} {r['latency']:5.1f}s")
            except Exception as e:
                print(f"  {i+1:3d} {model:11s} {str(key):5s} ERROR {str(e)[:200]}")
                if i == 0:
                    sys.exit("first call failed, aborting before spending")
            time.sleep(max(0.0, gap - (time.time() - t0)))

    report(arms, rows, args.out)


def report(arms, rows, out):
    print(f"\n{'arm':26s} {'calls':>5s} {'served from cache':>18s} {'cached tokens':>14s} "
          f"{'cache writes':>13s} {'median latency':>15s} {'cost':>8s} {'per 1,000':>10s}")
    for model, key, lang in arms:
        rs = [r for r in rows if r["model"] == model and r["key"] == key and r["lang"] == lang]
        if not rs:
            continue
        hits = sum(1 for r in rs if r["prompt_tokens"] and r["cached_tokens"] / r["prompt_tokens"] >= 0.9)
        ptok = sum(r["prompt_tokens"] for r in rs)
        ctok = sum(r["cached_tokens"] for r in rs)
        wtok = sum(r["cache_write_tokens"] for r in rs)
        c = cost(rs, model)
        tag = key if isinstance(key, str) else ('key' if key else 'nokey')
        print(f"{model + ':' + tag + ':' + lang:26s} {len(rs):5d} {hits:9d} ({hits/len(rs):5.1%}) "
              f"{(ctok/ptok if ptok else 0):13.1%} {wtok:13d} {statistics.median(r['latency'] for r in rs):14.1f}s "
              f"${c:7.3f} ${c/len(rs)*1000:8.2f}")
    print("\nThe first call of each arm is a write by construction. Prices: see PRICES; gpt-4o's is assumed.")
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        json.dump(rows, open(out, "w", encoding="utf-8"), indent=1)
        print(f"Per-call rows written to {out}")


if __name__ == "__main__":
    main()
