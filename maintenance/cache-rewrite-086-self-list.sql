-- TMDB-MOVIE-PREPROCESS-086: cached queries still testing the old list of "Self" spellings on
-- CAST_CHARACTER now test IS_SELF_CREDIT = 0, as the prompt has asked since 2026-12-23. The list
-- let "Various Roles (archive footage)" through (film 324241 for "Movies with Bacall and Bogart").
-- WRITES T_WC_T2S_CACHE only: about 1,076 rows rewritten (movie credits only), about 24 retired with
-- DELETED = 1 (they also read the series credits, which have no such column).
-- TIM_UPDATED is left as it is: the API serves the newest row of a question, and an old row made
-- newer would hide a better one. Before: cache-backup-086-self-list.sql (undo) and cache-preview.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE TEMPORARY TABLE TMP_SELF AS
SELECT ID_ROW, QUESTION, SQL_QUERY AS OQ, SQL_PROCESSED AS OP,
    (CONCAT(COALESCE(SQL_QUERY, ''), COALESCE(SQL_PROCESSED, '')) LIKE '%T_WC_T2S_PERSON_SERIE%' OR CONCAT(COALESCE(SQL_QUERY, ''), COALESCE(SQL_PROCESSED, '')) LIKE '%T_WC_T2S_PERSON_SEASON%' OR CONCAT(COALESCE(SQL_QUERY, ''), COALESCE(SQL_PROCESSED, '')) LIKE '%T_WC_T2S_PERSON_EPISODE%') AS READS_SERIES,
    REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(SQL_QUERY,
        '((?:[A-Za-z0-9_]+[.])?)CAST_CHARACTER NOT IN [(]\\Q''Self'', ''Himself'', ''Herself'', ''(archive footage)'', ''Self (archive footage)'', ''Self (archive footage) (uncredited)'', ''Self (uncredited)'', ''Host'', ''Presenter''\\E[)]',
        '(\\1IS_SELF_CREDIT = 0 AND \\1CAST_CHARACTER NOT IN (''Host'', ''Presenter''))'),
        '((?:[A-Za-z0-9_]+[.])?)CAST_CHARACTER NOT IN [(]\\Q''Self'', ''Himself'', ''Herself'', ''(archive footage)'', ''Self (archive footage)'', ''Self (archive footage) (uncredited)'', ''Self (uncredited)'', ''archive footage'', ''(archive footage) (uncredited)'', ''Himself (archive footage)'', ''Herself (archive footage)'', ''Himself (archive footage) (uncredited)'', ''Self (archive footage, uncredited)'', ''Self (voice) (archive footage)''\\E[)]',
        '\\1IS_SELF_CREDIT = 0'),
        '((?:[A-Za-z0-9_]+[.])?)CAST_CHARACTER NOT IN [(]\\Q''Self'', ''Himself'', ''Herself'', ''(archive footage)'', ''Self (archive footage)'', ''Self (archive footage) (uncredited)'', ''Self (uncredited)''\\E[)]',
        '\\1IS_SELF_CREDIT = 0') AS NQ,
    REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(SQL_PROCESSED,
        '((?:[A-Za-z0-9_]+[.])?)CAST_CHARACTER NOT IN [(]\\Q''Self'', ''Himself'', ''Herself'', ''(archive footage)'', ''Self (archive footage)'', ''Self (archive footage) (uncredited)'', ''Self (uncredited)'', ''Host'', ''Presenter''\\E[)]',
        '(\\1IS_SELF_CREDIT = 0 AND \\1CAST_CHARACTER NOT IN (''Host'', ''Presenter''))'),
        '((?:[A-Za-z0-9_]+[.])?)CAST_CHARACTER NOT IN [(]\\Q''Self'', ''Himself'', ''Herself'', ''(archive footage)'', ''Self (archive footage)'', ''Self (archive footage) (uncredited)'', ''Self (uncredited)'', ''archive footage'', ''(archive footage) (uncredited)'', ''Himself (archive footage)'', ''Herself (archive footage)'', ''Himself (archive footage) (uncredited)'', ''Self (archive footage, uncredited)'', ''Self (voice) (archive footage)''\\E[)]',
        '\\1IS_SELF_CREDIT = 0'),
        '((?:[A-Za-z0-9_]+[.])?)CAST_CHARACTER NOT IN [(]\\Q''Self'', ''Himself'', ''Herself'', ''(archive footage)'', ''Self (archive footage)'', ''Self (archive footage) (uncredited)'', ''Self (uncredited)''\\E[)]',
        '\\1IS_SELF_CREDIT = 0') AS NP
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
  AND (SQL_QUERY LIKE '%NOT IN (''Self'', ''Himself''%' OR SQL_PROCESSED LIKE '%NOT IN (''Self'', ''Himself''%');
ALTER TABLE TMP_SELF ADD PRIMARY KEY (ID_ROW);
START TRANSACTION;
UPDATE T_WC_T2S_CACHE c JOIN TMP_SELF t ON t.ID_ROW = c.ID_ROW
SET c.SQL_QUERY = t.NQ, c.SQL_PROCESSED = t.NP
WHERE t.READS_SERIES = 0 AND BINARY c.SQL_QUERY <=> BINARY t.OQ;
SELECT ROW_COUNT() AS REWRITTEN;
UPDATE T_WC_T2S_CACHE c JOIN TMP_SELF t ON t.ID_ROW = c.ID_ROW
SET c.DELETED = 1
WHERE t.READS_SERIES = 1;
SELECT ROW_COUNT() AS RETIRED;
COMMIT;
SELECT COUNT(*) AS OLD_LIST_LEFT FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
  AND (SQL_QUERY LIKE '%NOT IN (''Self'', ''Himself''%' OR SQL_PROCESSED LIKE '%NOT IN (''Self'', ''Himself''%');
