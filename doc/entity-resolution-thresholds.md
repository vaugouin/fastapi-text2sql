# Entity resolution thresholds: how each number was obtained

Reference for `min_fuzz_ratio` in [data/entity_resolution.json](../data/entity_resolution.json).
Written 2026-08-25, FASTAPI-TEXT2SQL-206. Read this before changing any threshold, and re-run the
bench rather than adjusting a value by intuition: every number here is the midpoint of a measured
interval, not a preference.

## 1. The problem these thresholds solve

Of the fourteen resolvers, **one** carried a rejection threshold before this work: `Collection_name`,
with `min_fuzz_ratio = 72`. The other thirteen had none, and an embeddings search always returns a
nearest neighbour: with no threshold it is accepted, however far it sits.

Measured in production on 2026-08-24 and 2026-08-25:

```
"Wagonlit collection"  -> "Life Collection"     accepted, three films returned
"Zamboni-Trask"        -> "Massimo Zamboni"     accepted, an invented person
"Star Wars"            -> "Leonard Maltin's Four Stars Movies"   accepted, as a list
"oscar"                -> "oz"                  accepted, as a topic
```

None of these produced any signal. A wrong answer stated with confidence is the failure mode that
nobody notices, which is what makes it worse than an empty one.

**The two errors do not cost the same, and that asymmetry decides the direction of the cursor.**
A false rejection degrades into a raw fallback, then an empty result, then the entity identification
retry (FASTAPI-TEXT2SQL-156): expensive in latency and tokens, but visible and caught. A false
acceptance produces a confidently wrong answer nobody sees. Prefer the strict side. The retry is
precisely what makes strictness affordable, and the two mechanisms are complements: while the
resolver could not fail, the retry had nothing to catch.

## 2. Why the corpus alone could not answer

Calibrating a threshold needs scores for matches that SHOULD pass and for matches that SHOULD NOT.
The first half comes from real usage. The second half **does not exist and cannot**: with no
threshold, everything resolved, so nothing was ever recorded as a rejection.

That is survivorship bias in its textbook form, the Wald aircraft problem: only the planes that
came back can be studied. The negative class therefore has to be **manufactured**, and the bench
does exactly that.

A second obstacle compounded it. The code computed a distance **only when a threshold was already
configured**, so the thirteen types needing one were the thirteen never measured. The measurement
was made unconditional first ([entity.py](../entity.py)), on both the embeddings and the rapidfuzz
paths, using `fuzz.ratio` on both sides so the two scales stay comparable.

## 3. The classes, in decreasing order of certainty

Produced by [checks/bench-entity-resolution.py](../checks/bench-entity-resolution.py).

| class | origin | ground truth |
|---|---|---|
| `positive-catalogue` | drawn from the resolver's own **ChromaDB collection** | strongest: such a value must resolve to itself |
| `positive-real` | pairs whose evaluation always scored 1 | the assertions, not the resolver |
| `positive-*-typo` | the above, mutated on purpose | holds by construction |
| `negative-cross` | a value of type A fed to the resolver of type B | non-membership, with the caveat in §5 |
| `negative-invent` | made-up names (the Zorglub family) | absolute |
| `observed-*` | values seen in the logs, never arbitrated | **none, and they are excluded from the arithmetic** |

**Typos are the class a threshold must never break**, since correcting them is what the resolver is
for. Mutation is one edit inside a word, never on the first character: a first-letter error is a
different problem, it defeats prefix indexes, and would muddy the measurement.

**`observed-*` is not a positive class, and that was a correction.** Counting log values as
legitimate dragged the recommended cut for `Collection_name` from 84.9 down to 45.5, because many
of those resolutions **are** the defect being hunted: "Collection Criterion" resolved to "Ex
Collection" at 18.2. The class is still produced, because its low tail is an excellent **detector**
of false acceptances already in production, but it calibrates nothing.

## 4. Data actually used

