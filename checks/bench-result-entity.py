#!/usr/bin/env python3
"""Off-production A/B bench for the answer-entity classifier (`f_classify_result_entity`).

Runs two model configurations over the same questions, in the same process, and scores
both against ground truth harvested from past evaluation runs. Nothing is written
anywhere: no API server, no evaluation-execution row, no cache entry. Sibling of
`bench-entity-extraction.py`, which does the same for task 1.

Why this task needs its own bench rather than a pass-rate comparison
--------------------------------------------------------------------
The classifier decides, from the ORIGINAL question, what kind of thing the rows should
be, and it is AUTHORITATIVE over the text-to-SQL model's own `result_entity`: on
disagreement it triggers one targeted regeneration. So its effect on the end-to-end
answer is conditional. On the questions where it agrees, and that is most of them, it
changes nothing at all. Measuring it through the evaluator would spend a full campaign
to observe a task that is inert on the majority of the bank, and the run would land in
the baseline's own execution folder because this model is not part of the run signature
(FASTAPI-TEXT2SQL-234). This bench sidesteps both problems.

Three outcomes, never one accuracy number
-----------------------------------------
  correct            matches the ground-truth label
  abstained          "" or a word outside the allowed set. The caller then falls back to
                     the text-to-SQL model's own result_entity, which is the pre-existing
                     behaviour, so an abstention costs nothing.
  confidently wrong  a different VALID label. This is the only dangerous outcome: the
                     classifier overrides a query that may well have been correct, and
                     forces a regeneration towards the wrong answer type.

A model that abstains more is not equivalent to one that errs more, and a single
accuracy figure hides exactly that difference. The decision rule below is built on the
confident-error rate alone.

Read the per-class table, not the headline
------------------------------------------
The label distribution is savage: on run 001.001.018, `movie` + `person` + `serie` carry
90 % of the ground truth, so a classifier that answers "movie" every time already scores
about 54 %. The bench prints that majority baseline next to the real score for exactly
that reason, and refuses to print a percentage for any class below --min-decidable,
saying "not decidable at this n" instead. A metric computed on seven examples that
reports "fine" is worse than no metric: it reassures. (This is the lesson of the
ChromaDB `lists` check, which came back OK at 9 % on 23 documents and would have missed
the defect it was written for.)

Two uses, as with the entity-extraction bench
---------------------------------------------
  Compare two models.       --model-a gpt-4o --model-b gpt-5.6-luna
  Measure the noise floor.  --model-a gpt-4o --model-b gpt-4o
      The same configuration against itself. At temperature 0 a model still disagrees
      with itself on a few questions, and knowing that number is what tells a real
      regression from a coin flip. Run this FIRST; the comparison is unreadable without
      it. Feed the number back in with --noise-floor so the verdict line can use it.

Usage:
  uv run checks/bench-result-entity.py --model-a gpt-4o --model-b gpt-4o --limit 100
  uv run checks/bench-result-entity.py --model-a gpt-4o --model-b gpt-5.6-luna --noise-floor 3
  uv run checks/bench-result-entity.py --lang fr --workers 8 --out /shared/bench-re-fr.json

Ground truth comes from the evaluation-execution exports on disk (no database needed):
an execution that PASSED its assertions had the right answer type, so its `result_entity`
is usable as a label.

The one caveat, and it is worth knowing before reading any confident-error line: a passing
execution proves its assertions were satisfied, NOT that its `result_entity` is the label a
human would pick. Evaluation 948 is the single `serie_image` row in the EN set and its
question is `Serie game of thrones`, which asks for nothing about images; the execution
nonetheless ran against T_WC_T2S_SERIE_IMAGE and passed. A model answering `serie` there is
defensible and still scores a confident error. Treat an error on a small class as a prompt
to go read the case, never as a verdict on the model, which is also why --min-decidable
exists: at n=1, one questionable label is the whole class.

Reads the LLM keys from the repository .env, like the rest of the stack.
"""
import argparse
import ast
import contextlib
import glob
import io
import json
import os
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import text2sql as t2s  # noqa: E402

load_dotenv()

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_TRUTH_DIR = os.path.join(
    os.environ.get("TEXT2SQL_EVAL_EXPORT_DIR") or os.path.join(os.path.dirname(REPO_ROOT), "shared_data", "text2sql-eval"), "evaluation_execution")
DEFAULT_RUN_PREFIX = "001.001.018"


def load_allowed_entities():
    """Return the classifier's allowed labels, read out of main.py without importing it.

    `main._RESULT_ENTITY_SOURCES` is the single source of truth, and the classifier is
    called with its keys. Importing main.py here would boot the whole application, so
    the dict literal is parsed from the source instead. Reading the real file rather
    than copying the list is what keeps this bench from drifting when an entity is added.
    """
    source = os.path.join(REPO_ROOT, "main.py")
    with open(source, "r", encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            getattr(target, "id", "") == "_RESULT_ENTITY_SOURCES" for target in node.targets
        ):
            # "occupation" is never offered to the classifier (main._CLASSIFIER_ENTITIES).
            return [key.value for key in node.value.keys if key.value != "occupation"]
    raise RuntimeError("_RESULT_ENTITY_SOURCES not found in main.py")


