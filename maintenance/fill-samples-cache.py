#!/usr/bin/env python3
"""Fill the SQL cache with the sample questions it does not hold yet.

A visitor without a provider key is only shown the samples the exact cache answers
(GET /samples?cached=true). The cache is scoped by API version, so it starts empty after a version
bump, and new samples arrive with the daily copy of the evaluations. This script asks the missing
questions once, with YOUR OpenAI key: the API then stores their SQL as for any other question.

Without --run it only lists what is missing: no question is asked and nothing is billed.

    # on the server, standard library only
    python3 maintenance/fill-samples-cache.py
    read -rs OPENAI_API_KEY && export OPENAI_API_KEY      # typed, so it stays out of the history
    python3 maintenance/fill-samples-cache.py --run --limit 5
    python3 maintenance/fill-samples-cache.py --run --max-cost 5

The address of the API and its access key come from the .env of the front (--front-env). The OpenAI
key is read from the environment only, never from that file, and never printed.

The samples asked are those of GET /samples?passing=true, what the public home page lists. Some can
stay missing after a run: the API caches neither an empty first page, nor a question under an open
thumbs down, nor an answer whose stronger-model rewrite added a year or dropped what was asked. Asking
them again would pay for nothing, so the script names them and the front keeps them hidden.
"""
import argparse
import json
import os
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
    def __init__(self, base, headers):
        self.base, self.headers = base.rstrip("/"), headers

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
        query = urllib.parse.urlencode({"ui_language": language, "passing": "true", "simulate": "false",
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


def cost_of(answer):
    """Dollars at list prices, 0 when the API gives none."""
    cost = answer.get("llm_cost")
    total = cost.get("total_usd") if isinstance(cost, dict) else None
    return float(total) if isinstance(total, (int, float)) else 0.0


def fill(api, language, questions, key, max_cost, spent, workers):
    """Ask the questions; stop opening new ones once the budget is reached or the key is refused."""
    lock, stop = threading.Lock(), threading.Event()

    def ask(question):
        if stop.is_set():
            return
        status, answer = api.call("/search/text2sql", {
            "question": question, "page": 1, "ui_language": language,
            "retrieve_from_cache": True, "store_to_cache": True, "complex_question_processing": True,
        }, {"X-OpenAI-Key": key})
        with lock:
            spent[0] += cost_of(answer)
            print(f"  {status} ${spent[0]:.3f} {language} {' '.join(question.split())[:90]}", flush=True)
            if status == 401:
                print("  the key was refused, stopping", flush=True)
                stop.set()
            elif spent[0] >= max_cost:
                print(f"  budget of ${max_cost:.2f} reached, stopping", flush=True)
                stop.set()

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(ask, questions))
    return not stop.is_set()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--run", action="store_true", help="ask the missing questions (billed to OPENAI_API_KEY)")
    parser.add_argument("--front-env", default="~/docker/t2s-front/.env")
    parser.add_argument("--api", default="", help="API address (default: the one of the front, seen from the host)")
    parser.add_argument("--lang", choices=("en", "fr", "both"), default="both")
    parser.add_argument("--limit", type=int, default=0, help="at most this many questions per language")
    parser.add_argument("--max-cost", type=float, default=5.0, help="stop once this many dollars are spent (default 5)")
    parser.add_argument("--workers", type=int, default=2, choices=(1, 2, 3, 4), help="questions at a time")
    args = parser.parse_args()

    env = read_env(args.front_env)
    # The front runs in a container; on the host the same API answers on the Docker bridge address.
    base = args.api or env.get("TEXT2SQL_API_BLUE_URL", "").replace("host.docker.internal", "172.17.0.1")
    if not base or not env.get("TEXT2SQL_API_KEY_NAME") or not env.get("TEXT2SQL_API_KEY_VALUE"):
        sys.exit("The API address or its access key is missing from " + args.front_env)
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if args.run and not key:
        sys.exit("--run needs your OpenAI key in the environment variable OPENAI_API_KEY.")
    api = Api(base, {env["TEXT2SQL_API_KEY_NAME"]: env["TEXT2SQL_API_KEY_VALUE"], "X-T2S-Client": "cache-fill"})

    spent = [0.0]
    for language in ("en", "fr") if args.lang == "both" else (args.lang,):
        every, missing = api.missing(language)
        print(f"{language}: {len(every)} text samples, {len(every) - len(missing)} in the cache, {len(missing)} missing")
        todo = missing[:args.limit] if args.limit > 0 else missing
        if not args.run:
            for question in todo:
                print("  " + " ".join(question.split())[:140])
            continue
        complete = fill(api, language, todo, key, args.max_cost, spent, args.workers)
        left = set(api.missing(language)[1])
        refused = [question for question in todo if question in left]
        print(f"{language}: {len(todo) - len(refused)} added, {len(refused)} of the {len(todo)} still missing")
        for question in refused:
            print("  not cached: " + " ".join(question.split())[:130])
        if not complete:
            break
    print(f"spent: ${spent[0]:.3f} at list prices" if args.run else "Nothing was asked. Add --run to fill the cache.")


if __name__ == "__main__":
    main()
