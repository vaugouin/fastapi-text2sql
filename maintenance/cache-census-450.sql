-- FASTAPI-TEXT2SQL-450: census of the live 1.1.21 cache rows that the -450 changes no longer write,
-- before retiring them (cache-retire-450.sql). Read-only.
--
-- What changed on 2026-12-15, without a version bump: the SQL model now sees the value of each
-- closed-vocabulary placeholder (black and white, directors, Camera...) with SQL hints, a question
-- that is only a role and a name asks for the person, and the cast of a documentary named by its
-- title keeps the self-appearances. Rows written before carry the old SQL.
-- The cache stores the version zero-padded ('001.001.021'), like the execution table.
--
-- ROUTING: SELECT only: voie 1.
--   ssh vps-agent run fastapi-text2sql-violet/maintenance/cache-census-450.sql

SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

SELECT IS_ANONYMIZED,
       SUM(QUESTION REGEXP '\\{\\{(Technical_format|Department_name|Production_label|Reception_label|Movie_genre|Serie_genre|Serie_type|Status_name|Casting_status|Version_type|Influence_relation)[0-9]+\\}\\}') AS Q_PLACEHOLDER,
       SUM(SQL_QUERY REGEXP '\\{\\{(Technical_format|Department_name|Production_label|Reception_label|Movie_genre|Serie_genre|Serie_type|Status_name|Casting_status|Version_type|Influence_relation)[0-9]+\\}\\}') AS SQL_PLACEHOLDER,
       SUM(SQL_QUERY LIKE '%IS_BLACK_AND_WHITE%' OR SQL_QUERY LIKE '%IS_COLOR%') AS SQL_COLOUR_FLAGS,
       SUM(SQL_QUERY LIKE '%MOVIE_TITLE =%' AND SQL_QUERY LIKE '%CAST_CHARACTER NOT IN%') AS NAMED_TITLE_CAST_EXCLUSION,
       COUNT(*) AS LIVE_ROWS
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
GROUP BY IS_ANONYMIZED;

SELECT ID_ROW, IS_ANONYMIZED, LEFT(QUESTION, 90) AS QUESTION, LEFT(SQL_QUERY, 60) AS SQL_START
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
  AND SQL_QUERY REGEXP '\\{\\{(Technical_format|Department_name|Production_label|Reception_label|Movie_genre|Serie_genre|Serie_type|Status_name|Casting_status|Version_type|Influence_relation)[0-9]+\\}\\}'
ORDER BY ID_ROW DESC LIMIT 15;