def load_entity_id_tokens():
    """Return `_RESULT_ENTITY_SOURCES` as {label: id_token}, read out of main.py.

    Same `ast` parse and same reason as `load_allowed_entities`: importing main.py would
    boot the application. The id token is the column the answer-entity guard looks for in
    the SELECT, and it is ALSO what the hand-written result assertions name, which is what
    makes `adjudicate_from_assertions` possible.
    """
    source = os.path.join(REPO_ROOT, "main.py")
    with open(source, "r", encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            getattr(target, "id", "") == "_RESULT_ENTITY_SOURCES" for target in node.targets
        ):
            return {key.value: value.elts[0].value
                    for key, value in zip(node.value.keys, node.value.values)}
    raise RuntimeError("_RESULT_ENTITY_SOURCES not found in main.py")


# `Statement:` is how the evaluator prints each result assertion inside
# `scoring.assertions_result_detailed`, e.g. "Statement: ID_PERSON IN (56819)".
_ASSERTION_STATEMENT_RE = re.compile(r"^Statement:\s*(.+)$", re.M)
_ID_TOKEN_RE = re.compile(r"\bID_[A-Z0-9_]+\b")


def adjudicate_from_assertions(record, id_tokens):
    """Name the correct label for one disagreement, from the hand-written assertions.

    FASTAPI-TEXT2SQL-284. The point of this function is that it is NOT circular. The
    export's own `result_entity` is whatever the guard settled on, so on an `overridden`
    case it IS the classifier's label and cannot judge it. The result assertions are
    different in kind: they are written by hand, per evaluation, BEFORE any of this, and
    they name the column the rows are expected to carry, e.g.

        Statement: ID_PERSON IN (56819)
        Message: Column 'ID_PERSON' does not exist in DataFrame

    That column is the same id token the guard looks for, so it names an answer entity
    independently of every model in the pipeline.

    It only names one when it DISCRIMINATES, and the two ways it fails to are both real:

    1. `COUNT(*) > 0` and friends carry no column at all. Four of the fifteen EN cases are
       like that, and they are unjudgeable here, not wins for either side.
    2. A label outside the classifier's vocabulary, `movie_video`, `serie_video`,
       `movie_serie`, comes from the text-to-SQL model alone, and its rows carry the base
       entity's id as a FOREIGN KEY: a `movie_video` row has an ID_MOVIE column too. So an
       ID_MOVIE assertion is satisfied by both `movie` rows and `movie_video` rows and
       separates nothing. Reading it as a win for `movie` was the first version of this
       function, and it would have handed the classifier six free victories in French.

    Returns (correct_label, winner, reason) with correct_label empty when undecidable.
    """
    classifier, text2sql = record["classifier"], record["text2sql"]

    if not record["classifier_in_vocabulary"] or not record["text2sql_in_vocabulary"]:
        outside = classifier if not record["classifier_in_vocabulary"] else text2sql
        return "", "undecidable", (
            f"'{outside}' is outside the classifier vocabulary, so its rows carry the base "
            f"entity's id as a foreign key and no id assertion can separate the two")

    statements = _ASSERTION_STATEMENT_RE.findall(record.get("assertions_detail") or "")
    tokens = set()
    for statement in statements:
        tokens.update(_ID_TOKEN_RE.findall(statement))
    if not tokens:
        return "", "undecidable", (
            "the result assertions name no id column (a COUNT(*) check), so they say the "
            "answer was non-empty and nothing about its type")

    # ID_ROW is shared by person_image, movie_image and serie_image, so it names "an image
    # type" and not which one. Kept rather than special-cased: the membership test below
    # already refuses to pick when both candidates map to the same token.
    matching = {label for label, token in id_tokens.items() if token in tokens}
    classifier_hit = classifier in matching
    text2sql_hit = text2sql in matching

    if classifier_hit and not text2sql_hit:
        return classifier, "classifier", (
            f"the assertions require {id_tokens[classifier]}, which only '{classifier}' projects")
    if text2sql_hit and not classifier_hit:
        return text2sql, "text2sql", (
            f"the assertions require {id_tokens[text2sql]}, which only '{text2sql}' projects")
    if classifier_hit and text2sql_hit:
        return "", "undecidable", (
            f"'{classifier}' and '{text2sql}' share the id token {id_tokens[classifier]}, "
            f"so the assertions cannot tell them apart")
    return "", "undecidable", (
        f"the assertions require {sorted(tokens)}, which neither '{classifier}' nor "
        f"'{text2sql}' projects: both were wrong, or the assertion targets a third entity")