| source | volume | role |
|---|---|---|
| ChromaDB collections | 40 values per type | catalogue positives |
| `text2sql-eval/data/evaluation_execution/` | 6 828 files, 1 202 scored pairs | assertion-arbitrated positives |
| VPS archived logs, both colours | 24 040 files, 3 404 distinct values | value pool, and negatives by cross injection |
| local `logs/` | 510 files | same |

The archive is harvested by
[checks/harvest-archived-entities.py](../checks/harvest-archived-entities.py) into a local cache, the
share reading at about 35 files per second. It lifted `Topic_name` from 48 to 236 values and
`Collection_name` from 36 to 128, and **did nothing for the tail, as it could not**: across those
24 040 requests `Network_name` shows seven distinct values, because nobody asks about a network by
name. The scarcity is in the usage, not in the sampling, which is why thin types are fed from the
catalogue instead.

**The catalogue is the collection, never the SQL table.** `Location_name` used to look its rows up
in `T_WC_T2S_ITEM`, the whole Wikidata referential, while the `locations` collection was a subset
filtered elsewhere. Drawing from the table produced "-M- discography" and "...And Now Miguel" as
locations, none of which resolved, and made the resolver look broken when the bench was: its
catalogue positives sat at a median ratio of 38.3, against 100.0 once corrected.

The divergence itself is gone since 1.1.19 (FASTAPI-TEXT2SQL-247): `T_WC_T2S_LOCATION` and the
`t2slocations` collection hold the same population, built from each other, so the table would now be
a legitimate catalogue for locations. The rule stands all the same, because it is not about
locations: a collection is what the resolver actually searches, and any table that merely resembles
it is a different population until something guarantees otherwise.

## 4bis. A threshold belongs to a strategy, and so does a class

`Person_name` searches the persons table, then the alias table. A threshold is set per strategy,
so the bench must measure each one separately, and that has a consequence which is easy to get
wrong: **the class belongs to the (case, strategy) pair, not to the case**.

A value drawn from table T is a positive for the strategy that searches T, and a **negative** for
every other. "Rien All Ahmet" comes from the alias table, so the persons table is right to refuse
it. Those cases make the best negatives available, better than cross injection, because they are
genuine person names that authentically do not belong to the table being queried.

Getting this wrong cost a full run on 2026-08-25. The bench recorded the **first** score rather
than the resolving one, so 31 alias-drawn values were counted as persons-table positives at
ratios around 43.5, which were in fact that strategy correctly rejecting them. The recommended
cut fell from 84.5 to 51.1 with 16 intruders admitted. Nothing was wrong with the resolver; the
instrument attributed a rejection to the wrong population.

Each case therefore carries its full `scores` trace, one entry per strategy that weighed it, and
the per-strategy report is built from those entries rather than from a single collapsed value.

## 4ter. A closed door is not a broken one

`Person_name` searches the persons table for a Latin name and the alias table otherwise, and that
split is written in the config as a pair of language filters. On 2026-08-26 the bench showed 27
alias-drawn values rejected by the persons table and reaching nothing afterwards, and no case in
the corpus carrying two score entries. That reads exactly like a broken cascade, and it was
reported as one.

It was not. The trace on "Nikita Kolesnikov" prints "searching with RapidFuzz in table" **once**,
and the config says why: `apply_when_language_family_not_in: ["Latin"]` on the alias strategy. The
door was shut on purpose, years before this work, because with no threshold that table resolved
"Bruce Lee" and "Sid Vicious" to the wrong entities and exclusion was the only guard available.

The lesson generalises past this one case. **Before calling a resolution path broken, read its
language filters.** A strategy that never announces itself has not failed, it has been skipped,
and the two look identical from the outside. The bench cannot tell them apart either: a strategy
that does not run produces no score, exactly like one that runs and finds nothing.

