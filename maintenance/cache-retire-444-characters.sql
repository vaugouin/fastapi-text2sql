-- FASTAPI-TEXT2SQL-444: retire the 1.1.21 cache rows written for a named character before the
-- character entity.
--
-- Why. Until this change a character named in a question was compared to the text of the cast
-- credits: the cached SQL reads `CAST_CHARACTER = '{{Character_name1}}'` and nothing else. The
-- change ships without a version bump, so the cache would keep serving that SQL, and it would
-- now serve it WORSE than before: the resolver substitutes the English name of the character
-- ("Joker" becomes 'The Joker'), which the old SQL compares to the credits alone, losing every
-- film that credits "Joker". The new SQL reads the links of the entity united with the credits.
-- The evaluator is not concerned (retrieve_from_cache false); the fronts and the voice agent are.
--
-- When. Right after the clients are switched to an instance that runs the new code. Before the
-- switch, the old code would write the same rows again; it is safe to run twice.
--
-- What is retired, on API_VERSION 001.001.021 only:
--   (a) every live row, anonymized or raw, whose SQL_QUERY carries a `{{Character_name`
--       placeholder and does not read a character link table (`..._CHARACTER WHERE
--       CHARACTER_NAME`): a template written by the old prompt. A row written by the new
--       prompt reads the link tables and stays.
--   (b) every live row sharing the QUESTION_HASHED of an (a) row: the raw question and its
--       anonymized twin carry the same hash (maintenance/AGENTS.md, "Key facts about the cache").
-- Soft delete only (DELETED = 1), the convention of this folder; one UPDATE undoes it
-- (`SET DELETED = 0 WHERE TIM_UPDATED = <the run's timestamp> AND ID_USER_UPDATED = 1`).
--
-- ROUTING: UPDATE on T_WC_T2S_CACHE only, temporary tables, no DDL: voie 1.
--   ssh vps-agent pull fastapi-text2sql-<colour in service>
--   ssh vps-agent run fastapi-text2sql-<colour in service>/maintenance/cache-retire-444-characters.sql

SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

-- Part 1. The rows written by the old prompt, and the hashes of their questions.
CREATE TEMPORARY TABLE TMP_444_OLD AS
SELECT ID_ROW, QUESTION_HASHED
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021'
  AND (DELETED IS NULL OR DELETED = 0)
  AND SQL_QUERY LIKE '%{{Character_name%'
  AND SQL_QUERY NOT LIKE '%_CHARACTER WHERE CHARACTER_NAME%';

CREATE TEMPORARY TABLE TMP_444_HASHES AS
SELECT DISTINCT QUESTION_HASHED AS H FROM TMP_444_OLD WHERE QUESTION_HASHED IS NOT NULL AND QUESTION_HASHED <> '';

CREATE TEMPORARY TABLE TMP_444_ROWS AS
SELECT ID_ROW FROM TMP_444_OLD
UNION
SELECT c.ID_ROW
FROM T_WC_T2S_CACHE c JOIN TMP_444_HASHES h ON h.H = c.QUESTION_HASHED
WHERE c.API_VERSION = '001.001.021'
  AND (c.DELETED IS NULL OR c.DELETED = 0);

-- Part 2. Before: what part 3 retires, by kind, then one line each (the first 60).
SELECT (SELECT COUNT(*) FROM TMP_444_OLD) AS OLD_TEMPLATE_ROWS,
       (SELECT COUNT(*) FROM TMP_444_HASHES) AS QUESTION_HASHES,
       (SELECT COUNT(*) FROM TMP_444_ROWS) AS ROWS_TO_RETIRE;

SELECT COALESCE(c.IS_ANONYMIZED, 0) AS IS_ANONYMIZED, c.UI_LANGUAGE, COUNT(*) AS ROWS_TO_RETIRE
FROM T_WC_T2S_CACHE c JOIN TMP_444_ROWS r ON r.ID_ROW = c.ID_ROW
GROUP BY COALESCE(c.IS_ANONYMIZED, 0), c.UI_LANGUAGE
ORDER BY IS_ANONYMIZED, c.UI_LANGUAGE;

SELECT c.ID_ROW, c.UI_LANGUAGE, c.IS_ANONYMIZED, c.DAT_CREAT, LEFT(c.QUESTION, 100) AS QUESTION
FROM T_WC_T2S_CACHE c JOIN TMP_444_ROWS r ON r.ID_ROW = c.ID_ROW
ORDER BY c.QUESTION_HASHED, c.IS_ANONYMIZED, c.ID_ROW
LIMIT 60;

-- Part 3. The write.
UPDATE T_WC_T2S_CACHE
SET DELETED = 1, TIM_UPDATED = NOW(), ID_USER_UPDATED = 1
WHERE ID_ROW IN (SELECT ID_ROW FROM TMP_444_ROWS)
  AND (DELETED IS NULL OR DELETED = 0);

SELECT ROW_COUNT() AS ROWS_RETIRED;

-- Part 4. After: no live row written by the old prompt is left (expected 0).
SELECT COUNT(*) AS OLD_TEMPLATES_STILL_LIVE
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021'
  AND (DELETED IS NULL OR DELETED = 0)
  AND SQL_QUERY LIKE '%{{Character_name%'
  AND SQL_QUERY NOT LIKE '%_CHARACTER WHERE CHARACTER_NAME%';