def load_truth(truth_dir: str, run_prefix: str, lang: str, allowed, limit: int):
    """Return labelled questions harvested from past evaluation-execution exports.

    A row is usable when it passed its assertions (so the answer type it produced was
    right) and carries a label the classifier is actually allowed to return. Labels such
    as `movie_video` or `movie_serie` come from the text-to-SQL model and are outside the
    classifier's vocabulary, so keeping them would count a guaranteed miss against every
    model equally. They are dropped, and the count is reported.
    """
    allowed_set = set(allowed)
    pattern = os.path.join(truth_dir, f"{run_prefix}_{lang}_*", "*.json")
    items, seen_questions = [], set()
    skipped_unscored = skipped_failed = skipped_out_of_vocab = duplicates = 0

    for path in sorted(glob.glob(pattern)):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except Exception:
            continue
        output = payload.get("api_output") or {}
        scoring = payload.get("scoring") or {}
        question = (output.get("question") or "").strip()
        label = (output.get("result_entity") or "").strip().lower()
        total = scoring.get("assertions_total_score")

        if not question or total is None:
            skipped_unscored += 1
            continue
        try:
            if float(total) < 1.0:
                skipped_failed += 1
                continue
        except (TypeError, ValueError):
            skipped_unscored += 1
            continue
        if label not in allowed_set:
            skipped_out_of_vocab += 1
            continue
        # The same question appears once per evaluation id; classifying it twice would
        # weight it twice in the score without adding information.
        if question in seen_questions:
            duplicates += 1
            continue
        seen_questions.add(question)
        items.append({"id": payload.get("evaluation_id"), "question": question, "truth": label})

    items.sort(key=lambda item: (item["id"] is None, item["id"]))
    if limit:
        items = stratified_sample(items, limit)
    stats = {
        "skipped_unscored": skipped_unscored,
        "skipped_failed": skipped_failed,
        "skipped_out_of_vocab": skipped_out_of_vocab,
        "duplicates": duplicates,
    }
    return items, stats


# The three sentences main.py writes into `api_output.messages` around the guard. Parsed
# rather than re-derived, because they are the only place the two labels are BOTH recorded:
# `result_entity` on the export is the surviving one, and which one survived is exactly the
# thing under test. Kept as literals next to the f-strings they mirror (main.py:3228, :3251,
# :3277, :3284) so a wording change here fails loudly on an empty corpus instead of quietly
# reporting no disagreements.
_EXPECTATION_RE = re.compile(
    r"Answer-entity expectation from original question: '([^']*)' \(LLM proposed '([^']*)'\)")
_GUARD_FIRED_RE = re.compile(
    r"Answer-entity guard: query did not return the expected entity '([^']*)'")
_GUARD_ADOPTED_RE = re.compile(
    r"Answer-entity guard: regenerated query now returns '([^']*)'")
_GUARD_REJECTED = "Answer-entity guard: regeneration still did not return the expected entity"


def load_disagreements(truth_dir: str, run_prefix: str, lang: str, allowed):
    """Return the questions where the classifier CONTRADICTED the text-to-SQL model.

    FASTAPI-TEXT2SQL-284. Both benches score the classifier against ground truth on the
    whole bank, and that is the wrong population. main.py only writes the expectation
    message when `expected_result_entity != result_entity`, so its presence marks a
    disagreement exactly; everywhere else the classifier agreed or abstained and the
    pipeline would have returned the same answer type without it. Measured on the 892 EN
    exports of 001.001.018: 17 files, about 2 % of the bank.

    Offline on purpose: no API call, no key, no database. The exports already carry both
    labels, so this reads the same files `load_truth` reads.

    Each record carries `effect`, which is NOT the same thing as the disagreement:

      inert       the guard never fired, because the SELECT already projected the id the
                  classifier expected. The labels differ on paper and the query is
                  untouched, so the classifier decided nothing here either.
      overridden  the guard fired AND the regenerated query was adopted. This is the only
                  effect where the classifier actually changed the answer.
      attempted   the guard fired and the regeneration was thrown away for not projecting
                  the expected id. One extra text2sql call paid, query unchanged.

    `truth` is deliberately left empty. On this corpus the export's own `result_entity` is
    whatever the guard settled on, so on `overridden` cases it IS the classifier's label:
    scoring against it would ask the classifier to agree with itself. Adjudication is a
    separate, hand-written file, see bench-disagreements.py.
    """
    allowed_set = set(allowed)
    pattern = os.path.join(truth_dir, f"{run_prefix}_{lang}_*", "*.json")
    items, by_question = [], {}
    files_seen = files_with_disagreement = duplicates = conflicting = 0

    for path in sorted(glob.glob(pattern)):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except Exception:
            continue
        files_seen += 1
        output = payload.get("api_output") or {}
        texts = [str((message or {}).get("text") or "")
                 for message in (output.get("messages") or [])]

        expectation = None
        for text in texts:
            found = _EXPECTATION_RE.search(text)
            if found:
                expectation = found
        if expectation is None:
            continue
        files_with_disagreement += 1

        # 'none' is what main.py writes when the text-to-SQL model returned no entity at
        # all; it is not a label and must not be mistaken for one.
        classifier_label = expectation.group(1).strip().lower()
        text2sql_label = expectation.group(2).strip().lower()
        if text2sql_label == "none":
            text2sql_label = ""

        fired = any(_GUARD_FIRED_RE.search(text) for text in texts)
        adopted = any(_GUARD_ADOPTED_RE.search(text) for text in texts)
        rejected = any(text.startswith(_GUARD_REJECTED) for text in texts)
        effect = "overridden" if adopted else ("attempted" if fired or rejected else "inert")

        scoring = payload.get("scoring") or {}
        total = scoring.get("assertions_total_score")
        try:
            passed = float(total) >= 1.0
        except (TypeError, ValueError):
            passed = None

        question = (output.get("question") or "").strip()
        record = {
            "id": payload.get("evaluation_id"),
            "question": question,
            "classifier": classifier_label,
            "text2sql": text2sql_label,
            "final": (output.get("result_entity") or "").strip().lower(),
            "effect": effect,
            "assertions_passed": passed,
            "assertions_score": total,
            # Carried whole, because `adjudicate_from_assertions` reads the expected id
            # column out of it and that is the only non-circular truth this corpus has.
            "assertions_detail": scoring.get("assertions_result_detailed") or "",
            # A label the classifier cannot return is not a disagreement it could have
            # won: `movie_video` and friends come from the text-to-SQL model alone.
            "text2sql_in_vocabulary": text2sql_label in allowed_set,
            "classifier_in_vocabulary": classifier_label in allowed_set,
            "source_file": os.path.basename(path),
            # Filled in by an adjudication file, never by the pipeline; see the docstring.
            "truth": "",
        }

        # Same dedupe rule as load_truth, and for the same reason: the identical question
        # appears once per evaluation id. Recorded rather than dropped when two copies
        # disagree about what happened, since that would be a reproducibility problem
        # rather than a duplicate.
        previous = by_question.get(question)
        if previous is not None:
            duplicates += 1
            if (previous["classifier"], previous["text2sql"], previous["effect"]) != (
                    classifier_label, text2sql_label, effect):
                conflicting += 1
                previous.setdefault("conflicting_copies", []).append(record)
            continue
        by_question[question] = record
        items.append(record)

    items.sort(key=lambda item: (item["id"] is None, item["id"]))
    stats = {
        "files_seen": files_seen,
        "files_with_disagreement": files_with_disagreement,
        "duplicates": duplicates,
        "conflicting_duplicates": conflicting,
        "distinct_questions": len(items),
    }
    return items, stats