The threshold work is what lets that door open (FASTAPI-TEXT2SQL-217): exclusion was a substitute
for a confidence gate, and the gate now exists on both sides.

## 5. Traps the measurement walked into, and how each is handled

Every one of these was found by the bench contradicting itself, not by reading the code.

**The indexed document is not the name.** Collections carrying `name + " : " + description` made
`fuzz.ratio` grade a perfect match at 2.3, "Blaxploitation" against "Blaxploitation: Here is the
list of...". 97% of `Death_name` candidates carry a description, 82% of `Nomination_name`, 81% of
`Award_name`. Descriptions **stay** in the embeddings, deliberately: they are what lets "crise
cardiaque" find "cardiac arrest". `document_name_separator` is declared per entity and only the
part before it is compared. Per entity and never globally, because a name can legitimately contain
a colon and blind splitting truncates "Star Trek: The Next Generation".

**A shared descriptor word inflates the similarity.** "wagonlit collection" against "life
collection" scores 76.5, "wagonlit" against "life" scores 33.3, and the threshold sat at 72.
`score_stopwords` neutralises the entity's own descriptors on both sides before scoring. It closes
both errors at once: the false positive falls from 76.5 to 33.3, and "star wars universe" against
"Star Wars Collection" rises from 57.9 to 100, where 57.9 sat below the threshold and would have
been refused.

**Cross injection is not a guaranteed negative.** A series title often has its collection, and
"Star Trek: The Next Generation" resolves to its collection quite correctly. Such a case is flagged
`contaminated` and dropped, on **equality** after descriptors are stripped, never on mere
inclusion: inclusion caught "suicide" against "Suicide Squad Collection", which is a genuine false
acceptance, not a legitimate one.

**Cross injection is also not always realistic.** "Roger Ebert list" and "Dziga Vertov Group" reach
the `List_name` and `Group_name` resolvers in production, never the person one, because entity
extraction types them first. Keeping them as negatives raised the `Person_name` interval from
66.7-87.5 to 81.5-87.5. Both give zero errors, so the retained value stays inside either, and
treating them as negatives simply errs on the strict side.

**A recommendation is an interval, not a point.** Classification only changes at observed values,
while a threshold is a real number. The optimal cut came out at 93.3 where anything above 76.5 did
just as well. The bench reports the range of equivalent thresholds and keeps its **midpoint**, the
point furthest from both distributions.

**Silence beats a number the data cannot support.** Below thirty measured positives on a field, no
recommendation is emitted. On `Collection_name`, 98 of 119 positives resolve through rapidfuzz and
carry no vector distance at all, and the 21 that do are precisely the ones rapidfuzz missed: a
sample both small and biased towards the hard cases, whose flattering cut means nothing.

## 6. Ratio, not distance, and it was measured

Total errors over the twelve embeddings types, at each metric's own optimum:

| gate | total errors |
|---|---|
| **`fuzz_ratio` alone** | **42** |
| vector `distance` alone | 94 |
| both conjoined | 35 |

The expectation was that the vector distance would separate better on the vector path. It is the
opposite, by more than double. The conjunction gains seven errors out of roughly 1 500 cases, at the
price of a second parameter per entity, and that gain concentrates on `Death_name` and
`Network_name` where the optimiser lowers the ratio sharply to let the distance work, which smells
of fitting the noise of a small sample.

**One parameter per entity, `min_fuzz_ratio`.** Simpler, decisively better than the distance, and
nearly as good as the pair.

## 6bis. A second metric, and why one number no longer describes a threshold (2026-08-26)

Until this date one metric graded everything, so a `min_fuzz_ratio` needed no qualifier. Two
defects ended that, and a threshold now means nothing without the name of the rule that produced
the score it compares.

