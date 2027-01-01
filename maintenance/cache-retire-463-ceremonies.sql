-- Retire 14 cached answers to questions on a given Oscars ceremony ("the 84th Academy Awards"),
-- written before the SQL could filter on the ceremony (FASTAPI-TEXT2SQL-463). They list the winners of
-- every year, or take the smallest award year for the 1st ceremony. A cached answer is served as it
-- is, so the corrected prompt does not reach these questions until the rows are retired.
-- Ids read one by one in doc/sql/check-463-cached-answers-20270101.txt.
-- WRITES: DELETED = 1 on 14 rows of T_WC_T2S_CACHE. Undo: set DELETED = 0 on the same ids.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
UPDATE T_WC_T2S_CACHE
SET DELETED = 1
WHERE ID_ROW IN (42338, 42340, 42346, 42348, 44882, 44883, 44884, 44885, 44888, 44889, 44890, 44891, 47012, 47013)
  AND SQL_QUERY NOT LIKE '%ID_CEREMONY_WIKIDATA%' AND COALESCE(DELETED, 0) = 0;
SELECT ROW_COUNT() AS RETIRED_EXPECTED_14;
SELECT ID_ROW, DELETED, TIM_UPDATED, LEFT(QUESTION, 90) AS QUESTION
FROM T_WC_T2S_CACHE
WHERE ID_ROW IN (42338, 42340, 42346, 42348, 44882, 44883, 44884, 44885, 44888, 44889, 44890, 44891, 47012, 47013)
ORDER BY ID_ROW;
