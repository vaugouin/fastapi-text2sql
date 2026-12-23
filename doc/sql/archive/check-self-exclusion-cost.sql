-- Cost and reach of the self-appearance exclusion of data/text_to_sql.md on the movie credits.
-- The prompt excludes an exact list of "Self" spellings; archive footage credits
-- ("Self - Actor in 'Casablanca' (archive footage) (uncredited)") and "Self - <role>" credits
-- escape it. This file measures what NOT LIKE '%archive footage%' and NOT LIKE 'Self - %' cost
-- on a full scan of the cast credits (the worst case: a query that reads every cast row) and on
-- one person's filmography (the usual case, read through the ID_PERSON index), and lists the
-- spellings each pattern removes, to check that no real role is caught.
-- Read-only. Timings: each heavy count runs twice, the second one on a warm buffer pool.

SELECT COUNT(*) AS CAST_ROWS FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast';

-- Full scan, three variants, twice each.
SELECT NOW(6) AS T0;
SELECT COUNT(*) AS LIST_ONLY FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER NOT IN ('Self', 'Himself', 'Herself', '(archive footage)', 'Self (archive footage)', 'Self (archive footage) (uncredited)', 'Self (uncredited)');
SELECT NOW(6) AS T1;
SELECT COUNT(*) AS LIST_ONLY FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER NOT IN ('Self', 'Himself', 'Herself', '(archive footage)', 'Self (archive footage)', 'Self (archive footage) (uncredited)', 'Self (uncredited)');
SELECT NOW(6) AS T2;
SELECT COUNT(*) AS LIST_ARCHIVE FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER NOT IN ('Self', 'Himself', 'Herself', '(archive footage)', 'Self (archive footage)', 'Self (archive footage) (uncredited)', 'Self (uncredited)') AND CAST_CHARACTER NOT LIKE '%archive footage%';
SELECT NOW(6) AS T3;
SELECT COUNT(*) AS LIST_ARCHIVE FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER NOT IN ('Self', 'Himself', 'Herself', '(archive footage)', 'Self (archive footage)', 'Self (archive footage) (uncredited)', 'Self (uncredited)') AND CAST_CHARACTER NOT LIKE '%archive footage%';
SELECT NOW(6) AS T4;
SELECT COUNT(*) AS LIST_ARCHIVE_DASH FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER NOT IN ('Self', 'Himself', 'Herself', '(archive footage)', 'Self (archive footage)', 'Self (archive footage) (uncredited)', 'Self (uncredited)') AND CAST_CHARACTER NOT LIKE '%archive footage%' AND CAST_CHARACTER NOT LIKE 'Self - %';
SELECT NOW(6) AS T5;
SELECT COUNT(*) AS LIST_ARCHIVE_DASH FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER NOT IN ('Self', 'Himself', 'Herself', '(archive footage)', 'Self (archive footage)', 'Self (archive footage) (uncredited)', 'Self (uncredited)') AND CAST_CHARACTER NOT LIKE '%archive footage%' AND CAST_CHARACTER NOT LIKE 'Self - %';
SELECT NOW(6) AS T6;

-- One filmography (Humphrey Bogart, TMDb 4110), the usual shape, with every clause.
EXPLAIN SELECT m.ID_MOVIE, m.MOVIE_TITLE FROM T_WC_T2S_PERSON_MOVIE pm JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = pm.ID_MOVIE WHERE pm.ID_PERSON = 4110 AND pm.CREDIT_TYPE = 'cast' AND pm.CAST_CHARACTER NOT IN ('Self', 'Himself', 'Herself', '(archive footage)', 'Self (archive footage)', 'Self (archive footage) (uncredited)', 'Self (uncredited)') AND pm.CAST_CHARACTER NOT LIKE '%archive footage%' AND pm.CAST_CHARACTER NOT LIKE 'Self - %';
SELECT pm.ID_MOVIE, m.MOVIE_TITLE, m.RELEASE_YEAR, pm.CAST_CHARACTER FROM T_WC_T2S_PERSON_MOVIE pm JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = pm.ID_MOVIE WHERE pm.ID_PERSON = 4110 AND pm.CREDIT_TYPE = 'cast' AND (pm.CAST_CHARACTER LIKE '%archive footage%' OR pm.CAST_CHARACTER LIKE 'Self - %') ORDER BY m.RELEASE_YEAR;

-- What each new pattern removes beyond the list: the most frequent spellings.
SELECT CAST_CHARACTER, COUNT(*) AS N FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER LIKE 'Self - %' GROUP BY CAST_CHARACTER ORDER BY N DESC LIMIT 40;
SELECT CAST_CHARACTER, COUNT(*) AS N FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' AND CAST_CHARACTER LIKE '%archive footage%' AND CAST_CHARACTER NOT IN ('(archive footage)', 'Self (archive footage)', 'Self (archive footage) (uncredited)') GROUP BY CAST_CHARACTER ORDER BY N DESC LIMIT 40;
-- Spellings close to "Self - " that the pattern would NOT catch, to see whether it is wide enough.
SELECT CAST_CHARACTER, COUNT(*) AS N FROM T_WC_T2S_PERSON_MOVIE WHERE CREDIT_TYPE = 'cast' AND (CAST_CHARACTER LIKE 'Self-%' OR CAST_CHARACTER LIKE 'Self – %' OR CAST_CHARACTER LIKE 'Self, %' OR CAST_CHARACTER LIKE 'Himself - %' OR CAST_CHARACTER LIKE 'Herself - %' OR CAST_CHARACTER LIKE 'Self / %') GROUP BY CAST_CHARACTER ORDER BY N DESC LIMIT 40;