def load_disagreement_truth(truth_dir: str, run_prefix: str, lang: str, allowed):
    """The FASTAPI-TEXT2SQL-284 corpus, in the shape the benches already consume.

    Wraps `load_disagreements` and `adjudicate_from_assertions` so both benches can run
    `--disagreements-only` without either of them owning the extraction. Items come back
    with the usual `id` / `question` / `truth` keys, plus the disagreement facts, so the
    existing scoring path needs no change: an undecidable case carries `truth = ""`, which
    `classify_outcome` already reports as "unscored" and which the reports already skip.

    Nothing is sampled here. --limit exists to make a run cheap, and this corpus is fifteen
    questions: sampling it would leave nothing to read.
    """
    id_tokens = load_entity_id_tokens()
    items, stats = load_disagreements(truth_dir, run_prefix, lang, allowed)
    decidable = 0
    for record in items:
        label, winner, reason = adjudicate_from_assertions(record, id_tokens)
        record["truth"] = label
        record["winner"] = winner
        record["verdict_reason"] = reason
        decidable += bool(label)
    stats["decidable"] = decidable
    return items, stats


def stratified_sample(items, limit: int):
    """Take ``limit`` items round-robin across classes, not off the top of the list.

    The exports are ordered by evaluation id and the bank opens on a run of `movie`
    questions, so a plain head slice of 12 is twelve movies: the run reports a perfect
    score having tested one class out of nineteen. Round-robin keeps a small smoke run
    representative and keeps the tail visible, which is the part a weaker model breaks.
    """
    by_class = defaultdict(list)
    for item in items:
        by_class[item["truth"]].append(item)
    # Rarest class first, so the tail is served before the budget runs out.
    queues = sorted(by_class.values(), key=len)
    picked, exhausted = [], False
    while len(picked) < limit and not exhausted:
        exhausted = True
        for queue in queues:
            if queue:
                picked.append(queue.pop(0))
                exhausted = False
                if len(picked) >= limit:
                    break
    picked.sort(key=lambda item: (item["id"] is None, item["id"]))
    return picked


def load_questions_file(path: str, limit: int):
    """Return questions read one per line, with no label, so nothing is scored."""
    items = []
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if text and not text.startswith("#"):
                items.append({"id": None, "question": text, "truth": ""})
    return items[:limit] if limit else items


OUTCOME_ERROR = "error"


def classify_outcome(predicted: str, truth: str, allowed_set) -> str:
    """Return 'correct', 'abstained' or 'wrong' for one prediction."""
    if not truth:
        return "unscored"
    if predicted == truth:
        return "correct"
    if not predicted or predicted not in allowed_set:
        return "abstained"
    return "wrong"


# What `f_classify_result_entity` prints when its own try/except catches a call failure.
# Matching on it is the only way to tell a failed call from a cautious one, see `measure`.
_CLASSIFIER_ERROR_PREFIX = "Error in result_entity classification:"


