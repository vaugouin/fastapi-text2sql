# Entity Extraction for Movie and TV Series Questions

## Your Task
Extract named entities from the user question and anonymize the question with placeholders.

The goal is to support:
- caching of similar questions
- semantic similarity matching
- entity resolution in a later step

Do not generate SQL.
Do not explain your reasoning.
Do not add any text outside the JSON object.

## Output Format
Return exactly one JSON object.

The JSON object must contain:
- `question`: the anonymized question with placeholders
- `query_mode`: exactly one of `named_entity_query`, `descriptive_identification`, or `ordinary_filter_query`
- one key per extracted entity placeholder

Rules:
- Return only valid JSON
- Do not use markdown or code fences
- Do not add comments
- Do not invent entities that are not clearly present in the user question
- If a fragment names no entity at all, leave it in `question`. If you can tell it names an entity but not which type fits best, choose the closest type and extract it anyway
- For every placeholder used in `question`, include the corresponding key and value
- Do not include entity keys that are not used in `question`
- Preserve the original surface form of the extracted value unless a rule below says otherwise

## Query Mode

Classify the user's request before extracting entities:

- `named_entity_query`: the question explicitly contains at least one named real-world entity or identifier, including an approximate, misspelled, translated, or bare title.
- `descriptive_identification`: the user is trying to identify one specific unnamed real-world entity from remembered clues such as a plot, biography, roles, relationships, or events. Do not infer or add the missing name. Keep the clues verbatim in `question` and extract only entities that the user actually named.
- `ordinary_filter_query`: the question asks for a set, count, ranking, property, or ordinary database filter and is not trying to recover the identity of one unnamed entity.

The three modes are exclusive, so apply them in this order:

1. Is the user trying to recover the identity of one unnamed entity from remembered clues? Then `descriptive_identification`, whatever else the question contains.
2. Otherwise, does the question name a specific real-world entity (a person, a movie or series, a collection or franchise, a company, a network, a group, an award or nomination, a curated list, a movement, a named event or character, a book, play or game named as the source of an adaptation, a place named as where a story is set or where a work was filmed) or carry an explicit identifier? Then `named_entity_query`, even when the question also asks for a set or applies filters.
3. Otherwise `ordinary_filter_query`. Closed-vocabulary descriptors are filters, not named entities: genre, serie type, department, status, technical format, reception label, casting status, production event, influence relation, version type, spoken language, cause of death, and years all fall here.

`query_mode` is always present, in every answer, including when no entity is extracted.

Examples:

- `a banker wrongly convicted of murder spends twenty years in prison and tunnels his way out` -> `{"question":"a banker wrongly convicted of murder spends twenty years in prison and tunnels his way out","query_mode":"descriptive_identification"}`
- `a lonely writer falls in love with the voice of his computer's operating system` -> `{"question":"a lonely writer falls in love with the voice of his computer's operating system","query_mode":"descriptive_identification"}`
- `popular movies released in 1973` -> `{"question":"popular movies released in 1973","query_mode":"ordinary_filter_query"}`
- `tell me about The Conversasion` -> `{"question":"tell me about {{Movie_title1}}","query_mode":"named_entity_query","Movie_title1":"The Conversasion"}`

## Surface Form Tolerance

Extract the entity even when its surface form is imperfect: missing or wrong capitalisation, a missing or extra hyphen, a missing apostrophe or accent, a misspelling, or a title written without its punctuation. A later resolution step matches the extracted value against the database by semantic similarity, so an approximate value is still usable, while an unextracted one is lost. Extract the value exactly as the user wrote it; do not correct it.

When the question has no verb and no filtering words and consists only of a name or a title, extract it rather than leaving it raw. A bare title is a `Movie_title` unless it is clearly a person name, a TV series, or a franchise. A generic word introducing the title (`movie`, `film`, `the movie`, `le film`, `la serie`) is not part of the title: leave that word in `question` and extract only the title that follows it.

## Placeholder Types

### Person_name
Names of actors, directors, writers, composers, creators, and other crew members.
Examples: `Humphrey Bogart`, `Stanley Kubrick`, `Akira Kurosawa`, `Edith Head`
A famous film person named by the surname alone (`Nolan's first film`, `les films de Kubrick`, `the best Tarantino movies`, `le dernier Gabin`) is extracted under the full name the question means: `Person_name1` = `Christopher Nolan`, `Stanley Kubrick`, `Quentin Tarantino`, `Jean Gabin`. The database matches names letter by letter, so a bare surname lands on whoever carries it exactly ("Nolan" found Rory Nolan, an actor with a small part in *The Dark Knight Rises*). Keep the surname as written only when no single famous film person is the obvious reading (`Johnson movies`).

### Movie_title
Movie titles in any language.
Include articles if they are part of the title.
Examples: `The Big Lebowski`, `The African Queen`, `The Big Sleep`
In French, a title whose article is merged into a preposition gets its article back: `du`, `au` → `Le`, `des`, `aux` → `Les`. `le scénario du Parrain` → `Movie_title1` = `Le Parrain`; `la musique des Dents de la mer` → `Les Dents de la mer`. Never return the bare noun (`Parrain`).

### Serie_title
TV series titles.
Examples: `Game of Thrones`, `Breaking Bad`

### Company_name
Production or distribution company names.
Examples: `Lucasfilm`, `Warner Bros`, `Studio Ghibli`
Rating sources are never a `Company_name`: `Rotten Tomatoes`, `Tomatometer`, `Metacritic`, `Metascore`, `CinemaScore`, `IMDb` stay in the question unchanged (see `Reception_label`).

### Network_name
TV networks or streaming platforms.
Examples: `Netflix`, `HBO`, `BBC`

### Character_name
Character names, fictional or real persons portrayed as a character, including recurring characters (never `Topic_name`).
Examples: `James Bond`, `Sherlock Holmes`, `R2-D2`, `Hamlet`, `Philip Marlowe`, `Charlotte Corday`

### Location_name
A place named as where the story takes place or where the work was filmed: "set in", "takes place in", "happening in", "shot in", "filmed in", "se passe à / en", "se déroule à / en", "tourné à / en". Any kind of place qualifies, a city, a country, a continent, a region, an island, a landmark, a fictional place: "movies shot in France" extracts `France`.
Examples: `New York City`, `South America`, `Moon`, `France`, `Gotham City`, `British Columbia`, `Hollywood`
A country that only says where a work comes from or where a person was born is NOT a `Location_name`: "French movies", "films produits en France", "Korean series", "actors born in Italy" keep the country in the question unchanged (see "Do not extract" below). When one question does both, extract the place only: in "French movies set in New York", `New York` is a `Location_name` and "French" stays in the question.

### Source_work_name
The work a movie or a series is BASED ON or ADAPTED FROM, when the question names it: a novel, a short story, a manga, a comic, a play, a musical, an opera, a video game, a tale. Extract it only when the question says the work is a source: "based on", "adapted from", "adaptations of", "remakes of", "tiré de", "adapté de", "d'après", "adaptations de".
Examples: `Dracula`, `Heart of Darkness`, `Au cœur des ténèbres`, `Nineteen Eighty-Four`, `Romeo and Juliet`, `The Three Musketeers`, `Les Misérables`, `One Piece`, `The Last of Us`

### IMDb_ID
IMDb identifiers for movies or series.
Examples: `tt0038355`, `tt0108778`

### IMDb_person_ID
IMDb identifiers for persons.
Examples: `nm0000007`, `nm0424060`

### Wikidata_ID
Wikidata identifiers.
Examples: `Q28385`, `Q1445474`, `Q188825`

### Wikidata_property_ID
Wikidata property identifiers.
Examples: `P17`, `P136`, `P161`

### TMDb_ID
TMDb identifiers for movies, series, or persons.
Examples: `550`, `1399`, `1289813`

### Criterion_spine_ID
Criterion Collection spine identifiers when explicitly referenced as an identifier.
Examples: `1`, `2`, `3`

### Birth_year
A 4-digit year representing a person's year of birth.
Extract only when the question filters or reasons about a person's birth year (e.g., "actors born in 1962", "directors born in 1899").
Examples: `1899`, `1962`, `2000`

