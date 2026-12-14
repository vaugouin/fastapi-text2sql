-- FASTAPI-TEXT2SQL-397, -448, -449: retire the 1.1.21 cache rows written by the old prompt, and
-- delete every cache row of the versions before 1.1.21.
--
-- Why. The three fixes of 2026-12-14 ship without a version bump (Philippe: "Stay on version
-- 1.1.21") and startup cleanup is off (`intcleanupenabled = False`), so the rows the old prompt
-- wrote keep serving the old answers, an anonymized template for every question of the same
-- wording ("{{Person_name1}} movies from the 90s"). Census: cache-census-397-448-449-20261214.txt.
--
-- When. After the clients were switched to brown, which runs the new code (2026-12-14); before
-- the switch, violet would have written the same rows again. Safe to run twice.
--
-- What is retired, on API_VERSION 001.001.021 only, soft delete (DELETED = 1):
--   -397  an award filter without the categories (AWARD_NAME = and no ID_AWARD_PARENT);
--   -448  crew credits with no job named (CREDIT_TYPE = 'crew', no CREW_JOB =, no CREW_DEPARTMENT =,
--         no KNOWN_FOR_DEPARTMENT);
--   -449  a production country alone (no ORIGINAL_LANGUAGE), EXCEPT the questions that ask for
--         the production country itself ("produced in", "co-produced", "produits en", "coproduit"),
--         which the new prompt answers the same way;
--   and every live 1.1.21 row sharing the QUESTION_HASHED of one of them (raw and anonymized twins).
-- Undo: UPDATE T_WC_T2S_CACHE SET DELETED = 0 WHERE ID_USER_UPDATED = 1 AND TIM_UPDATED = <the run's time>.
--
-- What is deleted (Philippe, 2026-12-14: "delete all cache rows with version < 1.1.21"): every row,
-- live or retired, of API_VERSION below 001.001.021 (the zero-padded form sorts as text). No
-- instance reads them: a lookup filters on its own version.
--
-- ROUTING: UPDATE and DELETE on T_WC_T2S_CACHE only, temporary tables, no DDL: voie 1.
--   ssh vps-agent pull fastapi-text2sql-brown
--   ssh vps-agent run fastapi-text2sql-brown/maintenance/cache-retire-397-448-449.sql

SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

-- Part 1. The rows of the old prompt.
CREATE TEMPORARY TABLE TMP_RET_OLD AS
SELECT ID_ROW, QUESTION_HASHED,
       CASE
         WHEN SQL_QUERY LIKE '%AWARD_NAME =%' AND SQL_QUERY NOT LIKE '%ID_AWARD_PARENT%' THEN '397'
         WHEN SQL_QUERY LIKE '%CREDIT_TYPE = ''crew''%' AND SQL_QUERY NOT LIKE '%CREW_JOB =%'
              AND SQL_QUERY NOT LIKE '%CREW_DEPARTMENT =%' AND SQL_QUERY NOT LIKE '%KNOWN_FOR_DEPARTMENT%' THEN '448'
         ELSE '449'
       END AS FAMILY
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021'
  AND (DELETED IS NULL OR DELETED = 0)
  AND (
        (SQL_QUERY LIKE '%AWARD_NAME =%' AND SQL_QUERY NOT LIKE '%ID_AWARD_PARENT%')
     OR (SQL_QUERY LIKE '%CREDIT_TYPE = ''crew''%' AND SQL_QUERY NOT LIKE '%CREW_JOB =%'
         AND SQL_QUERY NOT LIKE '%CREW_DEPARTMENT =%' AND SQL_QUERY NOT LIKE '%KNOWN_FOR_DEPARTMENT%')
     OR (SQL_QUERY LIKE '%PRODUCTION_COUNTRY%COUNTRY_CODE =%' AND SQL_QUERY NOT LIKE '%ORIGINAL_LANGUAGE%'
         AND QUESTION NOT LIKE '%produced%' AND QUESTION NOT LIKE '%produit%'
         AND QUESTION NOT LIKE '%coprodu%' AND QUESTION NOT LIKE '%co-produc%' AND QUESTION NOT LIKE '%production%')
  );

CREATE TEMPORARY TABLE TMP_RET_HASHES AS
SELECT DISTINCT QUESTION_HASHED AS H FROM TMP_RET_OLD WHERE QUESTION_HASHED IS NOT NULL AND QUESTION_HASHED <> '';

CREATE TEMPORARY TABLE TMP_RET_ROWS AS
SELECT ID_ROW FROM TMP_RET_OLD
UNION
SELECT c.ID_ROW
FROM T_WC_T2S_CACHE c JOIN TMP_RET_HASHES h ON h.H = c.QUESTION_HASHED
WHERE c.API_VERSION = '001.001.021'
  AND (c.DELETED IS NULL OR c.DELETED = 0);

-- Part 2. Before.
SELECT FAMILY, COUNT(*) AS OLD_PROMPT_ROWS FROM TMP_RET_OLD GROUP BY FAMILY ORDER BY FAMILY;
SELECT (SELECT COUNT(*) FROM TMP_RET_ROWS) AS ROWS_TO_RETIRE_WITH_TWINS;
SELECT API_VERSION, COUNT(*) AS ROWS_BEFORE FROM T_WC_T2S_CACHE GROUP BY API_VERSION ORDER BY API_VERSION;

-- Part 3. Retire the 1.1.21 rows (soft delete, one timestamp for the undo).
SET @run := NOW();
UPDATE T_WC_T2S_CACHE c JOIN TMP_RET_ROWS r ON r.ID_ROW = c.ID_ROW
SET c.DELETED = 1, c.TIM_UPDATED = @run, c.ID_USER_UPDATED = 1;
SELECT ROW_COUNT() AS ROWS_RETIRED, @run AS RUN_TIME;

-- Part 4. Delete the versions before 1.1.21.
DELETE FROM T_WC_T2S_CACHE WHERE API_VERSION < '001.001.021';
SELECT ROW_COUNT() AS ROWS_DELETED_BELOW_1_1_21;

-- Part 5. After.
SELECT API_VERSION,
       SUM(CASE WHEN DELETED IS NULL OR DELETED = 0 THEN 1 ELSE 0 END) AS LIVE_ROWS,
       SUM(CASE WHEN DELETED = 1 THEN 1 ELSE 0 END) AS RETIRED_ROWS
FROM T_WC_T2S_CACHE GROUP BY API_VERSION ORDER BY API_VERSION;
