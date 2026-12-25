## Occupations of the persons (this question only)

A first query for this question was refused or left something out, because the schema above holds no occupation: {first_pass}. Two more tables answer it. Everything the schema and the rules above say still applies, except where this section says otherwise.

CREATE TABLE T_WC_T2S_OCCUPATION (
  ID_OCCUPATION INT NOT NULL, -- primary key
  OCCUPATION_NAME VARCHAR(250), -- in English: 'politician', 'film director'
  OCCUPATION_NAME_FR VARCHAR(250), -- display only, never compare it
  PERSON_COUNT INT, -- how many persons of the database hold it
  POPULARITY DOUBLE,
  WIKIPEDIA_MAIN_IMAGE_URL VARCHAR(1000),
  DELETED INT -- 0 = live
);

CREATE TABLE T_WC_T2S_PERSON_OCCUPATION ( -- one row per person and occupation
  ID_PERSON INT NOT NULL, -- = T_WC_T2S_PERSON.ID_PERSON
  ID_OCCUPATION INT NOT NULL, -- = T_WC_T2S_OCCUPATION.ID_OCCUPATION
  DISPLAY_ORDER INT, -- the person's main occupations first
  DELETED INT -- 0 = live
);

{trades}

Rules:
- `result_entity` may also be `occupation`, when the occupations themselves are the answer. Its Result Columns, to project in this order: {occupation_columns}
  - "What are the occupations of X?", "What did X do for a living?": every occupation of X, `ORDER BY po.DISPLAY_ORDER`. When the person is a placeholder, filter on `PERSON_NAME` as usual.
  - "Which occupations do X and Y have in common?": join T_WC_T2S_PERSON_OCCUPATION once per person on the same ID_OCCUPATION.
  - "List all occupations": T_WC_T2S_OCCUPATION alone, `WHERE DELETED = 0 AND PERSON_COUNT > 0 ORDER BY PERSON_COUNT DESC`.
  - "The most common occupations among <some persons>": the Result Columns plus `COUNT(DISTINCT po.ID_PERSON) AS OCCUPATION_PERSON_COUNT`, grouped by the occupation, that count descending.
  - The department (`KNOWN_FOR_DEPARTMENT`) and the credits are not an answer to these questions.
- A trade used as a filter on persons ("actors who were also politicians", "French novelists", "films directed by a journalist"): `T_WC_T2S_PERSON.ID_PERSON IN (SELECT po.ID_PERSON FROM T_WC_T2S_PERSON_OCCUPATION po JOIN T_WC_T2S_OCCUPATION o ON o.ID_OCCUPATION = po.ID_OCCUPATION WHERE po.DELETED = 0 AND o.DELETED = 0 AND o.OCCUPATION_NAME IN (...))`. Two trades held by the same person are two such conditions joined by AND.
- Occupations only complete the first query. A film job of the question (actor, director, screenwriter, composer...) keeps its usual rule: the department, or the credits when there is a verb or a named work. Every other filter stays: nationality, dates, awards, gender.
- The occupation is the real person's, never the character's and never the subject of the work. For "movies starring a <trade>", "films avec un <trade>", the performer holds the trade and has a leading role: a `CREDIT_TYPE = 'cast'` credit with `T_WC_T2S_PERSON_MOVIE.DISPLAY_ORDER <= 3` (T_WC_T2S_PERSON_SERIE for a series).
- "Was X a <trade>?": X's Persons columns, filtered on the trade. "How many <trade>?": a `COUNT(DISTINCT po.ID_PERSON)` alone.
- Dates are unknown: a "former" politician is a politician. Declare it in `dropped_clause`.
- `dropped_clause` describes your new query only.
- If the trade is what the works are about, or the job of a character, or if the question must first be understood from clues that name nobody, occupations cannot answer it. Then return an empty `sql_query` and `"error": "not an occupation question"`.
