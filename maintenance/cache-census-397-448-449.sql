-- FASTAPI-TEXT2SQL-397, -448, -449: what the 1.1.21 SQL cache holds that the new prompt and
-- resolver would no longer write. Read-only census, before deciding what to retire.
--
-- Why. The three fixes of 2026-12-14 ship without a version bump, and startup cleanup is off
-- (`intcleanupenabled = False` in main.py), so every cache row written by the old prompt keeps
-- being served, exactly or by its anonymized template, by any instance on 1.1.21:
--   -397  an award filter without the categories (`AWARD_NAME = X` and no ID_AWARD_PARENT),
--         or a literal 'Osgar' / 'Ophir' written by the old resolution;
--   -448  a person's films read from crew credits with no job named (`CREDIT_TYPE = 'crew'`
--         and neither CREW_JOB = nor CREW_DEPARTMENT =);
--   -449  a nationality read from the production countries alone (COUNTRY_CODE on
--         ..._PRODUCTION_COUNTRY and no ORIGINAL_LANGUAGE).
-- The patterns are wide on purpose: the sample lines say which rows really are old answers.
--
-- ROUTING: SELECT and temporary tables only: voie 1.
--   ssh vps-agent run fastapi-text2sql-brown/maintenance/cache-census-397-448-449.sql

SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

-- 1. The whole cache, by version.
SELECT API_VERSION,
       SUM(CASE WHEN DELETED IS NULL OR DELETED = 0 THEN 1 ELSE 0 END) AS LIVE_ROWS,
       SUM(CASE WHEN DELETED = 1 THEN 1 ELSE 0 END) AS RETIRED_ROWS,
       MIN(DAT_CREAT) AS FIRST_DAY, MAX(TIM_UPDATED) AS LAST_WRITE
FROM T_WC_T2S_CACHE
GROUP BY API_VERSION
ORDER BY API_VERSION;

-- 2. The live 1.1.21 rows, by family.
CREATE TEMPORARY TABLE TMP_CENSUS AS
SELECT ID_ROW, QUESTION, IS_ANONYMIZED, UI_LANGUAGE, DAT_CREAT,
       CASE
         WHEN SQL_QUERY LIKE '%AWARD_NAME =%' AND SQL_QUERY NOT LIKE '%ID_AWARD_PARENT%' THEN '397 award without categories'
         WHEN SQL_QUERY LIKE '%CREDIT_TYPE = ''crew''%' AND SQL_QUERY NOT LIKE '%CREW_JOB =%'
              AND SQL_QUERY NOT LIKE '%CREW_DEPARTMENT =%' AND SQL_QUERY NOT LIKE '%KNOWN_FOR_DEPARTMENT%' THEN '448 crew, no job'
         WHEN SQL_QUERY LIKE '%PRODUCTION_COUNTRY%COUNTRY_CODE =%' AND SQL_QUERY NOT LIKE '%ORIGINAL_LANGUAGE%' THEN '449 production country alone'
         ELSE NULL
       END AS FAMILY
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021'
  AND (DELETED IS NULL OR DELETED = 0);

SELECT COALESCE(FAMILY, '(untouched)') AS FAMILY, COUNT(*) AS LIVE_ROWS,
       SUM(COALESCE(IS_ANONYMIZED, 0)) AS ANONYMIZED_TEMPLATES
FROM TMP_CENSUS
GROUP BY FAMILY
ORDER BY FAMILY;

-- 3. The questions behind each family (40 per family, newest first).
SELECT FAMILY, ID_ROW, COALESCE(IS_ANONYMIZED, 0) AS ANON, UI_LANGUAGE, DAT_CREAT, LEFT(QUESTION, 140) AS QUESTION
FROM (SELECT t.*, ROW_NUMBER() OVER (PARTITION BY FAMILY ORDER BY ID_ROW DESC) AS RN
      FROM TMP_CENSUS t WHERE FAMILY IS NOT NULL) x
WHERE RN <= 40
ORDER BY FAMILY, ID_ROW DESC;