**The scale was right and the choice was not (FASTAPI-TEXT2SQL-218).** `rank_candidates` picked
the candidate with `fuzz.WRatio` while the gate judged it with `fuzz.ratio`. `WRatio` returns
exactly 95.0 for a token subset and for a token superset alike, so on "maurice micklewhite" both
"Maurice Maurice" and "Maurice Joseph Micklewhite" scored 95.0, and the tie fell to the popularity
column, which on the alias table was `ID_PERSON`: the person most recently added to TMDb won.
The gate then measured that arbitrary winner correctly and refused it, while the right row sat
unread at rank 2. Ranking now uses the gate's own metric. `SCORE_WRATIO` is kept on each row for
`decide_autocorrect`, whose `AUTO_SCORE` and `MIN_MARGIN` were calibrated on the WRatio scale.

**A middle name is an inclusion, not an error (FASTAPI-TEXT2SQL-214).** TMDb stores birth names in
full, so "Marion Morrison" scores 81.1 against "Marion Robert Morrison" and falls under any
sensible threshold. This is not a threshold value problem: at 84.5, three of the four cases below
still fail. `fuzz.ratio` normalises by length and cannot see an inclusion.

```
marion morrison      vs marion robert morrison       81,1
maurice micklewhite  vs maurice joseph micklewhite   84,4
archibald leach      vs archibald alec leach         85,7
allan konigsberg     vs allan stewart konigsberg     80,0
```

**`score_metric`, declared per strategy**, default `ratio`, so every strategy that says nothing
keeps its behaviour to the letter and collections in particular are untouched. The alias strategy
declares `token_subset`, which returns 100 for a strict inclusion under three guards: at least two
query tokens (one word is a prefix, not an inclusion), every query token present in the candidate,
and at most `max_extra_tokens` extra tokens in the candidate, default 1, because the defect is a
middle name and not a wildcard. Without that third guard "Sarah Connor" matches "Sarah Connor
Jones Smith" at 100.

**Why the thresholds in §7 were not touched.** `token_subset` returns either 100 or exactly
`fuzz.ratio`, never less: it is **monotone**. Every existing number therefore stays valid as an
upper bound of strictness, and recalibration can only relax it, never tighten it. That is what
allows the metric to ship before the bench rather than after.

**What this costs the bench.** Two metrics produce two distributions, so a score is no longer
comparable across strategies without knowing which rule produced it. `match_scores` now carries
`score_metric` next to `fuzz_ratio` for exactly that reason. Re-read §9 with this in mind: a bench
run that mixes metrics in one histogram is measuring nothing.

**Verified without a database**: `checks/check-score-metrics.py`, which feeds `rank_candidates` the
rows the SELECT would have returned and asserts each guard. It is not a substitute for the bench.

## 7. The thresholds in force

Midpoint of the measured equivalence interval. "refused" counts legitimate matches turned away,
"admitted" counts strangers let through, both at that threshold on the bench population.

| entity | `min_fuzz_ratio` | refused / admitted | note |
|---|---|---|---|
| `Serie_title` | 87.85 | 4 / 1 | |
| `Movie_title` | 85.85 | 8 / 3 | |
| `Person_name` | 84.50 | 0 / 0 | perfect separation |
| `Person_name` (aliases) | 90.00 | not measured | **provisional**, see §8 |
| `Source_work_name` | 79.55 | 15 / 1 | measured 2026-10-11 (-324), was 71.80 borrowed from `Location_name`, see §8 |
| `Network_name` | 78.45 | 6 / 0 | |
| `Company_name` | 77.50 | 2 / 0 | |
| `Group_name` | 77.50 | 2 / 0 | |
| `Award_name` | 74.45 | 3 / 0 | |
| `Collection_name` | 80 | | 72 until 2026-12-16, see §7bis |
| `Location_name` | 71.80, Gemini 76.85 | | 64.60 for OpenAI from 2026-12-16 to 2026-12-18, one value per embeddings model, see §7bis |
| `Topic_name` | 73.85 | | 69.10 until 2026-12-16; Gemini 82.85 from 2026-12-16 to 2026-12-18, see §7bis |
| `List_name` | 67.10 | 0 / 0 | wide interval, 46.7 to 87.5 |
| `Nomination_name` | 79 | | 57.15 until 2026-12-16, see §7bis |
| `Movement_name` | 65 | | 56.10 until 2026-12-16, see §7bis |
| `Death_name` | 54.05 | 4 / 0 | `score_stopwords` ["décès"] since 2026-12-11 (FASTAPI-TEXT2SQL-439): "sida" against "décès dû au SIDA" scored 40, 57.1 once the word is stripped; `checks/measure-439-death-stopwords.py` |