def measure(model: str, question: str, allowed):
    """Run one classification and return its answer plus its wall-clock cost.

    A failed call and a cautious model are the same thing to the naked eye, and that is a
    measurement hazard rather than a cosmetic one. `f_classify_result_entity` swallows its
    own exceptions on purpose, so that a provider hiccup never breaks a live request, and
    returns "". This bench would then score a rate-limited call as an ABSTENTION, which
    reads as "the model declined", which is free and safe, when in truth nothing was
    measured at all. A 429 storm would show up as a model growing prudent.

    The classifier leaves exactly one trace when that happens: a line on stdout. So the
    call is run with stdout captured and that line is turned back into an error, which
    `bench_one` then scores as its own outcome rather than as caution. The captured output
    is re-emitted so --verbose keeps working.
    """
    started = time.time()
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured):
            answer = t2s.f_classify_result_entity(question, allowed, model)
        answer = (answer or "").strip().lower()
        error = ""
    except Exception as e:
        answer, error = "", f"{type(e).__name__}: {e}"

    noise = captured.getvalue()
    if not error:
        for line in noise.splitlines():
            if line.startswith(_CLASSIFIER_ERROR_PREFIX):
                error = line[len(_CLASSIFIER_ERROR_PREFIX):].strip() or "classifier error"
                answer = ""
                break
    if noise:
        # Back to whatever stdout the caller had, muted or not, so --verbose is unaffected.
        sys.stdout.write(noise)
    return answer, error, time.time() - started


_progress_lock = threading.Lock()
_progress_done = 0


def _tick(total: int) -> None:
    """Report progress on stderr, so it survives the stdout muting."""
    global _progress_done
    with _progress_lock:
        _progress_done += 1
        print(f"\r  {_progress_done}/{total} questions", end="", file=sys.stderr, flush=True)


def bench_one(item, model_a, model_b, allowed, allowed_set, total):
    """Run both configurations on one question and classify each outcome."""
    question = item["question"]
    answer_a, error_a, seconds_a = measure(model_a, question, allowed)
    answer_b, error_b, seconds_b = measure(model_b, question, allowed)
    _tick(total)
    return {
        "id": item["id"],
        "question": question,
        "truth": item["truth"],
        # Empty on a normal run; carried on --disagreements-only so the report can name
        # what each stage had said without re-reading the exports.
        "text2sql": item.get("text2sql", ""),
        "classifier": item.get("classifier", ""),
        "effect": item.get("effect", ""),
        "winner": item.get("winner", ""),
        "a": answer_a,
        "b": answer_b,
        "a_error": error_a,
        "b_error": error_b,
        "a_seconds": seconds_a,
        "b_seconds": seconds_b,
        # An errored call is NOT an abstention: nothing was measured, so it must not be
        # counted as the model declining. See `measure`.
        "a_outcome": OUTCOME_ERROR if error_a else classify_outcome(answer_a, item["truth"], allowed_set),
        "b_outcome": OUTCOME_ERROR if error_b else classify_outcome(answer_b, item["truth"], allowed_set),
    }


