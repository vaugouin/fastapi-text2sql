# Stronger-model retry and rescues

## Sub-features
- When the first pass fails or returns an empty page under suspicion (no entity extracted, person-role collapse, generic substitution, SQL failure), the question is rewritten by the stronger model and run again; `complex_model_used` true, `first_pass_*` fields describe the first attempt, `complex_retry_question` the rewrite.
- Rescues before the stronger model: no-entity rescue, co-constrained title rescue, co-constrained person rescue (`no_entity_rescue_outcome`, `co_constraint_rescue_outcome`).
- `sql_timeout` (60 s cap) is never retried; its `answer` says the search was too heavy.
- A declined question (no SQL to run after entity identification) returns no row, `error_code` `clarification_needed` (the API asks something back; `answer` is the question Text2SQL or the stronger model wrote, or a fixed sentence) or `unanswerable_question` (Text2SQL declined or refused, or the SQL was refused by the provenance guard; `answer` is what Text2SQL wrote, never a sentence that announces rows, and never with a `{{placeholder}}`), `is_retryable` false, and an `answer` written for the person who asked. `error` is never "Complex entity resolution is required before SQL generation" and `representation` is never `verdict` on these.

## How to get to it
Questions that describe rather than name ("the film where a man wakes up every day on the same day"), or that name a work by a nickname.

## Driving it
- `verify_api.py ask "<descriptive question>" --trace --extra '{"complex_question_processing": true}'`, then read `complex_model_used`, `first_pass_failure_code`, the rescue outcomes and the trace.
- A declined question, measured on 1.1.21 on 2026-12-09: `ask "What is the Woody Allen movie with a bird and a snail?" --extra '{"complex_question_processing": true}'`; read `error_code`, `answer`, and the trace line `Question declined [...]`. The model may identify a film one day: rows are then the right answer, the bare internal `error` never is.

## Gotchas
- **`ask` does not send `complex_question_processing`, and the API default is false**: without the `--extra` above the stronger model is never called and the question ends on the first refusal, which is not what the web front or voice-agent get (both send true).
- Costs more (two passes, a stronger model). One question at a time.
- A retried request writes two log files on the server; the response you hold is the outer one, which carries everything.
