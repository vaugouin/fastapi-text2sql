-- TMDB-MOVIE-PREPROCESS-086, read-only (temporary tables only). Older cached queries test
-- (IS_DOCUMENTARY = 1 OR IS_SELF_CREDIT = 0), which lets every documentary into a person's films.
-- The prompt now keeps that form for the cast of a named title alone, whose people are credited as
-- "Self" when it is a documentary. This runs each cached query with a real name twice, with and
-- without the documentary half, and lists what would disappear. The final LIMIT is taken off, so
-- that a film pushed out of a top 10 is not mistaken for one that was excluded.
-- Anonymized rows hold placeholders and cannot run: section 4 tells which have a tested twin.
-- Keep the result out of git (questions of users).
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SET SESSION group_concat_max_len = 4000000;
CREATE TEMPORARY TABLE TMP_DOC AS
SELECT ID_ROW, COALESCE(IS_ANONYMIZED, 0) AS ANON, UI_LANGUAGE, QUESTION, SQL_QUERY,
       REGEXP_REPLACE(REGEXP_REPLACE(COALESCE(NULLIF(SQL_PROCESSED, ''), SQL_QUERY), '[; \r\n]+$', ''), '(?i) LIMIT [0-9]+( OFFSET [0-9]+)?$', '') AS S,
       CASE WHEN QUESTION REGEXP '(?i)documenta' THEN 'asks documentaries'
            WHEN SQL_QUERY REGEXP 'MOVIE_TITLE[A-Z_]* (=|LIKE|IN) ' THEN 'names a title'
            ELSE 'films vary' END AS CATEGORY
FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0 AND SQL_QUERY LIKE '%IS_SELF_CREDIT%'
  AND SQL_QUERY REGEXP 'IS_DOCUMENTARY = 1 OR [(]*([A-Za-z0-9_]+[.])?IS_SELF_CREDIT';
ALTER TABLE TMP_DOC ADD PRIMARY KEY (ID_ROW), ADD COLUMN KIND CHAR(1), ADD COLUMN STATUS VARCHAR(200);
UPDATE TMP_DOC SET KIND = CASE
    WHEN S REGEXP '^SELECT (DISTINCT )?([A-Za-z0-9_]+[.])?ID_MOVIE' THEN 'M'
    WHEN S REGEXP '^SELECT (DISTINCT )?([A-Za-z0-9_]+[.])?ID_PERSON' THEN 'P' ELSE 'O' END;
-- A query that names nothing reads every credit: 45 s for "directors who starred in their own
-- movies" (2026-12-27), and max_statement_time is not applied inside a compound statement.
UPDATE TMP_DOC SET STATUS = 'names nothing, too long, not run'
WHERE ANON = 0 AND S NOT REGEXP '(_NAME|_TITLE)[A-Z_]* (=|IN|LIKE) *[(]?''' AND KIND <> 'O';
CREATE TEMPORARY TABLE TMP_RES (ID_ROW INT, SIDE CHAR(1), ID INT, PRIMARY KEY (ID_ROW, SIDE, ID));
DELIMITER //
BEGIN NOT ATOMIC
  DECLARE v_msg VARCHAR(200);
  DECLARE v_start DATETIME DEFAULT SYSDATE();
  FOR r IN (SELECT ID_ROW, KIND, S FROM TMP_DOC WHERE ANON = 0 AND KIND <> 'O' AND STATUS IS NULL ORDER BY ID_ROW) DO
    -- 50 s in all: what is left shows as "not reached", never as unchanged.
    IF TIMESTAMPDIFF(SECOND, v_start, SYSDATE()) < 50 THEN
      BEGIN
        DECLARE EXIT HANDLER FOR SQLEXCEPTION
        BEGIN
          GET DIAGNOSTICS CONDITION 1 v_msg = MESSAGE_TEXT;
          UPDATE TMP_DOC SET STATUS = CONCAT('error: ', LEFT(v_msg, 180)) WHERE ID_ROW = r.ID_ROW;
        END;
        SET @c = IF(r.KIND = 'M', 'ID_MOVIE', 'ID_PERSON');
        -- Ids go through a variable: under INSERT ... SELECT the server drops the plan it uses for
        -- a plain read, and the same query goes from 0.06 s to more than 12 s (2026-12-27).
        SET @q = CONCAT('SELECT GROUP_CONCAT(DISTINCT x.', @c, ') INTO @a FROM (', r.S, ') x');
        PREPARE s FROM @q; EXECUTE s;
        SET @n = REGEXP_REPLACE(r.S, '([A-Za-z0-9_]+[.])?IS_DOCUMENTARY = 1 OR (?=[(]*([A-Za-z0-9_]+[.])?IS_SELF_CREDIT)', '');
        SET @q = CONCAT('SELECT GROUP_CONCAT(DISTINCT x.', @c, ') INTO @b FROM (', @n, ') x');
        PREPARE s FROM @q; EXECUTE s;
        INSERT INTO TMP_RES SELECT r.ID_ROW, 'A', j.ID FROM JSON_TABLE(CONCAT('[', COALESCE(@a, ''), ']'), '$[*]' COLUMNS (ID INT PATH '$')) j;
        INSERT INTO TMP_RES SELECT r.ID_ROW, 'B', j.ID FROM JSON_TABLE(CONCAT('[', COALESCE(@b, ''), ']'), '$[*]' COLUMNS (ID INT PATH '$')) j;
        UPDATE TMP_DOC SET STATUS = 'ok' WHERE ID_ROW = r.ID_ROW;
      END;
    END IF;
  END FOR;