def percentile(values, share):
    """Return the value at ``share`` of a sorted sample (nearest rank)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(share * (len(ordered) - 1))))
    return ordered[index]


def outcome_counts(results, side):
    """Return the outcome tally for one side: correct, abstained, wrong, errored."""
    counter = Counter(row[f"{side}_outcome"] for row in results)
    return (counter["correct"], counter["abstained"], counter["wrong"],
            counter[OUTCOME_ERROR])


def report(results, elapsed, model_a, model_b, min_decidable, noise_floor,
           disagreements_only=False):
    """Print the comparison: outcomes, per-class table, confusions, latency, verdict."""
    scored = [row for row in results if row["truth"]]
    total = len(scored)

    print()
    print("=" * 78)
    if disagreements_only:
        print("*** DISAGREEMENTS ONLY (FASTAPI-TEXT2SQL-284) ***")
        print("This is the corpus where the classifier CONTRADICTED the text-to-SQL model,")
        print("about 2 % of the bank and the hardest questions in it. It is biased by")
        print("construction: no figure below is comparable with a full-bank figure, and the")
        print("two must never share a table.")
    print(f"Questions run: {len(results)}   scored: {total}   wall clock: {elapsed:.1f}s")
    print(f"A = {model_a}")
    print(f"B = {model_b}")
    if model_a == model_b:
        print("Same configuration on both sides: what follows is the NOISE FLOOR, not a comparison.")
        print("Feed the confident-error count back in with --noise-floor on the real run.")
    if not total:
        print("Nothing scored (no ground truth). Answers are in --out only.")
        print("=" * 78)
        return None

    # The number that stops a headline score from being mistaken for competence.
    majority_label, majority_n = Counter(row["truth"] for row in scored).most_common(1)[0]
    print(f"\nMajority baseline: always answering '{majority_label}' scores "
          f"{majority_n}/{total} ({100.0 * majority_n / total:.1f}%). "
          f"Read every score below against this, not against zero.")

    print("\nOutcomes")
    print(f"  {'':22s}{'correct':>10s}{'abstained':>12s}{'WRONG':>10s}{'errored':>10s}")
    a_ok, a_abs, a_bad, a_err = outcome_counts(scored, "a")
    b_ok, b_abs, b_bad, b_err = outcome_counts(scored, "b")
    for label, ok, abstain, bad, err in (("A " + model_a, a_ok, a_abs, a_bad, a_err),
                                         ("B " + model_b, b_ok, b_abs, b_bad, b_err)):
        print(f"  {label[:22]:22s}{ok:>10d}{abstain:>12d}{bad:>10d}{err:>10d}")
    print(f"  {'delta (B - A)':22s}{b_ok - a_ok:>+10d}{b_abs - a_abs:>+12d}"
          f"{b_bad - a_bad:>+10d}{b_err - a_err:>+10d}")
    if a_err or b_err:
        print("")
        print("  ERRORED calls measured nothing. They used to be scored as abstentions,")
        print("  which made a rate-limited run look like a cautious model.")
    print("\n  An abstention falls back to the text-to-SQL model's own result_entity, which is")
    print("  the pre-existing behaviour, so it costs nothing. Only WRONG overrides a query.")

    # A spike in abstentions is the second symptom of a broken configuration, the first
    # being the preflight. Worth saying out loud, because "the model declined" and "every
    # call failed" look identical in the column above.
    for side, name, abstain in (("A", model_a, a_abs), ("B", model_b, b_abs)):
        share = abstain / total
        if share > 0.25:
            print("")
            print(f"  WARNING: {side} = {name} abstained on {share:.0%} of questions. Above a quarter,")
            print("  suspect the configuration before concluding the model is cautious: a call that")
            print("  raises is swallowed by the classifier and counted here as an abstention.")

    # Per-class, with the tail refused a percentage rather than given a meaningless one.
    by_class = defaultdict(lambda: {"n": 0, "a": 0, "b": 0, "a_bad": 0, "b_bad": 0})
    for row in scored:
        bucket = by_class[row["truth"]]
        bucket["n"] += 1
        bucket["a"] += row["a_outcome"] == "correct"
        bucket["b"] += row["b_outcome"] == "correct"
        bucket["a_bad"] += row["a_outcome"] == "wrong"
        bucket["b_bad"] += row["b_outcome"] == "wrong"

    print(f"\nPer class (a class under n={min_decidable} gets no percentage: at that size a "
          f"proportion cannot discriminate)")
    print(f"  {'class':16s}{'n':>6s}{'A correct':>12s}{'B correct':>12s}{'A wrong':>10s}{'B wrong':>10s}")
    decidable_n = decidable_a_bad = decidable_b_bad = 0
    undecidable = []
    for name, bucket in sorted(by_class.items(), key=lambda kv: -kv[1]["n"]):
        n = bucket["n"]
        if n >= min_decidable:
            decidable_n += n
            decidable_a_bad += bucket["a_bad"]
            decidable_b_bad += bucket["b_bad"]
            print(f"  {name:16s}{n:>6d}{100.0 * bucket['a'] / n:>11.1f}%"
                  f"{100.0 * bucket['b'] / n:>11.1f}%{bucket['a_bad']:>10d}{bucket['b_bad']:>10d}")
        else:
            undecidable.append((name, n, bucket["a_bad"], bucket["b_bad"]))
    if undecidable:
        tail_n = sum(item[1] for item in undecidable)
        plural = "class" if len(undecidable) == 1 else "classes"
        print(f"\n  Not decidable at this sample size: {len(undecidable)} {plural}, {tail_n} questions "
              f"({100.0 * tail_n / total:.1f}% of the set)")
        # Deliberately NOT named a_bad / b_bad. They were, and the loop rebound the running
        # totals computed above, so the summary this function RETURNS carried the last
        # small class's error counts instead of the run's. The printed table above was
        # always right, `--out`'s `summary` block never was, and the two disagreed in
        # silence. Found 2026-09-21 on the -284 corpus, where the table said 2 confident
        # errors and the JSON said 1.
        for name, n, tail_a_bad, tail_b_bad in undecidable:
            flag = "  <-- B errs here" if tail_b_bad > tail_a_bad else ""
            print(f"    {name:16s} n={n:<4d} A wrong {tail_a_bad}, B wrong {tail_b_bad}{flag}")
        print("  These are counted, never scored. A model that breaks only here will not show")
        print("  up in any percentage above, which is the whole reason they are listed.")

    # Which confusion B actually makes: the truth -> predicted pairs, most common first.
    for side, name in (("a", model_a), ("b", model_b)):
        confusions = Counter(
            (row["truth"], row[side]) for row in scored if row[f"{side}_outcome"] == "wrong"
        )
        if confusions:
            print(f"\nConfident errors, {side.upper()} = {name}")
            for (truth, predicted), count in confusions.most_common(12):
                print(f"  {count:>4d}x  {truth} -> {predicted}")
            if len(confusions) > 12:
                print(f"  ... and {len(confusions) - 12} further pairs (see --out)")

    if disagreements_only:
        # At this n the list IS the result. A per-class table would print "not decidable"
        # for every row, which is correct and useless, so the cases are named instead.
        print("\nThe cases, one per line. `truth` comes from the hand-written result")
        print("assertions, not from the pipeline's own label, which on this corpus was")
        print("written by the classifier under test.")
        for row in results:
            verdict = row.get("truth") or "(undecidable)"
            print(f"\n  #{row['id']}  truth={verdict}"
                  f"   text2sql said '{row.get('text2sql') or 'none'}'"
                  f"   guard {row.get('effect', '?')}")
            print(f"      {row['question'][:72]}")
            print(f"      A {model_a[:20]:<20} -> {row['a'] or '(abstain)':<14} {row['a_outcome']}")
            print(f"      B {model_b[:20]:<20} -> {row['b'] or '(abstain)':<14} {row['b_outcome']}")

    disagreements = [row for row in scored if row["a"] != row["b"]]
    print(f"\nA and B answered differently on {len(disagreements)} of {total} questions")
    for row in disagreements[:15]:
        print(f"  #{row['id']} {row['question'][:70]}")
        print(f"      truth={row['truth']}   A={row['a'] or '(abstain)'}   B={row['b'] or '(abstain)'}")
    if len(disagreements) > 15:
        print(f"  ... and {len(disagreements) - 15} more (see --out)")

    errors = [row for row in results if row["a_error"] or row["b_error"]]
    if errors:
        print(f"\nCall errors: {len(errors)}")
        for row in errors[:10]:
            print(f"  #{row['id']} A: {row['a_error'] or '-'}   B: {row['b_error'] or '-'}")

    a_times = [row["a_seconds"] for row in results]
    b_times = [row["b_seconds"] for row in results]
    print("\nPer-question latency (seconds)")
    print(f"  A  median {percentile(a_times, 0.5):.2f}   p90 {percentile(a_times, 0.9):.2f}   max {max(a_times or [0]):.2f}")
    print(f"  B  median {percentile(b_times, 0.5):.2f}   p90 {percentile(b_times, 0.9):.2f}   max {max(b_times or [0]):.2f}")

    # The decision rule, stated before the run rather than negotiated after it.
    print("\nVerdict")
    if model_a == model_b:
        disagreed = sum(1 for row in scored if row["a"] != row["b"])
        if decidable_n:
            floor = max(decidable_a_bad, decidable_b_bad)
            print(f"  Noise floor: {floor} confident error{"" if floor == 1 else "s"} on the {decidable_n} questions in")
            print(f"  decidable classes, and the configuration disagreed with itself on "
                  f"{disagreed} of {total} questions.")
            print(f"  Pass this to the real run as --noise-floor {floor}.")
        else:
            print(f"  No class reached n={min_decidable}, so there is no decidable subset and no")
            print(f"  usable floor. The run did show {disagreed} self-disagreements on {total}")
            print("  questions, which is a smoke test, not a floor. Re-run without --limit.")
    elif noise_floor is None:
        print("  No --noise-floor given, so no verdict. Run the same model on both sides first:")
        print(f"    uv run checks/bench-result-entity.py --model-a {model_a} --model-b {model_a}")
        print("  Without that number a small delta cannot be told from a coin flip.")
    else:
        delta = decidable_b_bad - decidable_a_bad
        print(f"  Confident errors on decidable classes: A {decidable_a_bad}, B {decidable_b_bad} "
              f"(delta {delta:+d}), noise floor {noise_floor}.")
        if delta <= noise_floor:
            print("  ADOPT B: the extra confident errors sit within the noise floor.")
        else:
            print(f"  HOLD: B makes {delta} more confident errors, above the floor of {noise_floor}.")
        print("  Abstentions are deliberately not counted here: they fall back, they do not override.")
    print("=" * 78)
    return {"a_correct": a_ok, "a_abstained": a_abs, "a_wrong": a_bad,
            "b_correct": b_ok, "b_abstained": b_abs, "b_wrong": b_bad,
            "scored": total, "decidable_n": decidable_n,
            "decidable_a_wrong": decidable_a_bad, "decidable_b_wrong": decidable_b_bad,
            "majority_label": majority_label, "majority_n": majority_n}


def preflight(models, allowed):
    """Prove every model actually answers, before paying for a whole run.

    `f_classify_result_entity` swallows its own exceptions on purpose, since a
    classification failure must never break a live request, and returns "". The bench
    therefore sees a failed call and a deliberate abstention as the same thing. On
    2026-08-30 that turned a 400 on every single call into a clean-looking report where
    Luna "abstained" six times out of six, which reads as a cautious model rather than as
    a broken configuration. Calling the underlying `_call_chat_llm`, which does raise, is
    what makes the difference visible.
    """
    for model in sorted(set(models)):
        try:
            t2s._call_chat_llm(
                model=model,
                system_prompt="Reply with exactly one lowercase word from this set: " + ", ".join(allowed),
                user_prompt="who directed Inception?",
                temperature=0,
                cache_label="result_entity",
            )
            print(f"  preflight OK: {model}")
        except Exception as e:
            print(f"  preflight FAILED for {model}: {type(e).__name__}: {str(e)[:300]}")
            return False
    return True



def force_utf8_console():
    """Make stdout/stderr UTF-8, because the bank is full of accents and this is Windows.

    An interactive console here is cp1252. Redirect stdout to a file and Python inherits
    that codec, so the first question carrying an accent raises UnicodeEncodeError in the
    middle of the report, and the run dies AFTER paying for every LLM call but BEFORE
    writing --out. Measured the hard way on 2026-08-30: 689 questions x 2 calls spent, no
    artefact. errors="replace" rather than strict, because a mangled character in a printed
    question is cosmetic and losing the run is not.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def main():
    """Parse the CLI, run both configurations over the labelled set and report."""
    force_utf8_console()
    parser = argparse.ArgumentParser(
        description="Compare two answer-entity classifier configurations, off production.")
    parser.add_argument("--model-a", default="default", help="Side A model; 'default' uses the module default.")
    parser.add_argument("--model-b", default="default", help="Side B model; same value as A measures the noise floor.")
    parser.add_argument("--lang", choices=["en", "fr"], default="en", help="Which language's executions to read.")
    parser.add_argument("--limit", type=int, default=0, help="Stop after N questions (0 = all).")
    parser.add_argument("--workers", type=int, default=4, help="Questions processed concurrently.")
    parser.add_argument("--truth-dir", default=DEFAULT_TRUTH_DIR,
                        help="Root of the evaluation-execution exports.")
    parser.add_argument("--run", default=DEFAULT_RUN_PREFIX,
                        help="Execution-run prefix to harvest labels from (an API version).")
    parser.add_argument("--min-decidable", type=int, default=30,
                        help="A class with fewer questions than this gets counted, never scored.")
    parser.add_argument("--noise-floor", type=int, default=None,
                        help="Confident-error count measured by running one model against itself.")
    parser.add_argument("--questions-file", default=None,
                        help="Read questions from a file instead of the exports (no labels, no scoring).")
    parser.add_argument("--disagreements-only", action="store_true",
                        help="Run ONLY the questions where the classifier contradicted the "
                             "text-to-SQL model (FASTAPI-TEXT2SQL-284), scored against the "
                             "hand-written assertions rather than the pipeline's own label.")
    parser.add_argument("--out", default=None, help="Write the full per-question result as JSON.")
    parser.add_argument("--verbose", action="store_true", help="Keep the classifier's own console output.")
    args = parser.parse_args()

    allowed = load_allowed_entities()
    allowed_set = set(allowed)

    print("Preflight, one call per model (a swallowed error would otherwise read as an abstention):")
    if not preflight([args.model_a, args.model_b], allowed):
        print("Aborting before spending a run. Fix the model name or its parameters first.")
        return 1
    print(f"Classifier vocabulary: {len(allowed)} labels, read from main.py")

    if args.questions_file:
        items = load_questions_file(args.questions_file, args.limit)
        print(f"Loaded {len(items)} questions from {args.questions_file} (no labels, no scoring)")
    elif args.disagreements_only:
        items, stats = load_disagreement_truth(args.truth_dir, args.run, args.lang, allowed)
        print(f"DISAGREEMENTS ONLY: {len(items)} distinct {args.lang} questions where the "
              f"classifier contradicted the text-to-SQL model")
        print(f"  out of {stats['files_seen']} exports, so the classifier decided anything at "
              f"all on {100.0 * stats['files_with_disagreement'] / max(stats['files_seen'], 1):.1f} % of them")
        print(f"  {stats['decidable']} of them are decidable: the rest carry a COUNT(*) "
              f"assertion or a label outside the vocabulary, and are run but never scored")
    else:
        items, stats = load_truth(args.truth_dir, args.run, args.lang, allowed, args.limit)
        print(f"Loaded {len(items)} labelled {args.lang} questions from run {args.run}")
        print(f"  dropped: {stats['skipped_failed']} that failed their assertions "
              f"(a wrong answer is not ground truth), {stats['skipped_out_of_vocab']} labelled "
              f"outside the classifier's vocabulary, {stats['duplicates']} duplicate questions, "
              f"{stats['skipped_unscored']} unscored")

    if not items:
        print("Nothing to run. Check --truth-dir and --run, or pass --questions-file.")
        return 1

    started = time.time()
    # The classifier narrates its calls through _call_chat_llm; muted by default so the
    # comparison stays readable, and progress goes to stderr instead.
    muted = io.StringIO()
    with contextlib.nullcontext() if args.verbose else contextlib.redirect_stdout(muted):
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            results = list(pool.map(
                lambda item: bench_one(item, args.model_a, args.model_b, allowed, allowed_set, len(items)),
                items))
    elapsed = time.time() - started
    print(file=sys.stderr)

    # Written BEFORE the report on purpose. Every LLM call is already paid for by this
    # point, so a failure while formatting the summary must not be able to destroy the
    # run's only durable output.
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump({"model_a": args.model_a, "model_b": args.model_b, "lang": args.lang,
                       "run": args.run, "elapsed_seconds": elapsed, "results": results},
                      handle, ensure_ascii=False, indent=2)
        print(f"Raw results saved to {args.out} before reporting")


    summary = report(results, elapsed, args.model_a, args.model_b, args.min_decidable,
                     args.noise_floor, args.disagreements_only)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump({"model_a": args.model_a, "model_b": args.model_b, "lang": args.lang,
                       "run": args.run, "elapsed_seconds": elapsed,
                       "summary": summary, "results": results},
                      handle, ensure_ascii=False, indent=2)
        print(f"\nFull results written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
