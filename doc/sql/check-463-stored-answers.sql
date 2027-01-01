-- Cached answers on the 1st and the 84th Oscars ceremonies, live and retired (FASTAPI-TEXT2SQL-463).
-- A live row must filter on the ceremony (FILTERED = 1); the rows retired on 2027-01-01 stay DELETED = 1.
-- READ ONLY.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SELECT ID_ROW, COALESCE(DELETED, 0) AS DELETED, TIM_UPDATED,
       SQL_QUERY LIKE '%ID_CEREMONY_WIKIDATA%' AS FILTERED, LEFT(QUESTION, 90) AS QUESTION
FROM T_WC_T2S_CACHE
WHERE QUESTION LIKE '%84th academy%' OR QUESTION LIKE '%1st academy%'
   OR QUESTION LIKE '%84e cérémonie des%' OR QUESTION LIKE '%1ère cérémonie des%' OR QUESTION LIKE '%1re cérémonie des%'
ORDER BY DELETED, ID_ROW;
