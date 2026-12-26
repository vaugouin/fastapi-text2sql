-- TMDB-MOVIE-PREPROCESS-086, read-only (temporary tables): what cache-rewrite-086-self-list.sql
-- would write, and whether the server accepts it. PREPARE resolves every table and column, runs nothing.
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
CREATE TEMPORARY TABLE TMP_FAIL (ID_ROW INT, KIND VARCHAR(10), MSG VARCHAR(200));
SELECT READS_SERIES, COUNT(*) AS CACHE_ROWS, SUM(NOT (OQ <=> NQ)) AS QUERY_CHANGED, SUM(NOT (OP <=> NP)) AS PROCESSED_CHANGED,
       SUM(NQ LIKE '%''Self''%') AS QUERY_STILL_SELF, SUM(NP LIKE '%''Self''%') AS PROCESSED_STILL_SELF
FROM TMP_SELF GROUP BY 1;
DELIMITER //
BEGIN NOT ATOMIC
  DECLARE v_tested INT DEFAULT 0;
  DECLARE v_msg VARCHAR(200);
  FOR r IN (SELECT ID_ROW, 'old' AS K, OQ AS S FROM TMP_SELF WHERE READS_SERIES = 0
            UNION ALL SELECT ID_ROW, 'new', NQ FROM TMP_SELF WHERE READS_SERIES = 0
            UNION ALL SELECT 0, 'control', 'SELECT IS_SELF_CREDIT FROM T_WC_T2S_PERSON_SERIE'
            UNION ALL SELECT ID_ROW, 'newp', NP FROM TMP_SELF WHERE READS_SERIES = 0 AND COALESCE(NP, '') <> '') DO
    BEGIN
      DECLARE CONTINUE HANDLER FOR SQLEXCEPTION
      BEGIN
        GET DIAGNOSTICS CONDITION 1 v_msg = MESSAGE_TEXT;
        INSERT INTO TMP_FAIL VALUES (r.ID_ROW, r.K, v_msg);
      END;
      SET @q = REGEXP_REPLACE(TRIM(TRAILING ';' FROM TRIM(r.S)), '[{][{][A-Za-z0-9_]+[}][}]', '1');
      PREPARE s FROM @q;
    END;
    SET v_tested = v_tested + 1;
  END FOR;
  SELECT v_tested AS QUERIES_TESTED;
END//
DELIMITER ;
-- The control reads a column the series table lacks: it must be the only refusal.
SELECT KIND, COUNT(*) AS REFUSED FROM TMP_FAIL GROUP BY 1;
SELECT KIND, ID_ROW, MSG FROM TMP_FAIL ORDER BY 1, 2 LIMIT 40;
SELECT ID_ROW, NQ FROM TMP_SELF WHERE READS_SERIES = 0 AND (NQ LIKE '%''Self''%' OR OQ <=> NQ) LIMIT 10;
(SELECT ID_ROW, NQ FROM TMP_SELF WHERE READS_SERIES = 0 AND NQ LIKE '%Presenter%' LIMIT 3)
UNION ALL (SELECT ID_ROW, NQ FROM TMP_SELF WHERE READS_SERIES = 0 AND NQ NOT LIKE '%Presenter%' LIMIT 3)
UNION ALL (SELECT ID_ROW, NQ FROM TMP_SELF WHERE OQ LIKE '%Self (voice)%' LIMIT 2);