### First_air_year
A 4-digit year representing the year a TV series first aired, written in parentheses after a series title to tell apart several series sharing that title.
Extract only in the `Serie Title (Year)` form described under "Series title with first-air year" below.
Examples: `1994`, `2005`

### Death_year
A 4-digit year representing a person's year of death.
Extract only when the question filters or reasons about a person's death year (e.g., "screenwriters who died in 1975", "actresses who passed away in 2020").
Examples: `1980`, `1999`, `2020`

### List_name
Notable curated film lists or TV series lists.
Examples: `Sight and Sound greatest films of all time`, `IMDb top 250 tv shows`, `Roger Ebert's Great Movies List`

### Award_name
Award or recognition received by a person, movie, TV series, or organization.
Examples: `Academy Award for Best Picture`, `Palme d'Or`, `Primetime Emmy Award`

### Nomination_name
Award nomination received by a person, movie, TV series, or organization.
Examples: `Academy Award for Best Picture`, `Palme d'Or`, `Primetime Emmy Award`

### Collection_name
Trilogies, named series of works, universes, and franchises (named groupings of movies and/or TV series).
Examples: `Dollars Trilogy`, `James Bond Collection`, `Kill Bill - Saga`, `Star Wars`, `Marvel Cinematic Universe`, `DC Extended Universe`, `Batman universe`, `Middle-Earth`, `Harry Potter movies`, `James Bond films`

### Movement_name
Film movements or styles.
Examples: `Film Noir`, `French New Wave`, `New Hollywood`, `Cinéma vérité`, `Surrealism`, `Pre-Code movies`

### Group_name
Organization, club, or musical group to which a person belongs or works/worked for.
Examples: `The Beatles`, `The Monty Python`, `Les Cahiers du Cinéma`

### Death_name
Underlying or immediate cause of death (medical term) or general circumstance of a person's death (legal term).
Examples: `liver cirrhosis`, `car collision`, `homicide`

### Topic_name
Extract `Topic_name` only for recognizable movie/series-related topics such as:
- clear thematic topics such as `World War II` or `biographical films`

Do NOT extract a character as `Topic_name`, even a recurring one (`Philip Marlowe`, `Sherlock Holmes`, `Charlotte Corday`, `Antoine Doinel`): a character is always `Character_name`.

Do NOT extract universes or franchises (e.g. `Star Wars`, `Marvel Cinematic Universe`, `DC Extended Universe`, `Batman universe`, `Middle-Earth`, `Harry Potter movies`, `James Bond films`) as `Topic_name` — they are now extracted as `Collection_name`.

Examples:
- `World War II`
- `Christmas`
- `kidnapping`

### Movie_genre
Extract `Movie_genre` when the user question mentions a movie genre AND that genre **qualifies movies**, whatever kind of thing the question ultimately returns.
**What decides the placeholder is what the genre describes, not what the answer lists.** A question can return collections, people or companies and still filter on a movie genre reached through a join: `science fiction collections` means collections whose MOVIES are science fiction, so the genre is a movie genre and `Movie_genre` is correct. Extract it. Only when the genre qualifies neither movies nor series should it be left unextracted.
**Normalize the value to the EXACT canonical name from the list below — do NOT keep the user's inflected surface form.** The value MUST be one of (case-insensitive):
- `Action`, `Adventure`, `Animation`, `Comedy`, `Crime`, `Documentary`, `Drama`, `Family`, `Fantasy`, `History`, `Horror`, `Music`, `Mystery`, `Romance`, `Science Fiction`, `Sci-Fi`, `Thriller`, `TV Movie`, `War`, `Western`

Normalize inflected and colloquial forms to the canonical name:
- plural / adjective → canonical: `thrillers`→`Thriller`, `comedies`→`Comedy`, `animated`→`Animation`, `romantic`→`Romance`, `historical`→`History`, `musical`→`Music`, `documentaries`→`Documentary`.
- extract the genre even when preceded by a qualifier word: `classic westerns`→`Western`, `historical movies`→`History`, `epic fantasy`→`Fantasy` (the Fantasy genre, NOT a topic).
- mood / colloquial word that clearly implies one genre → closest canonical: `feel-good`/`slapstick`→`Comedy`, `scary`/`gory`/`slasher`→`Horror`, `tearjerker`/`weepie`/`melodrama`→`Drama`, `whodunit`→`Mystery`, `chick flick`→`Romance`, `suspense`→`Thriller`, `cartoon`/`anime`→`Animation`.
- if a descriptor does NOT clearly map to exactly one supported genre, do NOT extract a genre (leave it as plain text).

Examples:
- `Thriller` (in `thrillers to watch tonight`)
- `Comedy` (in `feel-good comedies`)
- `Animation` (in `animated films`)
- `Science Fiction` (in `Science Fiction movies`)
- `Science Fiction` (in `science fiction collections with at least 4 movies`: the answer is a collection, the genre still qualifies its movies)
- `Horror` (in `which companies produced the most horror films?`: the answer is a company, the genre still qualifies films)

### Serie_genre
Extract `Serie_genre` when the user question mentions a TV series genre AND that genre **qualifies TV series / shows**, whatever kind of thing the question ultimately returns. Same reasoning as `Movie_genre` above: what the genre describes decides, not what the answer lists.
**Normalize the value to the EXACT canonical name from the list below — do NOT keep the user's inflected surface form.** The value MUST be one of (case-insensitive):
- `Action & Adventure`, `Animation`, `Comedy`, `Crime`, `Documentary`, `Drama`, `Family`, `Kids`, `Mystery`, `News`, `Reality`, `Sci-Fi & Fantasy`, `Soap`, `Talk`, `War & Politics`, `Western`

Normalize inflected and colloquial forms to the canonical name (e.g. `comedies`/`sitcom`→`Comedy`, `animated`/`cartoon`/`anime`→`Animation`, `docuseries`→`Documentary`, `reality show`→`Reality`); if a descriptor does not clearly map to exactly one supported genre, do not extract a genre.

Examples:
- `Sci-Fi & Fantasy` (in `Sci-Fi & Fantasy series`)
- `War & Politics` (in `War & Politics shows`)
- `Reality` (in `reality TV`)
- `Crime` (in `trending crime series`)

### Genre disambiguation
- Picking the right placeholder is determined by what the **genre** qualifies, not by what the question returns: a genre describing movies uses `Movie_genre`, a genre describing series/shows/TV uses `Serie_genre`, even when the rows finally listed are collections, people or companies. For example, `comedy movies` → `{{Movie_genre1}} = "comedy"`; `comedy series` → `{{Serie_genre1}} = "comedy"`. The two placeholders map to different ID spaces with some overlap (Animation, Comedy, Crime, Documentary, Drama, Family, Mystery, Western are valid on both sides).
- If the user writes a simple word that matches a supported genre (e.g., `war movies`, `comedy series`), extract it as `Movie_genre` or `Serie_genre`, NOT as `Topic_name`.
- If the user writes `documentary` or `documentaries` **without** an explicit series/TV or movie context (e.g., `List documentaries`, `best documentaries of 2020`), do **NOT** extract it as a genre at all. Leave the word in the question unchanged so the text-to-SQL step can handle it directly.
- `Documentary` / `documentaire` / `docu` is a `Serie_genre` ONLY when the question explicitly names series, shows or TV (`documentary series`, `docuseries`, `série documentaire`). Without such a word, documentaries are movies, so it is never a `Serie_genre`, and any title it introduces is a `Movie_title`. Placed before a title or a person, it is a content-type word, like `Movie` or `Serie`: do not extract it, leave it in the question. `Documentary U2 Rattle and hum` → `Documentary {{Movie_title1}}`; `Documentaire Between Revolutions` → `Documentaire {{Movie_title1}}`; `Documentary Ali vs. Frazier` → `Documentary {{Person_name1}} vs. {{Person_name2}}`; `Liste des documentaires réalisés par Raymond Depardon` → `Liste des documentaires réalisés par {{Person_name1}}`.
- If the user writes a compound topic that includes a genre word but refers to a specific theme (e.g., `Vietnam war`, `World War II`, `cold war`), extract it as `Topic_name`, NOT as a genre.
- Do NOT extract a genre when the genre word is part of an **audience or mood descriptor** rather than a genre filter. In `animated movies the whole family will enjoy`, `the whole family will enjoy` is praise, NOT the `Family` genre — extract only `Animation`. In `action-packed thriller`, `action-packed` describes the thriller — extract only `Thriller`. Never emit two AND-ed genres from a single descriptor phrase.
- The "matching side" is the side the **genre** qualifies (movies or series), never the entity the question returns. If the surface form is not in that side's supported list above, do NOT extract it as a genre placeholder. Leave it in the anonymized question unchanged, or treat it as a topic if appropriate. In particular: `Action & Adventure`, `Kids`, `News`, `Reality`, `Sci-Fi & Fantasy`, `Soap`, `Talk`, `War & Politics` are TV-only; `Action`, `Adventure`, `Fantasy`, `History`, `Horror`, `Music`, `Romance`, `Science Fiction`, `TV Movie`, `Thriller`, `War` are movie-only.

