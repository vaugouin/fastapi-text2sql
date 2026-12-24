-- TMDB-MOVIE-PREPROCESS-087: delete the 10 cache rows whose processed SQL names the topic 'real story'.
-- Why: the old prompt wrote 'true story' for "based on a true story", which resolved to the small topic
-- 'real story' (28 films). The prompt now writes 'based on true story' (served by green since
-- 2026-12-24), but these rows would keep giving the short list. They all belong to two questions,
-- "Movies based on a true story" and "Films inspirés d'une histoire vraie", which the API answers
-- again on demand, so nothing is lost. Listed beforehand in cache-census-real-story-20261224-20261224.txt.
-- Writes T_WC_T2S_CACHE only, 10 rows expected, bounded by the listed ids. Safe to run twice.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
DELETE FROM T_WC_T2S_CACHE
WHERE ID_ROW IN (40086, 40088, 40329, 40332, 40580, 40582, 40907, 40909, 42641, 45172)
  AND SQL_PROCESSED LIKE '%real story%';
SELECT ROW_COUNT() AS ROWS_DELETED;
SELECT COUNT(*) AS LIVE_REAL_STORY_ROWS_LEFT
FROM T_WC_T2S_CACHE
WHERE COALESCE(DELETED, 0) = 0 AND (SQL_QUERY LIKE '%real story%' OR SQL_PROCESSED LIKE '%real story%');
SELECT ID_ROW, TIM_UPDATED, LEFT(QUESTION, 80) AS QUESTION, SQL_PROCESSED
FROM T_WC_T2S_CACHE
WHERE COALESCE(DELETED, 0) = 0 AND QUESTION IN ('Movies based on a true story', 'Films inspirés d''une histoire vraie');
