-- Cache rows of "Bogart in colour" style questions under API 1.1.21, before the prompt fix of
-- 2026-12-23 that adds the archive footage and "Self - <role>" exclusions: these rows still hold
-- the old SQL and would keep serving it. Read-only; lists the candidates to retire.
SELECT ID_ROW, API_VERSION, IS_ANONYMIZED, UI_LANGUAGE, TIM_UPDATED, LEFT(QUESTION, 120) AS QUESTION,
       (SQL_QUERY LIKE '%archive footage%''%') AS HAS_NEW_CLAUSE
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '1.1.21' AND COALESCE(DELETED, 0) = 0
  AND (QUESTION LIKE '%colour%' OR QUESTION LIKE '%color%' OR QUESTION LIKE '%couleur%' OR QUESTION LIKE '%Bogart%')
ORDER BY TIM_UPDATED DESC;