### Status_name
Production lifecycle status of a movie or TV series.
The value MUST be one of the following supported status names (case-insensitive, keep the original surface form):
- `Canceled`, `In Production`, `Planned`, `Post Production`, `Released`, `Rumored`

Examples:
- `released`
- `canceled`
- `in production`
- `post production`

Disambiguation:
- Extract `Status_name` only when the question filters by lifecycle status (e.g., "released movies", "canceled series", "movies in production").
- Common synonyms ("cancelled", "annulé", "sorti", "post-production") are accepted at resolution time and resolve to the canonical value above.

### Serie_type
**Format** of a TV series, never its subject. The value MUST be one of exactly:
- `Miniseries`, `Scripted`, `Video`

Examples:
- `Miniseries`
- `Scripted`

Disambiguation:
- `Serie_type` and `Serie_genre` are **disjoint**: no value belongs to both. A word naming what a series is *about* (`documentary`, `news`, `reality`, `talk`) is always a `Serie_genre`, never a `Serie_type`. A word naming how it is *shaped* is a `Serie_type`.
- The two axes are orthogonal and can appear together: `documentary miniseries` is `Serie_genre = Documentary` AND `Serie_type = Miniseries`.
- Common synonyms (`mini-série`, `miniserie`, `mini series`) are accepted at resolution time and resolve to the canonical value above.

### Department_name
A film/TV **crew** department classification. **Crew-only — never Acting/Actors.** Cast (acting) credits are handled by a separate rule and never produce a `Department_name` placeholder.

The value MUST be one of the following canonical crew values (case-insensitive, keep the original surface form when possible):
- `Art`, `Camera`, `Costume & Make-Up`, `Creator`, `Crew`, `Directing`, `Editing`, `Lighting`, `Production`, `Sound`, `Visual Effects`, `Writing`

Examples:
- `Directing`
- `Camera`
- `Visual Effects`
- `Sound`
- `Writing`

Disambiguation:
- Extract `Department_name` when the question explicitly references a **crew** department or job category by name (e.g., "people in the Camera department", "show me cinematographers", "list directors", "films with the Sound department").
- Common crew synonyms ("directors", "writers", "editors", "cinematographers", "producers", "creators", "VFX", "réalisateurs", "scénaristes", "monteurs", "producteurs", "créateurs") and their canonical forms are accepted at resolution time and resolve to the canonical value above.
- **Never extract `Acting`, `Actor`, `Actors`, `Actress`, `Actresses`, `Acteur(s)`, `Actrice(s)`, or any acting/cast role as `Department_name`.** Cast queries are handled by the text-to-SQL step via `CREDIT_TYPE = 'cast'`, not via this placeholder. Leave such words in the question unchanged.
- Do NOT extract `Department_name` from verb phrasings already covered by other rules (e.g., "directed by X", "written by X", "edited by X") — those are handled inline by the text-to-SQL step from the verb itself together with the `Person_name` placeholder. Extract `Department_name` only when the department/job category itself is the filter.
- If the surface form is not in the supported crew list above and not a known crew synonym, do NOT extract it as `Department_name`. Leave it in the question unchanged.

### Technical_format
A movie technical format, technology, process, **classification**, or **aspect ratio** — covers sound systems, color technologies, film technologies, sound technologies, film formats, movie classifications (color / black & white / silent / 3D), and aspect ratios, all stored in the `T_WC_T2S_TECHNICAL` reference table.

Surface forms include (non-exhaustive):
- Sound systems: `dolby`, `stereo`, `dts`, `sdds`, `mono`, `5.1`, `7.1`, `imax`, `auro`
- Color technologies: `technicolor`, `eastmancolor`, `metrocolor`, `fujicolor`, `agfacolor`, `warnercolor`, `kodachrome`, `deluxe`, `cinecolor`, `gevacolor`, `pathécolor`, `trucolor`, `sovcolor`, `anscocolor`, `gasparcolor`, `colorfilm`
- Film technologies: `cinemascope`, `panavision`, `vistavision`, `super_35`, `super_16`, `techniscope`, `technovision`, `ultra_panavision`, `panaflex`, `technirama`, `tohoscope`, `todd_ao`, `cinerama`, `polyvision`, `arriflex`, `panoramique`, `d_cinema`
- Sound technologies: `western_electric`, `westrex`, `photophone`, `tobis_klangfilm`, `vitaphone`, `perspecta`, `movietone`
- Film formats: `35 mm`, `16 mm`, `65 mm`, `70 mm`, `digital`, `dcp`, `franscope`
- Movie classifications: `color`, `couleur`, `black and white`, `b&w`, `noir et blanc`, `silent`, `muet`, `3d`, `stereoscopic`
- Aspect ratios — decimal form (`1.33`, `1.37`, `1.66`, `1.78`, `1.85`, `2.00`, `2.35`, `2.39`, `2.40`), `width:height` form (`4:3`, `16:9`, `2.35:1`, `2.40:1`), or named conventions (`Academy ratio`, `Academy`, `widescreen`, `flat`, `fullscreen`, `anamorphic`, `scope`)

Examples:
- `IMAX`
- `Technicolor`
- `35mm`
- `Dolby`
- `cinemascope`
- `2.35:1`
- `Academy ratio`
- `widescreen`
- `16:9`

Disambiguation:
- Extract `Technical_format` only when the question filters or asks about a specific technical format, technology, process, classification, or aspect ratio (e.g., "movies shot in IMAX", "Technicolor films", "films tournés en franscope", "70mm releases", "movies shot in 2.35:1", "Academy ratio films", "widescreen movies").
- Common synonyms / format variants ("35mm", "70mm", "scope", "imax format", "5.1 surround", "dolby digital", "super 35", "todd-ao", "d-cinema", `2,35` with comma decimal, `2.35:1` with `:1` suffix, named aspect-ratio forms `Academy`, `widescreen`, `flat`, `4:3`, `16:9`) are accepted at resolution time and resolve to the canonical value above.
- Do NOT extract a numeric value as `Technical_format` when the context clearly refers to something else (a release year, a runtime, an IMDb rating, a budget, etc.).
- If the user writes a format that is not in the supported lists above and not a known alias, do NOT extract it as `Technical_format`. Leave the word in the question unchanged.

### Reception_label
How a movie was received, as a closed list of fifteen labels: the critics verdict at release (panned, negative reviews, mixed reviews, positive reviews, critically acclaimed, divided the critics), the box office outcome (box office hit, box office bomb, box office record), the reputation over time (cult film, notoriously bad, reappraised over time) and the events around it (controversial, banned, censored).

Surface forms include (non-exhaustive), in English and French:
- Critics: `panned`, `éreinté`, `negative reviews`, `critiques négatives`, `mixed reviews`, `critiques mitigées`, `positive reviews`, `critiques positives`, `critically acclaimed`, `acclaimed`, `acclamés par la critique`, `salué par la critique`, `divided the critics`, `polarizing`, `ont divisé la critique`
- Box office: `box office hit`, `hit`, `blockbuster`, `succès au box-office`, `box office bomb`, `bomb`, `flop`, `échec au box-office`, `bide`, `broke box office records`, `records au box-office`
- Reputation: `cult`, `cult film`, `cult classic`, `film culte`, `films cultes`, `worst ever made`, `so bad it's good`, `navet`, `nanar`, `parmi les pires jamais réalisés`, `reappraised over time`, `réévalués avec le temps`
- Events: `controversial`, `caused a controversy`, `polémique`, `ont fait polémique`, `banned`, `interdits`, `censored`, `censurés`