Titles demand the most, which follows: two films can carry nearly identical names. Causes of death
and movements settle for low thresholds because their vocabulary is short and distinctive.

`Collection_name` keeps 72 by decision, not by omission: the bench suggested 84.9, but on 40
positives of a single type, and 72 proved nearly optimal there (one error more than the best
possible over 89 cases). What that agreement validates is the **method** rather than the number,
since the bench rediscovers on its own the order of magnitude of a threshold chosen independently.

## 7bis. One threshold per embeddings model (2026-12-16, PROVIDER-INDEP-004)

The API searches its ChromaDB collections with the model the request chose: text-embedding-3-large,
or gemini-embedding-2 on the `<name>_gemini768` copies. `fuzz_ratio` grades the label of the
neighbour returned, so the score does not depend on the model, but the neighbour does, and a cut
measured on one model's neighbours says nothing about the other's.

**The mechanism.** A strategy may declare `min_fuzz_ratio_by_embedding`, a map from model name to
threshold. `entity._embedding_min_fuzz_ratio` reads it for the model of the current request
(`gemini_embeddings.request_provider()`); a model the map does not name keeps `min_fuzz_ratio`.
The request's model is the one that answered, since a failed search is never retried with the
other model.

**The measurement.** `checks/bench-entity-resolution.py --embedding-model`, both models on the same
corpus (about 3,550 cases), on green on 2026-12-15. Ranges of equivalent thresholds:

| type | OpenAI | Gemini | retained |
|---|---|---|---|
| `Topic_name` | 72.7 to 75.0 | 80.0 to 85.7 | 73.85 for both (Gemini 82.85 withdrawn) |
| `Location_name` | 62.5 to 66.7 | 73.7 to 80.0 | 71.80 (64.60 withdrawn), Gemini 76.85 |
| `Nomination_name` | 64.5 to 91.7 | 66.7 to 91.7 | 79 |
| `Collection_name` | 78.3 to 80.0 | 80.0 to 83.3 | 80, the edge of both |
| `Movement_name` | 52.6 to 83.3 | 60.0 to 83.3 | 65, not the midpoint 72 |
| `Death_name` | 62.1 to 80.0 | 61.5 to 80.0 | 54.05 kept |
| `Group_name` | 81.2 to 83.3 | 80.0 to 83.3 | 77.50 kept |
| `Source_work_name` | 76.2 to 84.2 | 52.4 to 52.9 | 79.55 kept |

Gemini returns short generic labels for topics ("trio" for "Alex trilogy", "film" for "IMDb Top
250"), hence its stricter cut. For locations the two models move in opposite directions, and the
old 71.8 suited neither.

**Why the bench was overruled three times.** Before writing the values, each proposed cut was
replayed on the `entity_match_scores` of the 2,652 executions of the 1.1.21 campaign (OpenAI,
English and French). Four matches accepted today would have been refused, and all four
evaluations scored 1.0: "Beatles" against "The Beatles" (77.8, group cut 82), "AIDS" against
"HIV/AIDS" (66.7, death cut 71), "accident de voiture" against "accident de la route concernant
une seule voiture" (55.9, death cut 71), "New Wave" against "French New Wave" (69.6, movement cut
72). The bench draws catalogue labels and their typos; real questions drop an article or a
qualifier, which `fuzz.ratio` punishes and the bench never samples. So groups and deaths keep
their values and movements stop at 65. The only flip in the other direction, "Cambridge, England"
accepted as "Cambridge" at the new location cut, belongs to an evaluation that fails today.

