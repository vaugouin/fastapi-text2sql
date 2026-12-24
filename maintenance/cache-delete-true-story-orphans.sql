-- TMDB-MOVIE-PREPROCESS-087: delete the 2 cache rows of 2026-11-30 that filter on the topic 'true story'.
-- Why: no topic has that name, so they return 0 films. The API serves the most recent row of a question,
-- so they stay hidden behind the correct rows stored on 2026-12-24, but would come back if those went.
-- Writes T_WC_T2S_CACHE only, 2 rows expected, bounded by the listed ids. Safe to run twice.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
DELETE FROM T_WC_T2S_CACHE
WHERE ID_ROW IN (36474, 38701)
  AND SQL_PROCESSED LIKE '%TOPIC_NAME = ''true story''%';
SELECT ROW_COUNT() AS ROWS_DELETED;
SELECT ID_ROW, TIM_UPDATED, LEFT(QUESTION, 80) AS QUESTION, SQL_PROCESSED LIKE '%based on true story%' AS GOOD_TOPIC
FROM T_WC_T2S_CACHE
WHERE COALESCE(DELETED, 0) = 0 AND (SQL_PROCESSED LIKE '%true story%' OR SQL_PROCESSED LIKE '%real story%');
