-- FASTAPI-TEXT2SQL-450: retire the live 1.1.21 cache rows written before the -450 changes.
--
-- Why. The changes of 2026-12-15 ship without a version bump (API stays 1.1.21) and startup
-- cleanup is off, so rows written before keep serving the old SQL: the SQL model now sees the
-- value of each closed-vocabulary placeholder (black and white -> both flags, "directors" ->
-- CREW_JOB = 'Director', the death-on-set date rule...), a question that is only a role and a name
-- asks for the person, and the cast of a documentary named by its title keeps the self-appearances.
-- Census: cache-census-450-20261215.txt (447 rows with a closed-vocabulary placeholder in the SQL,
-- 125 with the cast exclusion on a named title).
--
-- When. After the clients were switched to violet, which runs the new code (2026-12-15 14:55 CET).
-- Only rows written before that time are retired, so violet's own new rows stay. Safe to run twice.
--
-- What is retired, API_VERSION 001.001.021, soft delete (DELETED = 1):
--   - a SQL that carries a closed-vocabulary placeholder;
--   - a SQL that filters a named title and excludes self-appearances without the documentary
--     condition (no 'IS_DOCUMENTARY = 1 OR');
--   - every live 1.1.21 row sharing the QUESTION_HASHED of one of them.
-- Old anonymized rows are no longer read anyway (the lookup key now carries the values); they go too.
-- Undo: UPDATE T_WC_T2S_CACHE SET DELETED = 0 WHERE ID_USER_UPDATED = 1 AND TIM_UPDATED = <the run's time>.
--
-- ROUTING: UPDATE on T_WC_T2S_CACHE only, temporary tables, no DDL: voie 1.
--   ssh vps-agent run fastapi-text2sql-violet/maintenance/cache-retire-450.sql

SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SET @switch := '2026-12-15 14:55:00';

CREATE TEMPORARY TABLE TMP_RET_OLD AS
SELECT ID_ROW, QUESTION_HASHED,
       CASE WHEN SQL_QUERY REGEXP '\\{\\{(Technical_format|Department_name|Production_label|Reception_label|Movie_genre|Serie_genre|Serie_type|Status_name|Casting_status|Version_type|Influence_relation)[0-9]+\\}\\}'
            THEN 'closed_vocab' ELSE 'named_title_cast' END AS FAMILY
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
  AND COALESCE(TIM_UPDATED, DAT_CREAT) < @switch
  AND (SQL_QUERY REGEXP '\\{\\{(Technical_format|Department_name|Production_label|Reception_label|Movie_genre|Serie_genre|Serie_type|Status_name|Casting_status|Version_type|Influence_relation)[0-9]+\\}\\}'
       OR (SQL_QUERY LIKE '%MOVIE_TITLE =%' AND SQL_QUERY LIKE '%CAST_CHARACTER NOT IN%'
           AND SQL_QUERY NOT LIKE '%IS_DOCUMENTARY = 1 OR%'));

CREATE TEMPORARY TABLE TMP_RET_HASHES AS
SELECT DISTINCT QUESTION_HASHED AS H FROM TMP_RET_OLD WHERE QUESTION_HASHED IS NOT NULL AND QUESTION_HASHED <> '';

CREATE TEMPORARY TABLE TMP_RET_ROWS AS
SELECT ID_ROW FROM TMP_RET_OLD
UNION
SELECT c.ID_ROW FROM T_WC_T2S_CACHE c JOIN TMP_RET_HASHES h ON h.H = c.QUESTION_HASHED
WHERE c.API_VERSION = '001.001.021' AND COALESCE(c.DELETED, 0) = 0 AND COALESCE(c.TIM_UPDATED, c.DAT_CREAT) < @switch;

SELECT FAMILY, COUNT(*) AS OLD_ROWS FROM TMP_RET_OLD GROUP BY FAMILY ORDER BY FAMILY;
SELECT (SELECT COUNT(*) FROM TMP_RET_ROWS) AS ROWS_TO_RETIRE_WITH_TWINS;

SET @run := NOW();
UPDATE T_WC_T2S_CACHE c JOIN TMP_RET_ROWS r ON r.ID_ROW = c.ID_ROW
SET c.DELETED = 1, c.TIM_UPDATED = @run, c.ID_USER_UPDATED = 1;
SELECT ROW_COUNT() AS ROWS_RETIRED, @run AS RUN_TIME;

SELECT SUM(COALESCE(DELETED, 0) = 0) AS LIVE_ROWS, SUM(DELETED = 1) AS RETIRED_ROWS
FROM T_WC_T2S_CACHE WHERE API_VERSION = '001.001.021';
