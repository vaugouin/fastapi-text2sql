#!/usr/bin/env python3
r"""Fill the SQL cache with the sample questions it does not hold yet.

A visitor without a provider key is only shown the samples the exact cache answers
(GET /samples?cached=true). The cache is scoped by API version, so it starts empty after a version
bump, and new samples arrive with the daily copy of the evaluations. This script asks the missing
questions once, with YOUR OpenAI key: the API then stores their SQL as for any other question.

Without --run it only lists what is missing: no question is asked and nothing is billed.

Standard library only. On the server, run it in a throwaway container of an API image, after typing
the key alone on its line (read -rs OPENAI_API_KEY && export OPENAI_API_KEY):

    docker run --rm --network host -e OPENAI_API_KEY \
      -v ~/docker/fastapi-text2sql-brown/maintenance/fill-samples-cache.py:/fill.py:ro \
      -v ~/docker/t2s-front/.env:/front.env:ro fastapi-text2sql-brown-app \
      python /fill.py --front-env /front.env --api http://127.0.0.1:8189 --run --limit 5

The address of the API and its access key come from the .env of the front (--front-env). The OpenAI
key is read from the environment only, never from that file, and never printed.

The samples asked are those of GET /samples?passing=true, what the public home page lists; with
--set showcase, those of GET /samples?set=showcase, what the voice agent shows. Some can
stay missing after a run: the API caches neither an empty first page, nor a question under an open
thumbs down, nor a bare title or name the stronger model had to date, nor an answer that dropped what
was asked. The script prints the reason of each refusal and the front keeps those questions hidden.
Bare identifiers (tt0033467) are never asked: the API answers them without a model and never caches
them. A sample whose text differs from a cached one only by case or accents ("Spine", "spine") is
answered from that row, for free, and nothing is stored under its own text, which the list of samples
requires: it is asked a second time without reading the cache, so that its exact text is stored.
--skip-file remembers the refused questions, so that a later run does not pay for them again.
--only "some words" asks just the missing samples whose text contains these words, even those the
skip file lists: the way to ask one question again without paying for every known refusal. Repeat it
to ask several.
"""
import argparse
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor


def read_env(path):
    values = {}
    with open(os.path.expanduser(path), encoding="utf-8") as handle:
        for line in handle:
            if "=" in line and not line.lstrip().startswith("#"):
                name, value = line.strip().split("=", 1)
                values[name] = value.strip().strip("\"'")
    return values


def text_questions(categories):
    """The text samples of the tree, each once, in display order."""
    found = {}
    for category in categories or []:
        for question in text_questions(category.get("categories")):
            found[question] = True
        for sample in category.get("samples") or []:
            if sample.get("INPUT_KIND") != "image" and (sample.get("QUESTION") or "").strip():
                found[sample["QUESTION"]] = True
    return list(found)


class Api:
    def __init__(self, base, headers, sample_set="sample"):
        self.base, self.headers, self.sample_set = base.rstrip("/"), headers, sample_set

    def call(self, path, payload=None, extra=None, timeout=120):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base + path, data=data,
            headers={**self.headers, "Content-Type": "application/json", **(extra or {})})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read())
            except ValueError:
                return exc.code, {}
        except (OSError, ValueError) as exc:
            return 0, {"error": type(exc).__name__}

    def samples(self, language, cached):
        # The voice agent's wall lists its set whatever the evaluation state: same list here.
        passing = "true" if self.sample_set == "sample" else "false"
        query = urllib.parse.urlencode({"ui_language": language, "set": self.sample_set, "passing": passing, "simulate": "false",
                                        "cached": "true" if cached else "false"})
        status, answer = self.call("/samples?" + query)
        if status != 200:
            sys.exit(f"GET /samples answered {status}")
        # An API that predates the parameter ignores it and lists everything: nothing would look missing.
        if "cached_only" not in answer:
            sys.exit("This API does not know GET /samples?cached=true: update it first.")
        return text_questions(answer.get("categories"))

    def missing(self, language):
        served = set(self.samples(language, True))
        every = self.samples(language, False)
        return every, [question for question in every if question not in served]


BARE_ID = re.compile(r"(?:tt|nm)\d+|Q\d+", re.IGNORECASE)


def refusal(answer):
    """Why the API did not cache this answer, "" when it gives no reason."""
    policy = answer.get("complex_retry_cache_policy") or ""
    if policy.startswith("skipped:"):
        return policy[len("skipped:"):]
    if answer.get("error"):
        return "error: " + " ".join(str(answer["error"]).split())[:80]
    texts = [str(m.get("text", "")) for m in answer.get("messages") or [] if isinstance(m, dict)]
    for start, reason in (("Open negative user feedback", "open_feedback"), ("0 rows returned; skipping", "empty_result"),
                          ("The occupation pass was due", "occupation_pass_failed")):
        if any(text.startswith(start) for text in texts):
            return reason
    return "empty_result" if answer.get("result") == [] else ""


def served_by_near_twin(answer):
    """True when the answer comes from the cached row of another spelling (case, accents).

    The API looks a question up by its hash, then by its text under the collation of the table, which
    ignores case and accents; GET /samples?cached=true accepts the exact text only. A question asked
    here is missing from that list, so an exact hit can only be such a neighbour. A rewrite by the
    stronger model also reports an exact hit, that of the rewritten question: it has a cache policy.
    """
    return bool(answer.get("cached_exact_question")) and not answer.get("complex_retry_cache_policy")