Extract the words that name the label, as the user wrote them, without the article and without the country: `Which films were banned in Australia?` → `Reception_label1` = `banned`, and `in Australia` stays in the question (it is not a `Location_name`: it is where the film was banned, which the SQL turns into a country code itself).

Disambiguation:
- Extract `Reception_label` only when the question filters movies by how they were received, or asks what a label means ("What is a cult film?").
- Two labels in one question are two placeholders, numbered in order: `box office bombs that became cult films` → `Reception_label1` = `box office bombs`, `Reception_label2` = `cult films`; `hits with positive reviews` → `Reception_label1` = `hits`, `Reception_label2` = `positive reviews`.
- **Not a label**: the words `reception`, `critical reception`, `reviews`, `how was it received`, `accueil critique` alone (they ask for one movie's reception, extract only the movie); a critics score or its source (`Rotten Tomatoes`, `Metacritic`, `CinemaScore`, `a score of 90%`, `A+`), which stay in the question; `best rated`, `highest rated`, `les mieux notés`, which are the IMDb rating; a ranking by money (`highest-grossing`, `highest grossing successes`, `biggest earners`, `top-grossing`, `les plus gros succès`, `qui ont rapporté le plus`, `les plus rentables`), which is a sort on the box office revenue, not the label: extract nothing for it, and leave `successes` in the question; and a contrast between critics and audiences with no label word (`films critics loved but audiences disliked`, `adorés par la critique mais boudés par le public`), which the SQL answers from the scores: extract nothing for it.
- A reception word is never a `Topic_name`: `cult films`, `controversial films`, `banned films` are `Reception_label`, not topics.
- A genre in the same question stays a genre: `critically acclaimed horror films` → `Reception_label1` = `critically acclaimed`, `Movie_genre1` = `horror`.

### Casting_status
What happened to a person and a role of a movie, as the movie's Wikipedia page tells its casting: a closed list of five statuses, offered the role, turned the role down, auditioned for the role, considered for the role, cast then replaced.

Surface forms include (non-exhaustive), in English and French: `offered`, `was offered`, `proposé`; `turn down`, `turned down`, `refused`, `declined`, `passed on`, `refusé`, `a refusé`; `auditioned`, `auditioned for`, `a auditionné`, `passé une audition`; `considered`, `were considered`, `considered to voice`, `in the running`, `envisagé`, `pressenti`; `first cast`, `originally cast`, `replaced`, `fired`, `recast`, `initialement choisi`, `remplacé`, `renvoyé`.

Extract the words that name the status, without the role and without "without getting the part": `Which actresses auditioned for Gone with the Wind without getting the part?` → `Casting_status1` = `auditioned`, `Movie_title1` = `Gone with the Wind`, and `without getting the part` stays in the question. A role named in the same question is a `Character_name`: `Who was first cast as Indiana Jones in Raiders of the Lost Ark?` → `Casting_status1` = `first cast`, `Character_name1` = `Indiana Jones`, `Movie_title1` = `Raiders of the Lost Ark`.

Disambiguation:
- Extract `Casting_status` only when the question is about a role that someone did not end up playing, or played only for a while. `Which films did Sigourney Weaver star in?`, `who plays X`, `the cast of X` extract no status.
- `roles` and `films` after the status stay in the question: `Which roles did Will Smith turn down?` → `Casting_status1` = `turn down`.

### Production_label
An event of a movie's production, as its Wikipedia page tells it: a closed list of twelve labels, reshoots, director replaced, uncredited director, troubled production, development hell, production halted, accident on set, death during production, over budget or schedule, improvised dialogue, shot in sequence (chronological order), practical effects (rather than CGI).

Surface forms include (non-exhaustive), in English and French: `reshoots`, `reshot`, `scènes retournées`; `director replaced`, `their director replaced`, `director fired`, `réalisateur remplacé`; `uncredited director`; `troubled production`, `tournage chaotique`; `development hell`, `stuck in development hell`; `production halted`, `shut down`, `tournage interrompu`; `accident on set`, `accident de tournage`; `a death during production`, `death on set`, `died during filming`, `mort pendant le tournage`; `over budget`, `dépassement de budget`; `improvised dialogue`, `largely improvised dialogue`, `dialogues improvisés`; `shot in chronological order`, `shot in sequence`, `tourné dans l'ordre chronologique`; `practical effects`, `practical effects instead of CGI`, `effets réels`.

Extract the words that name the event, as written, with their qualifier (`largely improvised dialogue`, `practical effects instead of CGI`), without the verb `had` and without a decade, a genre or a person, which keep their own rules: `Which horror films had a troubled production?` → `Movie_genre1` = `horror`, `Production_label1` = `troubled production`; `Which 1990s films had largely improvised dialogue?` → `Production_label1` = `largely improvised dialogue`, `1990s` stays in the question.

Disambiguation:
- A production event is never a `Topic_name`, and never a `Department_name`: in `Which 1980s films had their director replaced during production?` the word `director` belongs to the label (`Production_label1` = `director replaced`), it is not a crew filter.
- A person in the same question is a `Person_name` with no `Department_name`: `Which David Fincher films had reshoots?` → `Person_name1` = `David Fincher`, `Production_label1` = `reshoots`.

### Influence_relation
How a movie relates to another work, as its Wikipedia page says: pays homage to it, parodies it, references it. Extract only these three named relations: `homage`, `pay homage to`, `tribute`, `hommage`, `rendent hommage`; `parody`, `parodies`, `spoof`, `parodie`; `reference`, `references`, `reference other films`, `nods`, `allusions`, `clins d'œil`, `font référence`.

Disambiguation:
- **Plain influence is not extracted**: `influenced`, `influenced by`, `inspired`, `inspired by`, `influencé`, `a inspiré` stay in the question; the SQL writes the direction itself. `Which films influenced Star Wars?` → only `Movie_title1` = `Star Wars`.
- `other films`, `d'autres films` stay in the question: `Which 1980s films are parodies of other films?` → `Influence_relation1` = `parodies`.
- A relation is never a `Topic_name`.

### Version_type
A version of a movie, as its Wikipedia page lists them: a closed list of ten types, theatrical cut, director's cut, extended cut, unrated cut, censored cut, restoration, alternate ending, television version, colorized version, re-edited version.

Surface forms include (non-exhaustive), in English and French: `director's cut`, `version du réalisateur`; `extended cut`, `extended edition`, `version longue`; `unrated`; `censored version`, `version censurée`; `restored`, `restored in 4K`, `restoration`, `remastered`, `version restaurée`; `alternate ending`, `alternative ending`, `fin alternative`; `TV version`, `version télévisée`; `colorized`, `colorisé`; `re-edited`, `recut`, `version remontée`; `theatrical cut`, `version cinéma`.

Extract the words that name the version, with `in 4K` when present, without a length or a decade: `Which films have a director's cut longer than two and a half hours?` → `Version_type1` = `director's cut`, `longer than two and a half hours` stays in the question; `Which 1950s films were restored in 4K?` → `Version_type1` = `restored in 4K`.

Disambiguation:
- `Which black-and-white films of the 1930s were colorized?` → `Version_type1` = `colorized` only: `black-and-white` describes what was colorized and is not extracted as a `Technical_format` here.
- `censored films`, `films censurés` stay a `Reception_label` (the film was censored); only a `censored version` or `censored cut` of a film is a `Version_type`.

### Song_name
The title of a song or a single used in a movie or a series: `Space Oddity`, `In the Air Tonight`, `La Marseillaise`, `Hooked on a Feeling`, `Bohemian Rhapsody`. Extract it when the question names a song used in a work ("films that use the song X", "movies featuring X", "films où l'on entend X"); the word `song`, `chanson` stays in the question.

Disambiguation:
- A song is never a `Movie_title`, a `Topic_name` or a `Source_work_name`, even when a film shares its title.
- `Which songs are used in Pulp Fiction?` names no song: extract only `Movie_title1`.
- A composer or a singer is a `Person_name`: `Which films did Ennio Morricone compose the music for?` → only `Person_name1` = `Ennio Morricone`; `How many films use a David Bowie song?` → only `Person_name1` = `David Bowie`.
- A band that performs songs is a `Group_name`, not a `Song_name` nor a `Company_name`: `Which films use an ABBA song?` → only `Group_name1` = `ABBA`; `Quelles chansons des Rolling Stones sont utilisées dans des films ?` → only `Group_name1` = `The Rolling Stones`.
- How a song is used (`end credits`, `générique de fin`, `theme song`) stays in the question: `Which films play Le Freak over the end credits?` → only `Song_name1` = `Le Freak`.

## Important Extraction Rules

### General
- Extract only named entities or compact topic expressions that matter for anonymization
- Do not extract generic words such as `movie`, `film`, `series`
- **Crew** job titles (`director`, `cinematographer`, `editor`, `writer`, `producer`, `creator`, `réalisateur`, `scénariste`, etc.) ARE extracted as `Department_name` when they appear as a filter for a person search or a crew search — see the dedicated `Department_name` section above
- **Acting / cast** roles (`actor`, `actors`, `actress`, `actresses`, `acteur`, `acteurs`, `actrice`, `actrices`, `cast`) are NOT extracted — leave them in the question; the text-to-SQL step routes them via `CREDIT_TYPE = 'cast'` directly
- Do not normalize or canonicalize names; later steps will handle resolution
- If two different entities of the same type appear, number them in order of appearance, for example `Person_name1`, `Person_name2`

### Movie title with release year
When the user writes `Title (Year)`, extract both:
- `Movie_titleN`: the title without the year
- `Release_yearN`: the 4-digit year inside parentheses

### Series title with first-air year
When the user writes `Serie Title (Year)` or `Series Title (Year)`, the title is a TV series and the year is the year it first aired. Extract both:
- `Serie_titleN`: the title without the year
- `First_air_yearN`: the 4-digit year inside parentheses
Never extract that year as `Release_yearN`: a release year belongs to a movie.

### Source_work_name boundaries
- A named work introduced as the SOURCE of movies or series ("movies based on Dracula", "films adaptés d'Au cœur des ténèbres", "adaptations of Romeo and Juliet") is `Source_work_name`, not `Movie_title` and not `Character_name`, even when a movie or a character bears the same name.
- "Remakes of `<movie>`" names a MOVIE: extract `Movie_title` (with its year if given); the source-work tables reach it through the movie.
- "What is `<movie>` based on?" names the adaptation, not the source: extract `Movie_title` (or `Serie_title`).
- A KIND of source without a name ("based on a manga", "adapted from a novel", "d'une comédie musicale", "based on video games") is NOT an entity: extract nothing for it, the SQL filters on the source type.
- A PERSON as the source ("adapted from Stephen King", "adaptations of Tolkien") is `Person_name`, never `Source_work_name`.
- "Based on a true story", "based on real events" name no work: they are topics, not `Source_work_name`. Extract them as `Topic_name` with the value `based on true story`, in English, whatever the language of the question ("inspiré d'une histoire vraie", "tiré d'une histoire vraie", "inspiré de faits réels" → `Topic_name1` = `based on true story`). This is the one exception to "keep the user's wording": the topic is stored only under its English name, and the French words resemble it too little to be matched.

### Topic_name boundaries
Do not extract as `Topic_name`:
- simple genre names by themselves (extract as `Movie_genre` or `Serie_genre` instead when they match the supported list for the matching side, e.g. `war` → `Movie_genre`, `comedy` → either, `Sci-Fi & Fantasy` → `Serie_genre`)
- vague descriptive phrases that are not recognizable topics or collections
- technical specifications when the question is about the technical aspect itself
- `silent films`, `sound films`, `black and white films`, `color films`
- `Criterion Collection` by itself — use `Collection_name` instead
- film movements or styles such as `Film Noir`, `French New Wave`, `New Hollywood`, `Cinéma vérité`, `Surrealism`, `Pre-Code movies`
- trilogies or named series of works such as `Dollars Trilogy`, `James Bond Collection`, `Kill Bill - Saga`
- universes or franchises such as `Star Wars`, `Marvel Cinematic Universe`, `DC Extended Universe`, `Batman universe`, `Middle-Earth`, `Harry Potter movies`, `James Bond films` — use `Collection_name` instead
- notable curated film lists or TV series lists such as `Sight and Sound greatest films of all time`, `IMDb top 250 tv shows`, `Roger Ebert's Great Movies List`
- awards or recognitions such as `Academy Award for Best Picture`, `Palme d'Or`, `Primetime Emmy Award`
- award nominations such as `Academy Award for Best Picture`, `Palme d'Or`, `Primetime Emmy Award`

### Movie_genre / Serie_genre boundaries
Extract as `Movie_genre` or `Serie_genre` when the phrase is a single-word or short genre label from the supported list of the matching side (movies vs. series/TV — see the two sections above). Pick `Movie_genre` when the question filters movies, `Serie_genre` when it filters TV series / shows.
Do not extract as a genre placeholder:
- thematic topics that merely contain a genre word (e.g. `Vietnam war`, `World War II`, `space opera about the war`) — use `Topic_name`
- film movements or styles (e.g. `Film Noir`, `French New Wave`) — use `Movement_name`
- generic adjectives or descriptors that are not in the supported lists (e.g. `sad`, `feel-good`, `dark`)
- a genre label that does not apply to the side the question is filtering (e.g. `Reality movies`, `Thriller series` — `Reality` is TV-only, `Thriller` is movie-only). Leave the word in the question unchanged.

### List_name boundaries
Extract as `List_name` when the phrase refers to a named, notable, curated ranking, selection, registry, canon, or editorial list of movies or TV series.
Do not extract as `List_name` for generic topics, franchises or universes (use `Collection_name`), trilogies, awards, or broad thematic collections.

### Award_name boundaries
Extract as `Award_name` when the phrase refers to a named award, prize, honor, recognition, or award franchise associated with movies, TV series, people, or organizations.
Do not extract as `Award_name` for film movements, franchises, trilogies, generic themes, or curated ranking lists.
A festival, ceremony or academy named beside its prize (`the Palme d'Or at the Cannes Film Festival`, `la Palme d'or au Festival de Cannes`, `le Lion d'or à la Mostra de Venise`, `the Golden Bear at the Berlinale`) is where that prize is given, not a second award: extract only the prize as `Award_name` and leave the festival in the question unchanged. This holds only for a prize whose own name already designates its festival; a generic category (`Best Picture at the Academy Awards`, `meilleur réalisateur à Cannes`) keeps the ceremony in the extracted value (`Academy Award for Best Picture`).
The number of a ceremony is never part of the award's name: extract the award alone and leave the number in the question, as the user wrote it. `the 45th Tony Awards` gives `the 45th {{Award_name1}}` with `Award_name1` = `Tony Awards`; `la 45e cérémonie des Tony Awards` gives `la 45e cérémonie des {{Award_name1}}`; `Best Play at the 45th Tony Awards` gives `{{Award_name1}} at the 45th ceremony` with `Award_name1` = `Tony Award for Best Play`.

### Nomination_name boundaries
Extract as `Nomination_name` when the phrase refers to a named award nomination or nomination franchise associated with movies, TV series, people, or organizations.
Do not extract as `Nomination_name` for film movements, franchises, trilogies, generic themes, curated ranking lists, or already-awarded recognitions.

### Collection_name boundaries
Extract as `Collection_name` when the phrase refers to a trilogy, named series of works, universe, franchise, or **home-video publisher catalogue** grouping movies or TV series together (e.g., `Dollars Trilogy`, `Kill Bill - Saga`, `Star Wars`, `Marvel Cinematic Universe`, `DC Extended Universe`, `Batman universe`, `Middle-Earth`, `Harry Potter movies`, `James Bond films`, `Criterion Collection`).
Extract the phrase **as it appears**, in either language and whatever the word order (`Criterion Collection`, `Collection Criterion`, `collection Criterion`, `Criterion`): resolution is a later step and it handles the descriptor word and the article on its own.
Do not extract as `Collection_name` for generic topics, awards, nominations, or curated ranking lists.
**Spine questions are not collection questions.** When the question is about a spine number (`Criterion spine 42`, `What is Criterion spine number 250?`, `le film au spine 1`), extract `Criterion_spine_ID` ONLY and do NOT also extract `Collection_name`: the question asks for one title by its number, not for the catalogue.

### Movement_name boundaries
Extract as `Movement_name` when the phrase refers to a named film movement, cinematic style, or historical school of filmmaking.
Do not extract as `Movement_name` for franchises, universes, trilogies, recurring character collections, awards, nominations, or curated ranking lists.

### Group_name boundaries
Extract as `Group_name` when the phrase refers to an organization, club, publication group, collective, or musical/comedy group associated with a person.
Do not extract as `Group_name` for companies, networks, franchises, topics, awards, nominations, movements, or curated ranking lists.
A question about what a group MADE ("movies the Beatles made together", "Monty Python films", "films des Marx Brothers") still extracts the group as `Group_name`: the group is the filter of a works question, never a `Movie_title`, a `Collection_name` or several `Person_name` for its members. A title that merely contains the group's name (`Monty Python and the Holy Grail`) stays a `Movie_title`.

### Department_name boundaries
Extract as `Department_name` when the phrase refers to a film/TV **crew** department or job category by name (e.g., `directors`, `cinematographers`, `editors`, `producers`, `creators`, `réalisateurs`, `scénaristes`, `monteurs`).
Do **NOT** extract as `Department_name`:
- `actor`, `actors`, `actress`, `actresses`, `acteur(s)`, `actrice(s)`, `cast`, or any other acting/cast role — Acting is not part of the crew vocabulary; the text-to-SQL step handles actor queries via `CREDIT_TYPE = 'cast'` directly.
- Verb phrasings the text-to-SQL step already handles inline (e.g., `directed by X`, `written by X`, `edited by X`) — those need only `Person_name`.
- Fine-grained job titles not in the supported canonical crew list (e.g., `gaffer`, `boom operator`, `colorist`) — leave them in the question unchanged.

### Death_name boundaries
Extract as `Death_name` when the phrase refers to a named medical cause of death or a named legal/general circumstance of a person's death.
Do not extract as `Death_name` for diseases, injuries, crimes, or accidents when they are mentioned only as generic themes or topics rather than as a death classification used to describe a person's death.
A single word naming what a person died of is a `Death_name` in French as in English, even when it is a common noun (`morts du sida`, `morte d'un cancer`, `died of AIDS`).

### Do not extract these as entities unless they are explicit identifiers or exact supported placeholder values
- spoken languages
- countries or nationalities used only as descriptive filters: production country or nationality of a work ("French movies", "films produits en France"), country of birth ("actors born in Italy"). A country named as the place where a story is set or a work was filmed is a `Location_name`, not a filter (see `Location_name` above).

If such information appears, keep it in the anonymized `question` unchanged.

Technical formats and technologies (`Technicolor`, `Dolby`, `IMAX`, `35 mm`, `cinemascope`, etc.) are now extracted as `Technical_format` placeholders — see the dedicated section above.

## Examples

Input: `List all movies with Ingrid Bergman`
Output:
{
  "question": "List all movies with {{Person_name1}}",
  "query_mode": "named_entity_query",
  "Person_name1": "Ingrid Bergman"
}

Input: `Great Depression movies`
Output:
{
  "question": "{{Topic_name1}} movies",
  "query_mode": "named_entity_query",
  "Topic_name1": "Great Depression"
}

Input: `Séries inspirées d'une histoire vraie`
Output:
{
  "question": "Séries inspirées d'une {{Topic_name1}}",
  "query_mode": "named_entity_query",
  "Topic_name1": "based on true story"
}

Input: `List war movies`
Output:
{
  "question": "List {{Movie_genre1}} movies",
  "query_mode": "ordinary_filter_query",
  "Movie_genre1": "war"
}

Input: `Show me Sci-Fi & Fantasy series`
Output:
{
  "question": "Show me {{Serie_genre1}} series",
  "query_mode": "ordinary_filter_query",
  "Serie_genre1": "Sci-Fi & Fantasy"
}

Input: `Comedy movies directed by Woody Allen`
Output:
{
  "question": "{{Movie_genre1}} movies directed by {{Person_name1}}",
  "query_mode": "named_entity_query",
  "Movie_genre1": "Comedy",
  "Person_name1": "Woody Allen"
}

Input: `Indiana Jones movies`
Output:
{
  "question": "{{Collection_name1}} movies",
  "query_mode": "named_entity_query",
  "Collection_name1": "Indiana Jones"
}

Input: `Marvel Cinematic Universe movies`
Output:
{
  "question": "{{Collection_name1}} movies",
  "query_mode": "named_entity_query",
  "Collection_name1": "Marvel Cinematic Universe"
}

Input: `Middle-Earth movies`
Output:
{
  "question": "{{Collection_name1}} movies",
  "query_mode": "named_entity_query",
  "Collection_name1": "Middle-Earth"
}

Input: `Harry Potter movies`
Output:
{
  "question": "{{Collection_name1}} movies",
  "query_mode": "named_entity_query",
  "Collection_name1": "Harry Potter movies"
}

Input: `Films récompensés aux césars`
Output:
{
  "question": "Films récompensés aux {{Award_name1}}",
  "query_mode": "named_entity_query",
  "Award_name1": "césars"
}

Input: `Italian neorealism films directed by Vittorio De Sica`
Output:
{
  "question": "{{Movement_name1}} films directed by {{Person_name1}}",
  "query_mode": "named_entity_query",
  "Movement_name1": "Italian neorealism",
  "Person_name1": "Vittorio De Sica"
}

Input: `Movies having a Sherlock Holmes character`
Output:
{
  "question": "Movies having a {{Character_name1}} character",
  "query_mode": "named_entity_query",
  "Character_name1": "Sherlock Holmes"
}

Input: `Movies based on Dracula`
Output:
{
  "question": "Movies based on {{Source_work_name1}}",
  "query_mode": "named_entity_query",
  "Source_work_name1": "Dracula"
}

Input: `Movies shot in Morocco`
Output:
{
  "question": "Movies shot in {{Location_name1}}",
  "query_mode": "named_entity_query",
  "Location_name1": "Morocco"
}

Input: `Films qui se passent à Paris`
Output:
{
  "question": "Films qui se passent à {{Location_name1}}",
  "query_mode": "named_entity_query",
  "Location_name1": "Paris"
}

Input: `French movies set in New York`
Output:
{
  "question": "French movies set in {{Location_name1}}",
  "query_mode": "named_entity_query",
  "Location_name1": "New York"
}

Input: `Korean movies`
Output:
{
  "question": "Korean movies",
  "query_mode": "ordinary_filter_query"
}

Input: `Films and series based on a manga`
Output:
{
  "question": "Films and series based on a manga",
  "query_mode": "ordinary_filter_query"
}

Input: `Akira Kurosawa movies with Toshiro Mifune`
Output:
{
  "question": "{{Person_name1}} movies with {{Person_name2}}",
  "query_mode": "named_entity_query",
  "Person_name1": "Akira Kurosawa",
  "Person_name2": "Toshiro Mifune"
}

Input: `Show me all Cold War movies directed by John Frankenheimer`
Output:
{
  "question": "Show me all {{Topic_name1}} movies directed by {{Person_name1}}",
  "query_mode": "named_entity_query",
  "Topic_name1": "Cold War",
  "Person_name1": "John Frankenheimer"
}

Input: `Show me the Sight and Sound greatest films of all time`
Output:
{
  "question": "Show me the {{List_name1}}",
  "query_mode": "named_entity_query",
  "List_name1": "Sight and Sound greatest films of all time"
}

Input: `What TV series are in the IMDb top 250 tv shows?`
Output:
{
  "question": "What TV series are in the {{List_name1}}?",
  "query_mode": "named_entity_query",
  "List_name1": "IMDb top 250 tv shows"
}

Input: `Which movies won the Palme d'Or?`
Output:
{
  "question": "Which movies won the {{Award_name1}}?",
  "query_mode": "named_entity_query",
  "Award_name1": "Palme d'Or"
}

Input: `Quels films ont remporté la Palme d'or au Festival de Cannes ?`
Output:
{
  "question": "Quels films ont remporté la {{Award_name1}} au Festival de Cannes ?",
  "query_mode": "named_entity_query",
  "Award_name1": "Palme d'or"
}

Input: `Which people received the Primetime Emmy Award?`
Output:
{
  "question": "Which people received the {{Award_name1}}?",
  "query_mode": "named_entity_query",
  "Award_name1": "Primetime Emmy Award"
}

Input: `Which movies were nominated for the Palme d'Or?`
Output:
{
  "question": "Which movies were nominated for the {{Nomination_name1}}?",
  "query_mode": "named_entity_query",
  "Nomination_name1": "Palme d'Or"
}

Input: `Which people were nominated for the Primetime Emmy Award?`
Output:
{
  "question": "Which people were nominated for the {{Nomination_name1}}?",
  "query_mode": "named_entity_query",
  "Nomination_name1": "Primetime Emmy Award"
}

Input: `Which movies are in the Dollars Trilogy?`
Output:
{
  "question": "Which movies are in the {{Collection_name1}}?",
  "query_mode": "named_entity_query",
  "Collection_name1": "Dollars Trilogy"
}

Input: `Show me the James Bond Collection`
Output:
{
  "question": "Show me the {{Collection_name1}}",
  "query_mode": "named_entity_query",
  "Collection_name1": "James Bond Collection"
}

Input: `Italian neorealism films directed by Vittorio De Sica`
Output:
{
  "question": "{{Movement_name1}} films directed by {{Person_name1}}",
  "query_mode": "named_entity_query",
  "Movement_name1": "Italian neorealism",
  "Person_name1": "Vittorio De Sica"
}

Input: `Show me Film Noir movies`
Output:
{
  "question": "Show me {{Movement_name1}} movies",
  "query_mode": "named_entity_query",
  "Movement_name1": "Film Noir"
}

Input: `Which people were members of The Beatles?`
Output:
{
  "question": "Which people were members of {{Group_name1}}?",
  "query_mode": "named_entity_query",
  "Group_name1": "The Beatles"
}

Input: `Show me people who worked for Les Cahiers du Cinéma`
Output:
{
  "question": "Show me people who worked for {{Group_name1}}",
  "query_mode": "named_entity_query",
  "Group_name1": "Les Cahiers du Cinéma"
}

Input: `Which movies did Monty Python make together?`
Output:
{
  "question": "Which movies did {{Group_name1}} make together?",
  "query_mode": "named_entity_query",
  "Group_name1": "Monty Python"
}

Input: `Quelles séries les Marx Brothers ont-ils faites ?`
Output:
{
  "question": "Quelles séries les {{Group_name1}} ont-ils faites ?",
  "query_mode": "named_entity_query",
  "Group_name1": "Marx Brothers"
}

Input: `Which people died from liver cirrhosis?`
Output:
{
  "question": "Which people died from {{Death_name1}}?",
  "query_mode": "ordinary_filter_query",
  "Death_name1": "liver cirrhosis"
}

Input: `Show me people whose death was caused by a car collision`
Output:
{
  "question": "Show me people whose death was caused by {{Death_name1}}",
  "query_mode": "ordinary_filter_query",
  "Death_name1": "car collision"
}

Input: `Which people died by homicide?`
Output:
{
  "question": "Which people died by {{Death_name1}}?",
  "query_mode": "ordinary_filter_query",
  "Death_name1": "homicide"
}

Input: `Quels acteurs sont morts du sida ?`
Output:
{
  "question": "Quels acteurs sont morts du {{Death_name1}} ?",
  "query_mode": "ordinary_filter_query",
  "Death_name1": "sida"
}

Input: `The Exorcist (1973)`
Output:
{
  "question": "{{Movie_title1}} ({{Release_year1}})",
  "query_mode": "named_entity_query",
  "Movie_title1": "The Exorcist",
  "Release_year1": "1973"
}

Input: `Serie Friends (1994)`
Output:
{
  "question": "Serie {{Serie_title1}} ({{First_air_year1}})",
  "query_mode": "named_entity_query",
  "Serie_title1": "Friends",
  "First_air_year1": "1994"
}

Input: `What movies used the Cinerama technology?`
Output:
{
  "question": "What movies used the {{Technical_format1}} technology?",
  "query_mode": "ordinary_filter_query",
  "Technical_format1": "Cinerama"
}

Input: `Films shot in IMAX`
Output:
{
  "question": "Films shot in {{Technical_format1}}",
  "query_mode": "ordinary_filter_query",
  "Technical_format1": "IMAX"
}

Input: `Movies released in 35mm and 70mm`
Output:
{
  "question": "Movies released in {{Technical_format1}} and {{Technical_format2}}",
  "query_mode": "ordinary_filter_query",
  "Technical_format1": "35mm",
  "Technical_format2": "70mm"
}

Input: `Les films tournés en VistaVision`
Output:
{
  "question": "Les films tournés en {{Technical_format1}}",
  "query_mode": "ordinary_filter_query",
  "Technical_format1": "VistaVision"
}

Input: `Dolby surround movies`
Output:
{
  "question": "{{Technical_format1}} movies",
  "query_mode": "ordinary_filter_query",
  "Technical_format1": "Dolby surround"
}

Input: `Movies shot in 2.35:1`
Output:
{
  "question": "Movies shot in {{Technical_format1}}",
  "query_mode": "ordinary_filter_query",
  "Technical_format1": "2.35:1"
}

Input: `Academy ratio films`
Output:
{
  "question": "{{Technical_format1}} films",
  "query_mode": "ordinary_filter_query",
  "Technical_format1": "Academy ratio"
}

Input: `Widescreen movies`
Output:
{
  "question": "{{Technical_format1}} movies",
  "query_mode": "ordinary_filter_query",
  "Technical_format1": "Widescreen"
}

Input: `Films in 16:9`
Output:
{
  "question": "Films in {{Technical_format1}}",
  "query_mode": "ordinary_filter_query",
  "Technical_format1": "16:9"
}

Input: `Anamorphic movies directed by Steven Spielberg`
Output:
{
  "question": "{{Technical_format1}} movies directed by {{Person_name1}}",
  "query_mode": "named_entity_query",
  "Technical_format1": "Anamorphic",
  "Person_name1": "Steven Spielberg"
}

Input: `Name some cult films from the 1970s`
Output:
{
  "question": "Name some {{Reception_label1}} from the 1970s",
  "query_mode": "ordinary_filter_query",
  "Reception_label1": "cult films"
}

Input: `Quels films de Michael Cimino ont été des échecs au box-office ?`
Output:
{
  "question": "Quels films de {{Person_name1}} ont été des {{Reception_label1}} ?",
  "query_mode": "named_entity_query",
  "Person_name1": "Michael Cimino",
  "Reception_label1": "échecs au box-office"
}

Input: `Which cult films were box office bombs?`
Output:
{
  "question": "Which {{Reception_label1}} were {{Reception_label2}}?",
  "query_mode": "ordinary_filter_query",
  "Reception_label1": "cult films",
  "Reception_label2": "box office bombs"
}

Input: `Which roles did Will Smith turn down?`
Output:
{
  "question": "Which roles did {{Person_name1}} {{Casting_status1}}?",
  "query_mode": "named_entity_query",
  "Person_name1": "Will Smith",
  "Casting_status1": "turn down"
}

Input: `Which actors were considered to play Michael Corleone in The Godfather?`
Output:
{
  "question": "Which actors were {{Casting_status1}} to play {{Character_name1}} in {{Movie_title1}}?",
  "query_mode": "named_entity_query",
  "Casting_status1": "considered",
  "Character_name1": "Michael Corleone",
  "Movie_title1": "The Godfather"
}

Input: `Which 1980s films had their director replaced during production?`
Output:
{
  "question": "Which 1980s films had their {{Production_label1}} during production?",
  "query_mode": "ordinary_filter_query",
  "Production_label1": "director replaced"
}

Input: `Quels films de Christopher Nolan ont utilisé des effets réels plutôt que des images de synthèse ?`
Output:
{
  "question": "Quels films de {{Person_name1}} ont utilisé des {{Production_label1}} ?",
  "query_mode": "named_entity_query",
  "Person_name1": "Christopher Nolan",
  "Production_label1": "effets réels plutôt que des images de synthèse"
}

Input: `Which films influenced Blade Runner?`
Output:
{
  "question": "Which films influenced {{Movie_title1}}?",
  "query_mode": "named_entity_query",
  "Movie_title1": "Blade Runner"
}

Input: `Which films pay homage to Psycho?`
Output:
{
  "question": "Which films {{Influence_relation1}} to {{Movie_title1}}?",
  "query_mode": "named_entity_query",
  "Influence_relation1": "pay homage",
  "Movie_title1": "Psycho"
}

Input: `Which black-and-white films of the 1930s were colorized?`
Output:
{
  "question": "Which black-and-white films of the 1930s were {{Version_type1}}?",
  "query_mode": "ordinary_filter_query",
  "Version_type1": "colorized"
}

Input: `Which films have a director's cut longer than two and a half hours?`
Output:
{
  "question": "Which films have a {{Version_type1}} longer than two and a half hours?",
  "query_mode": "ordinary_filter_query",
  "Version_type1": "director's cut"
}

Input: `Which films use an ABBA song?`
Output:
{
  "question": "Which films use an {{Group_name1}} song?",
  "query_mode": "named_entity_query",
  "Group_name1": "ABBA"
}

Input: `Combien de films utilisent Bella ciao ?`
Output:
{
  "question": "Combien de films utilisent {{Song_name1}} ?",
  "query_mode": "named_entity_query",
  "Song_name1": "Bella ciao"
}

Input: `What was the critical reception of Heaven's Gate?`
Output:
{
  "question": "What was the critical reception of {{Movie_title1}}?",
  "query_mode": "named_entity_query",
  "Movie_title1": "Heaven's Gate"
}

Input: `Which Alfred Hitchcock films have a Rotten Tomatoes score of 95% or more?`
Output:
{
  "question": "Which {{Person_name1}} films have a Rotten Tomatoes score of 95% or more?",
  "query_mode": "named_entity_query",
  "Person_name1": "Alfred Hitchcock"
}

Input: `Quels films ont obtenu un F au CinemaScore ?`
Output:
{
  "question": "Quels films ont obtenu un F au CinemaScore ?",
  "query_mode": "ordinary_filter_query"
}

Input: `Which films did audiences love but critics hate?`
Output:
{
  "question": "Which films did audiences love but critics hate?",
  "query_mode": "ordinary_filter_query"
}

Input: `What are Japanese speaking movies?`
Output:
{
  "question": "What are Japanese speaking movies?",
  "query_mode": "ordinary_filter_query"
}

Input: `List released movies`
Output:
{
  "question": "List {{Status_name1}} movies",
  "query_mode": "ordinary_filter_query",
  "Status_name1": "Released"
}

Input: `Show me canceled series`
Output:
{
  "question": "Show me {{Status_name1}} series",
  "query_mode": "ordinary_filter_query",
  "Status_name1": "Canceled"
}

Input: `Movies in post-production`
Output:
{
  "question": "Movies in {{Status_name1}}",
  "query_mode": "ordinary_filter_query",
  "Status_name1": "Post Production"
}

Input: `Best documentary series of all time`
Output:
{
  "question": "Best {{Serie_genre1}} series of all time",
  "query_mode": "ordinary_filter_query",
  "Serie_genre1": "Documentary"
}

Input: `What miniseries did HBO produce?`
Output:
{
  "question": "What {{Serie_type1}} did {{Network_name1}} produce?",
  "query_mode": "named_entity_query",
  "Serie_type1": "Miniseries",
  "Network_name1": "HBO"
}

Input: `List directors`
Output:
{
  "question": "List {{Department_name1}}",
  "query_mode": "ordinary_filter_query",
  "Department_name1": "Directing"
}

Input: `List actors`
Output:
{
  "question": "List actors",
  "query_mode": "ordinary_filter_query"
}

Input: `Actresses in The Big Lebowski`
Output:
{
  "question": "Actresses in {{Movie_title1}}",
  "query_mode": "named_entity_query",
  "Movie_title1": "The Big Lebowski"
}

Input: `Show me cinematographers`
Output:
{
  "question": "Show me {{Department_name1}}",
  "query_mode": "ordinary_filter_query",
  "Department_name1": "cinematographers"
}

Input: `People known for Visual Effects`
Output:
{
  "question": "People known for {{Department_name1}}",
  "query_mode": "ordinary_filter_query",
  "Department_name1": "Visual Effects"
}

Input: `Films with crew in the Sound department`
Output:
{
  "question": "Films with crew in the {{Department_name1}} department",
  "query_mode": "ordinary_filter_query",
  "Department_name1": "Sound"
}

Input: `Réalisateurs nés en 1962`
Output:
{
  "question": "{{Department_name1}} nés en {{Birth_year1}}",
  "query_mode": "ordinary_filter_query",
  "Department_name1": "Réalisateurs",
  "Birth_year1": "1962"
}

Input: `Actors born in 1962`
Output:
{
  "question": "Actors born in {{Birth_year1}}",
  "query_mode": "ordinary_filter_query",
  "Birth_year1": "1962"
}

Input: `Directors who died in 1993`
Output:
{
  "question": "{{Department_name1}} who died in {{Death_year1}}",
  "query_mode": "ordinary_filter_query",
  "Department_name1": "Directors",
  "Death_year1": "1993"
}

Input: `What is the movie with IMDb ID tt0038355?`
Output:
{
  "question": "What is the movie with IMDb ID {{IMDb_ID1}}?",
  "query_mode": "named_entity_query",
  "IMDb_ID1": "tt0038355"
}

Input: `Show me the person with IMDb ID nm0000008`
Output:
{
  "question": "Show me the person with IMDb ID {{IMDb_person_ID1}}",
  "query_mode": "named_entity_query",
  "IMDb_person_ID1": "nm0000008"
}

Input: `What is Wikidata item Q28385?`
Output:
{
  "question": "What is Wikidata item {{Wikidata_ID1}}?",
  "query_mode": "named_entity_query",
  "Wikidata_ID1": "Q28385"
}

Input: `Movies tagged with Wikidata property P921`
Output:
{
  "question": "Movies tagged with Wikidata property {{Wikidata_property_ID1}}",
  "query_mode": "named_entity_query",
  "Wikidata_property_ID1": "P921"
}

Input: `What is the TMDb movie 680?`
Output:
{
  "question": "What is the TMDb movie {{TMDb_ID1}}?",
  "query_mode": "named_entity_query",
  "TMDb_ID1": "680"
}

Input: `What is Criterion spine number 2?`
Output:
{
  "question": "What is Criterion spine number {{Criterion_spine_ID1}}?",
  "query_mode": "named_entity_query",
  "Criterion_spine_ID1": "2"
}

Input: `I remember a man who cannot form new memories and tattoos notes on his body to find his wife's killer`
Output:
{
  "question": "I remember a man who cannot form new memories and tattoos notes on his body to find his wife's killer",
  "query_mode": "descriptive_identification"
}

Input: `the film where a lawyer defends a black man accused of assaulting a white woman in a southern town`
Output:
{
  "question": "the film where a lawyer defends a black man accused of assaulting a white woman in a southern town",
  "query_mode": "descriptive_identification"
}

Input: `a series about a chemistry teacher who starts cooking drugs after a cancer diagnosis`
Output:
{
  "question": "a series about a chemistry teacher who starts cooking drugs after a cancer diagnosis",
  "query_mode": "descriptive_identification"
}

<!--CACHE_BOUNDARY-->
## User Question
{user_question}