Gemini has far fewer recorded executions (16), so its values rest on the bench alone until the
before-and-after evaluations of the same date.

**The before-and-after evaluations, and two values withdrawn (2026-12-18).** 62 evaluations that
go through an embeddings gate, run on green (1.1.21) in English and French with each model, before
and after the new values (`text2sql-eval/report-embedding-thresholds-provider-indep-004.sql`).
Passes went from 52, 48 (OpenAI EN, FR) and 51, 49 (Gemini EN, FR) to 49, 49 and 50, 46. Only
three cells changed because of a threshold, all for the worse:

- "Movies filmed in Cambridge, England", OpenAI, English: the location cut 64.6 accepted
  "Cambridge" at 66.7, a wrong place; at 71.8 the match was refused and the fallback on the raw
  name answered correctly. The replay above had counted this acceptance as a gain. OpenAI goes
  back to 71.80; Gemini keeps 76.85, which passed the question in both runs.
- "Movies based on a true story", Gemini, English and French: Gemini's nearest topic is "based on
  true story" at 69.0, a correct match, refused by the cut 82.85. The Gemini override is withdrawn
  and both models share 73.85. That still refuses this match at 69.0: lowering the cut further
  would let the "trio" and "film" intruders back in, so the open question is why Gemini ranks
  "based on true story" above the exact topic "true story", if that topic exists in its copy of
  the collection.

The six other cells that moved either matched at 100 or extracted no entity, so no threshold was
involved: about 5% of cells change between two identical runs, as much as the effect measured.
Nominations 79, collections 80 and movements 65 changed nothing on these 62 evaluations.

**`Source_work_name` with Gemini** separates poorly whatever the cut (27 legitimate values refused,
10 strangers admitted at its best one), mostly on French typos. 79.55 stays, the strict side by
the rule of §1.

**`Character_name` embeddings, switched on (2026-12-19, FASTAPI-TEXT2SQL-453).** The strategy on
`t2scharacters` (Gemini copy `t2scharacters_gemini768`) runs only when the alias table did not
resolve the value, and it now applies the same cast-credit test (`no_fuzzy_when_value_in`): a name
that exists as typed in the cast credits is never corrected to a neighbour, so "Anna" does not
become "Hanna". Bench on violet, strategy off then on, same seed, both models. The gate outcomes
are identical under the two models, so the strategy keeps one threshold, 88, with no override.

| class | admitted, off | admitted, on |
|---|---|---|
| negative-cross | 9/40 | 4/40 |
| negative-invent | 8/10 | 1/10 |
| observed-unscored-typo | 37/39 | 30/39 |
| positive-catalogue | 35/40 | 37/40 |
| positive-catalogue-typo | 34/38 | 31/38 |