END//
DELIMITER ;
CREATE TEMPORARY TABLE TMP_CMP AS
SELECT d.ID_ROW, d.CATEGORY, d.KIND, d.UI_LANGUAGE, d.QUESTION,
       COALESCE(SUM(a.SIDE = 'A'), 0) AS N_BEFORE,
       COALESCE(SUM(a.SIDE = 'B'), 0) AS N_AFTER
FROM TMP_DOC d LEFT JOIN TMP_RES a ON a.ID_ROW = d.ID_ROW
WHERE d.STATUS = 'ok' GROUP BY d.ID_ROW, d.CATEGORY, d.KIND, d.UI_LANGUAGE, d.QUESTION;
CREATE TEMPORARY TABLE TMP_LOST AS
SELECT a.ID_ROW, a.ID, IF(d.KIND = 'M', a.ID, 0) AS ID_M, IF(d.KIND = 'P', a.ID, 0) AS ID_P
FROM TMP_RES a JOIN TMP_DOC d ON d.ID_ROW = a.ID_ROW LEFT JOIN TMP_RES b ON b.ID_ROW = a.ID_ROW AND b.SIDE = 'B' AND b.ID = a.ID
WHERE a.SIDE = 'A' AND b.ID IS NULL;

-- 1. Coverage: every live row with the condition
SELECT ANON, CATEGORY, KIND, COALESCE(STATUS, IF(ANON = 1, 'placeholders, not run', IF(KIND = 'O', 'neither films nor persons, not run', 'not reached'))) AS STATUS, COUNT(*) AS CACHE_ROWS
FROM TMP_DOC GROUP BY 1, 2, 3, 4;
-- 2. Effect
SELECT CATEGORY, KIND, COUNT(*) AS TESTED, SUM(N_BEFORE = N_AFTER) AS UNCHANGED, SUM(N_BEFORE > N_AFTER AND N_AFTER > 0) AS SHORTER,
       SUM(N_BEFORE > 0 AND N_AFTER = 0) AS BECOMES_EMPTY, SUM(N_AFTER > N_BEFORE) AS LONGER, SUM(N_BEFORE) AS RESULTS_BEFORE, SUM(N_AFTER) AS RESULTS_AFTER
FROM TMP_CMP GROUP BY 1, 2;
-- 3. The questions that change, with the first names lost
SELECT c.ID_ROW, c.CATEGORY, c.KIND, c.UI_LANGUAGE AS UI, c.N_BEFORE, c.N_AFTER, LEFT(c.QUESTION, 100) AS QUESTION,
       (SELECT LEFT(GROUP_CONCAT(COALESCE(m.MOVIE_TITLE, p.PERSON_NAME) ORDER BY COALESCE(m.IMDB_VOTES, p.POPULARITY) DESC SEPARATOR ' | '), 170)
        FROM TMP_LOST l LEFT JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = l.ID_M
        LEFT JOIN T_WC_T2S_PERSON p ON p.ID_PERSON = l.ID_P WHERE l.ID_ROW = c.ID_ROW) AS LOST
FROM TMP_CMP c WHERE c.N_BEFORE <> c.N_AFTER ORDER BY c.CATEGORY, c.N_AFTER = 0 DESC, c.ID_ROW;
-- 4. Anonymized rows, and whether the row written just before them is a tested one
SELECT d.CATEGORY, IF(t.STATUS = 'ok', 'tested twin', 'no tested twin') AS TWIN, COUNT(*) AS CACHE_ROWS
FROM TMP_DOC d LEFT JOIN TMP_DOC t ON t.ID_ROW = d.ID_ROW - 1 AND t.ANON = 0
WHERE d.ANON = 1 GROUP BY 1, 2;
-- 5. Rows not compared
SELECT ID_ROW, CATEGORY, KIND, STATUS, LEFT(QUESTION, 110) AS QUESTION FROM TMP_DOC
WHERE ANON = 0 AND COALESCE(STATUS, '') <> 'ok' ORDER BY ID_ROW LIMIT 60;
-- 6. The live rows, unchanged by this file
SELECT COUNT(*) AS LIVE_ROWS_WITH_CONDITION FROM T_WC_T2S_CACHE
WHERE API_VERSION = '001.001.021' AND COALESCE(DELETED, 0) = 0
  AND SQL_QUERY REGEXP 'IS_DOCUMENTARY = 1 OR [(]*([A-Za-z0-9_]+[.])?IS_SELF_CREDIT';