def cost_of(answer):
    """Dollars at list prices, 0 when the API gives none."""
    cost = answer.get("llm_cost")
    total = cost.get("total_usd") if isinstance(cost, dict) else None
    return float(total) if isinstance(total, (int, float)) else 0.0


def fill(api, language, questions, key, max_cost, spent, workers):
    """Ask the questions; stop opening new ones once the budget is reached or the key is refused."""
    lock, stop, reasons = threading.Lock(), threading.Event(), {}

    def ask(question):
        if stop.is_set():
            return
        def search(from_cache):
            return api.call("/search/text2sql", {
                "question": question, "page": 1, "ui_language": language,
                "retrieve_from_cache": from_cache, "store_to_cache": True, "complex_question_processing": True,
            }, {"X-OpenAI-Key": key})

        status, answer = search(True)
        cost = cost_of(answer)
        if status == 200 and served_by_near_twin(answer):
            status, answer = search(False)
            cost += cost_of(answer)
        with lock:
            spent[0] += cost
            reasons[question] = refusal(answer) if status == 200 else f"HTTP {status}"
            print(f"  {status} ${spent[0]:.3f} {language} {' '.join(question.split())[:90]}", flush=True)
            if status == 401:
                print("  the key was refused, stopping", flush=True)
                stop.set()
            elif spent[0] >= max_cost:
                print(f"  budget of ${max_cost:.2f} reached, stopping", flush=True)
                stop.set()

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(ask, questions))
    return not stop.is_set(), reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--run", action="store_true", help="ask the missing questions (billed to OPENAI_API_KEY)")
    parser.add_argument("--front-env", default="~/docker/t2s-front/.env")
    parser.add_argument("--api", default="", help="API address (default: the one of the front, seen from the host)")
    parser.add_argument("--lang", choices=("en", "fr", "both"), default="both")
    parser.add_argument("--set", choices=("sample", "showcase"), default="sample",
                        help="sample: the web front's home page (default); showcase: the voice agent's wall and tips")
    parser.add_argument("--limit", type=int, default=0, help="at most this many questions per language")
    parser.add_argument("--max-cost", type=float, default=5.0, help="stop once this many dollars are spent (default 5)")
    parser.add_argument("--workers", type=int, default=2, choices=(1, 2, 3, 4), help="questions at a time")
    parser.add_argument("--skip-file", default="", help="JSON file of the questions already refused (read, then updated)")
    parser.add_argument("--only", action="append", default=[], metavar="TEXT",
                        help="only the missing questions containing TEXT (case ignored), even if the skip file lists them (repeatable)")
    args = parser.parse_args()

    env = read_env(args.front_env)
    # The front runs in a container; on the host the same API answers on the Docker bridge address.
    base = args.api or env.get("TEXT2SQL_API_BLUE_URL", "").replace("host.docker.internal", "172.17.0.1")
    if not base or not env.get("TEXT2SQL_API_KEY_NAME") or not env.get("TEXT2SQL_API_KEY_VALUE"):
        sys.exit("The API address or its access key is missing from " + args.front_env)
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if args.run and not key:
        sys.exit("--run needs your OpenAI key in the environment variable OPENAI_API_KEY.")
    api = Api(base, {env["TEXT2SQL_API_KEY_NAME"]: env["TEXT2SQL_API_KEY_VALUE"], "X-T2S-Client": "cache-fill"}, args.set)

    skipped = {}
    if args.skip_file and os.path.exists(args.skip_file):
        with open(args.skip_file, encoding="utf-8") as handle:
            skipped = json.load(handle)
    spent = [0.0]
    for language in ("en", "fr") if args.lang == "both" else (args.lang,):
        every, missing = api.missing(language)
        print(f"{language}: {len(every)} text samples, {len(every) - len(missing)} in the cache, {len(missing)} missing")
        known = skipped.setdefault(language, {})
        todo = [q for q in missing if not BARE_ID.fullmatch(q.strip()) and (args.only or q not in known)]
        if len(todo) < len(missing):
            print(f"{language}: {len(missing) - len(todo)} left out (bare identifiers, or refused before)")
        if args.only:
            wanted = [" ".join(text.split()).casefold() for text in args.only]
            todo = [q for q in todo if any(text in " ".join(q.split()).casefold() for text in wanted)]
            print(f"{language}: {len(todo)} of them contain the text of --only")
        todo = todo[:args.limit] if args.limit > 0 else todo
        if not args.run:
            for question in todo:
                print("  " + " ".join(question.split())[:140])
            continue
        complete, reasons = fill(api, language, todo, key, args.max_cost, spent, args.workers)
        left = set(api.missing(language)[1])
        # Only the questions really asked: a run stopped by the budget leaves the others for next time.
        asked = [question for question in todo if question in reasons]
        refused = [question for question in asked if question in left]
        print(f"{language}: {len(asked) - len(refused)} added, {len(refused)} of the {len(asked)} asked still missing")
        for question in refused:
            reason = reasons[question] or "no reason given"
            print(f"  not cached [{reason}]: " + " ".join(question.split())[:130])
            # A failed call may pass next time; only a decision of the API is remembered.
            if not reason.startswith(("HTTP", "error", "no reason", "occupation")):
                known[question] = reason
        if args.skip_file:
            with open(args.skip_file, "w", encoding="utf-8") as handle:
                json.dump(skipped, handle, ensure_ascii=False, indent=1)
        if not complete:
            break
    print(f"spent: ${spent[0]:.3f} at list prices" if args.run else "Nothing was asked. Add --run to fill the cache.")


if __name__ == "__main__":
    main()
