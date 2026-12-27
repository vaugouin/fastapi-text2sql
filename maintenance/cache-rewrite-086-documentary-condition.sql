-- TMDB-MOVIE-PREPROCESS-086: the cached film lists of a person lose the documentary half of
-- (IS_DOCUMENTARY = 1 OR IS_SELF_CREDIT = 0), which let in every documentary where the person
-- appears as themselves ("Movies with Bacall and Bogart": 25 films, 5 real ones).
-- WRITES T_WC_T2S_CACHE only: 184 rows, 93 with a real name and 91 anonymized. Nothing is written
-- if the count differs. Rows that name a title keep the condition: the cast of a documentary is
-- credited as "Self" and would come back empty without it.
-- TIM_UPDATED is left as it is: the API serves the newest row of a question, and an old row made
-- newer would hide a better one. Undo: cache-backup-086-documentary-condition.sql.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE TEMPORARY TABLE TMP_DOC AS
SELECT ID_ROW, SQL_QUERY AS OQ, TIM_UPDATED AS OT,
       REGEXP_REPLACE(SQL_QUERY, '([A-Za-z0-9_]+[.])?IS_DOCUMENTARY = 1 OR (?=[(]*([A-Za-z0-9_]+[.])?IS_SELF_CREDIT)', '') AS NQ,
       REGEXP_REPLACE(SQL_PROCESSED, '([A-Za-z0-9_]+[.])?IS_DOCUMENTARY = 1 OR (?=[(]*([A-Za-z0-9_]+[.])?IS_SELF_CREDIT)', '') AS NP
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
  AND ID_ROW <= 40913
  AND SQL_QUERY REGEXP 'IS_DOCUMENTARY = 1 OR [(]*([A-Za-z0-9_]+[.])?IS_SELF_CREDIT'
  AND QUESTION NOT REGEXP '(?i)documenta'
  AND SQL_QUERY NOT REGEXP 'MOVIE_TITLE[A-Z_]* (=|LIKE|IN) '
  AND COALESCE(NULLIF(SQL_PROCESSED, ''), SQL_QUERY) REGEXP '^SELECT (DISTINCT )?([A-Za-z0-9_]+[.])?ID_MOVIE';
ALTER TABLE TMP_DOC ADD PRIMARY KEY (ID_ROW);
SET @n = (SELECT COUNT(*) FROM TMP_DOC);
UPDATE T_WC_T2S_CACHE c JOIN TMP_DOC t ON t.ID_ROW = c.ID_ROW
SET c.SQL_QUERY = t.NQ, c.SQL_PROCESSED = t.NP, c.TIM_UPDATED = t.OT
WHERE @n = 184 AND BINARY c.SQL_QUERY <=> BINARY t.OQ;
SELECT @n AS SELECTED, ROW_COUNT() AS REWRITTEN;
SELECT COUNT(*) AS CHECKED, SUM(BINARY c.SQL_QUERY = BINARY t.NQ AND BINARY c.SQL_PROCESSED = BINARY t.NP) AS AS_EXPECTED,
       SUM(NOT (c.TIM_UPDATED <=> t.OT)) AS TIM_UPDATED_CHANGED
FROM TMP_DOC t JOIN T_WC_T2S_CACHE c ON c.ID_ROW = t.ID_ROW;
-- 375 before
SELECT COUNT(*) AS LIVE_ROWS_WITH_CONDITION FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
  AND SQL_QUERY REGEXP 'IS_DOCUMENTARY = 1 OR [(]*([A-Za-z0-9_]+[.])?IS_SELF_CREDIT';
