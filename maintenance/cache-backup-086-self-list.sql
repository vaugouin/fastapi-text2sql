-- TMDB-MOVIE-PREPROCESS-086, read-only: the original SQL of the cache rows that
-- cache-rewrite-086-self-list.sql changes. Keep the result out of git (questions of users, 1 MB).
-- Undo: SQL_QUERY = UNCOMPRESS(FROM_BASE64(Q)), SQL_PROCESSED = UNCOMPRESS(FROM_BASE64(P)), DELETED = 0.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SELECT CONCAT_WS(';', ID_ROW, REPLACE(TO_BASE64(COMPRESS(SQL_QUERY)), CHAR(10), ''),
       REPLACE(TO_BASE64(COMPRESS(SQL_PROCESSED)), CHAR(10), '')) AS ROW_Q_P
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
  AND (SQL_QUERY LIKE '%NOT IN (''Self'', ''Himself''%' OR SQL_PROCESSED LIKE '%NOT IN (''Self'', ''Himself''%')
ORDER BY ID_ROW;