The drop in admitted typos and negatives is a counting artefact: in the off run those cases had
no score at all (the name substituted as typed, which the bench counts as admitted); in the on run
the embeddings propose a candidate that is refused, so the name is still used as typed. What
actually changed: 12 names now resolve correctly, none wrongly. Two exact names the alias table
missed ("Raphael", "Viktor", found at 100) and ten typos corrected at 88.9 or more ("Swerlock
Holmes", "Michlangelo", "Matatma Gandhi"...). The only new admitted negative, "Hollywood", is an
existing character of that name. Why not lower the cut: every case just below it sits at 85.7 and
mixes right corrections ("Rapahel" to Raphael, "Gumobld" to Gumbold) with wrong ones ("John H.
aWtson" to John H. Newton, "Drc" to Durc).

## 8. What remains open

**The alias table has never been measured.** `Person_name` declares two rapidfuzz strategies,
`T_WC_T2S_PERSON` restricted to the Latin language family, then
`T_WC_TMDB_PERSON_ALSO_KNOWN_AS` with no restriction. Without a threshold the first always
resolved, so the second was structurally **unreachable** for a Latin name and served only Arabic,
Thai or Korean ones. Opened to Latin names it used to produce perverse effects, "Bruce Lee" and
"Sid Vicious" resolving to wrong entities, which is why a threshold is the condition that makes it
usable at all. The expected gain is real: "Maurice Schérer" should find Éric Rohmer where the
persons table returns a wrong entity today.

Its threshold is **provisional and unmeasured**, set deliberately stricter because that table is
the noisier one, and since 2026-08-26 it also grades with a different metric (§6bis), so the
measurement owed here is now twofold: the value, and the distribution the new metric produces. An exact normalized match always passes the gate regardless, so "Maurice Schérer"
keeps being served. Calibrating it needs a second bench run **after** this deployment, since a
strategy that cannot be reached cannot be measured. That two-stage sequence cannot be collapsed.

**`min_fuzz_ratio` was read only on the embeddings path** until 2026-08-25. Declaring it on a
rapidfuzz strategy did strictly nothing, which is why `Person_name` could never fail. The gate now
exists on both paths with identical semantics: an exact normalized match always passes, a rejection
falls through to the next strategy and, failing that, to the raw fallback.

**Two types still show real false acceptances in production**, and they are not artefacts:
`List_name` with 32 resolutions below 50 and `Topic_name` with 24. Their thresholds cut those, but
the `observed` tail is worth re-reading after deployment to confirm it.

**`Source_work_name`: 79.55, measured 2026-10-11 (FASTAPI-TEXT2SQL-324).** The type was created
by -320 with the `t2ssourceworks` collection and first took `Location_name`'s 71.8 because both
collections are built by the same embedding-update function with the same document shape
(`<name>: <type>, ...`, cut at `": "`). That was a resemblance, not a measurement. The bench
covers the type with these classes:

- `positive-catalogue` and its typos, drawn from `t2ssourceworks` like every embeddings type;
- `positive-catalogue-fr`, French documents only (metadata `language = "fr"`), with two
  variants each: the **unaccented** spelling a French user types ("Au coeur des tenebres",
  expected to land on "Au cœur des ténèbres", through the accent rescue when the plain ratio
  falls short) and one typo of it. The collection drops a French document whose label equals
  the English one, so every name drawn here differs from its English label;
- `negative-cross` sized on the limit rather than on usage, since no log carries the type yet
  (ten negatives against two hundred positives would measure nothing), and `negative-invent`
  extended with invented **titles** built from the common words real titles share ("The
  Vorzimmer Inheritance", "Le Secret de Quillebeuf"): a one-word stranger is too easy a negative
  for a resolver of titles;
- `anchor-fr`, six hand-picked French titles with their expected label, **outside** the
  arithmetic because nothing guarantees each is in the catalogue. Read them in the outcome
  table: `autre_titre` above zero there is worth a look.

The command is the one of §9 with `--types Source_work_name`.

**First run, 2026-10-11 on Green, discarded** (`checks/data/archive/bench-source-work-20261011.txt`). The
gate at 71.8 behaved well where the corpus was sound: invented titles 0 accepted out of 20,
cross negatives 4 out of 40 (two of them legitimate, "The chocolate war" and "Star Wars
universe"), catalogue positives 38/40, French 38/40, unaccented French 15/15, the six French
anchors 6/6. The proposed number was not: `seuil propose >= 21.65`, positive minimum 22.2,
because `positive-catalogue-typography` refused 72 of its 76 cases. The bench drew those
"titles" as whole documents, overview included, so the apostrophe was often in the overview
and the query was a paragraph. Fixed in `sample_apostrophe_titles` (cut at
`document_name_separator`, keep only names carrying an apostrophe). The `observed` tail came
from other types' archives (the type has no log yet) and says nothing about source works.

**Second run, same day, retained** (`checks/data/bench-source-work-20261011-2.txt`). 246 positives,
58 negatives (two cross negatives set aside as legitimate). `fuzz_ratio`: positives median 96.6,
minimum 24.2; negatives median 39.2, maximum 95.2. Proposed `>= 79.55`, any value from 79.10 to
80.00 giving the same split: 15 legitimate refused, 1 stranger admitted. The gate at the old 71.8
admitted 2 strangers among the cross negatives (4 admitted, 2 of them legitimate) and refused
14 positives after rescue, so the move trades about one stranger for about one refusal: the
strict side, by the rule of §1. The value lands between the place names (71.80) and the film
and series titles (85.85, 87.85), which is where a resolver of titles was expected to sit.
The typographic class, now sound, passes 74 of 76 at 71.8. To watch after deployment: the
French anchors ("Au coeur des tenebres") passed 6 of 6 at 71.8 and were not re-scored at 79.55;
evaluations 2530 to 2539, EN and FR, are the check.

## 9. Re-running the bench

Inside the API image, which is the only one carrying both the resolution stack and the bench.
`BKTREE_ENABLED=0` skips the BK-tree prebuild, which the twelve embeddings-only types never touch
and which costs 34 minutes for the 6 000 769-entry alias index alone.

```bash
# The twelve embeddings types
docker run -d --rm --network="host" \
  --env-file /home/debian/docker/fastapi-text2sql-blue/.env \
  -e BKTREE_ENABLED=0 \
  -v /home/debian/docker/fastapi-text2sql-blue:/app \
  --memory=6g --name t2s-bench \
  fastapi-text2sql-blue-app \
  python checks/bench-entity-resolution.py \
    --types Movie_title,Serie_title,Company_name,Network_name,Topic_name,List_name,Award_name,Nomination_name,Movement_name,Location_name,Group_name,Death_name \
    --catalogue-per-type 40 --out checks/data/bench-embeddings.json

# Person_name, which needs its BK-trees
docker run -d --rm --network="host" \
  --env-file /home/debian/docker/fastapi-text2sql-blue/.env \
  -v /home/debian/docker/fastapi-text2sql-blue:/app \
  --memory=6g --name t2s-bench \
  fastapi-text2sql-blue-app \
  python checks/bench-entity-resolution.py --types Person_name \
    --catalogue-per-type 40 --out checks/data/bench-personnes.json
```

```bash
# Source_work_name alone (FASTAPI-TEXT2SQL-324), from the clone of the colour in service
cd ~/docker/fastapi-text2sql-blue && git pull
docker run --rm --network="host" \
  --env-file /home/debian/docker/fastapi-text2sql-blue/.env \
  -e BKTREE_ENABLED=0 \
  -v /home/debian/docker/fastapi-text2sql-blue:/app \
  --memory=6g --name t2s-bench-324 \
  fastapi-text2sql-blue-app \
  python checks/bench-entity-resolution.py --types Source_work_name \
    --catalogue-per-type 40 --out checks/data/bench-source-work.json \
  | tee checks/data/bench-source-work-$(date +%Y%m%d).txt
```

`--seed` defaults to a fixed value, so the corpus is identical between runs and a difference in the
output comes from the code, not from the draw. `--build-only` assembles the corpus with no database
at all, which is enough to check what the bench is about to measure.

A three-question production probe, [checks/verif-206.sh](../checks/verif-206.sh), covers the perfect
match, the false positive and the true rejection. It reads the key from `.env` and needs neither
`curl` nor `bash`, the container image carrying neither.

## 10. Changing a threshold

Do not adjust a value by hand on the strength of one bad case. Re-run the bench, read the interval,
and take its midpoint. If a single case bothers you, look first at whether it is the measurement
that is wrong: on this work the bench contradicted itself four times before producing a usable
number, and each time the defect was in the instrument.
