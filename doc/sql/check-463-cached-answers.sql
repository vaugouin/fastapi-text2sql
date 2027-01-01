-- FASTAPI-TEXT2SQL-463: live cached answers of questions about a given award ceremony ("the 84th
-- Academy Awards") or about the César family, whose SQL was written before the ceremony filter and
-- the "César" rewrite. A cached answer is served as it is, so the corrected prompt does not reach it.
-- FILTERED = 1 when the SQL already reads the ceremony. Read-only.
SELECT ID_ROW, API_VERSION AS V, IS_ANONYMIZED AS A, UI_LANGUAGE AS L, TIM_UPDATED, LEFT(QUESTION, 130) AS QUESTION,
       (SQL_QUERY LIKE '%ID_CEREMONY_WIKIDATA%') AS FILTERED, LEFT(REPLACE(ANSWER, CHAR(10), ' '), 130) AS ANSWER,
       REPLACE(SUBSTRING(SQL_QUERY, LOCATE(' WHERE ', SQL_QUERY), 260), CHAR(10), ' ') AS W
FROM T_WC_T2S_CACHE
WHERE COALESCE(DELETED, 0) = 0
  AND (QUESTION REGEXP '[0-9]+(st|nd|rd|th|e|er|re|ère|ème|eme)[ ]+([^ ]+[ ]+){0,4}(academy|oscar|award|césar|cesar|bafta|golden|emmy|goya|cannes|festival|cérémonie|ceremony|[{][{]award)'
       OR QUESTION REGEXP 'c[ée]sars?([^a-z]|$)')
  AND (SQL_QUERY LIKE '%AWARD%' OR SQL_QUERY LIKE '%NOMINATION%')
ORDER BY FILTERED, ID_ROW;
