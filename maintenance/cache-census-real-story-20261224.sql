-- TMDB-MOVIE-PREPROCESS-087: live cache rows that name the topic 'real story' or 'true story'.
-- Why: until 2026-12-24 the prompts wrote 'true story' for "based on a true story"; no topic has that
-- name, so it resolved to the small topic 'real story' (28 films) instead of 'based on true story'.
-- The rows written then keep serving the short list. Read-only: lists them before they are deleted.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SELECT ID_ROW, API_VERSION, IS_ANONYMIZED, LEFT(QUESTION_HASHED, 12) AS H, TIM_UPDATED, DAT_CREAT, REQUEST_SOURCE,
       SQL_QUERY LIKE '%real story%' AS Q_REAL, SQL_PROCESSED LIKE '%real story%' AS P_REAL,
       SQL_QUERY REGEXP '[''"%]true story' AS Q_TRUE, SQL_PROCESSED REGEXP '[''"%]true story' AS P_TRUE,
       SQL_PROCESSED LIKE '%based on true story%' AS P_BASED, LEFT(QUESTION, 120) AS QUESTION
FROM T_WC_T2S_CACHE
WHERE COALESCE(DELETED, 0) = 0
  AND (SQL_QUERY LIKE '%real story%' OR SQL_PROCESSED LIKE '%real story%'
       OR SQL_QUERY LIKE '%true story%' OR SQL_PROCESSED LIKE '%true story%')
ORDER BY ID_ROW;
