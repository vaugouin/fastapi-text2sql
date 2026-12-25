-- FASTAPI-TEXT2SQL-456: retire the cached answers that hide the occupation pass.
-- A cached question skips the first SQL pass, so the second one never runs: "List occupations" kept
-- answering with a list of technical formats. The ids were read one by one in the result of
-- cache-census-456-occupations.sql (2026-12-25): only questions about the trade of a person are here.
-- WRITES: DELETED = 1 on at most 11 rows of T_WC_T2S_CACHE. Undo: set DELETED = 0 on the same ids.
-- The guard on SQL_QUERY spares a row rewritten since with an occupation query.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SELECT ID_ROW, IS_ANONYMIZED, UI_LANGUAGE, RESULT_ENTITY, DELETED, TIM_UPDATED, LEFT(QUESTION, 90) AS QUESTION
FROM T_WC_T2S_CACHE
WHERE ID_ROW IN (36208, 38433, 44904, 46048, 46049, 46050, 46051, 46053, 46274, 46275, 46300)
ORDER BY ID_ROW;
UPDATE T_WC_T2S_CACHE
SET DELETED = 1
WHERE ID_ROW IN (36208, 38433, 44904, 46048, 46049, 46050, 46051, 46053, 46274, 46275, 46300)
  AND API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
  AND SQL_QUERY NOT LIKE '%T_WC_T2S_OCCUPATION%' AND SQL_QUERY NOT LIKE '%T_WC_T2S_PERSON_OCCUPATION%';
SELECT ROW_COUNT() AS RETIRED;
-- Twins still served under the same wording, any id: expected none without an occupation table.
SELECT ID_ROW, IS_ANONYMIZED, UI_LANGUAGE, RESULT_ENTITY, TIM_UPDATED,
       (SQL_QUERY LIKE '%OCCUPATION%') AS USES_OCCUPATION, LEFT(QUESTION, 90) AS QUESTION
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
  AND QUESTION IN (SELECT QUESTION FROM T_WC_T2S_CACHE
    WHERE ID_ROW IN (36208, 38433, 44904, 46048, 46049, 46050, 46051, 46053, 46274, 46275, 46300));
