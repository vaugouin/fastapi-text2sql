-- Read-only test of the JSON_VALUE parsing of tools/feedback-collector.sh and feedback-serve.sh
-- on pv7 (MariaDB 11.2.3), with pv7's real ratings: JSON built from T_WC_T2S_FEEDBACK as the pull
-- does, parsed as the merge does into a temporary table, compared with the live rows column by
-- column (expected: every *_diff column 0). Then the push parsing on the same JSON (expected:
-- note_diff 0). Generated from the two scripts on 2026-12-19.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SET SESSION group_concat_max_len = 67108864;
SET @j = (SELECT CONCAT('[', GROUP_CONCAT(js ORDER BY id SEPARATOR ','), ']') FROM (SELECT JSON_OBJECT(
  'uid', FEEDBACK_UID, 'src', SOURCE_INSTANCE, 'id', ID_FEEDBACK,
  'request_id', REQUEST_ID, 'question', QUESTION, 'question_hashed', QUESTION_HASHED,
  'ui_language', UI_LANGUAGE, 'api_version', API_VERSION, 'client', CLIENT,
  'rating', RATING, 'comment', COMMENT, 'sql_query', SQL_QUERY, 'result_entity', RESULT_ENTITY,
  'deleted', DELETED, 'dat_creat', DAT_CREAT, 'tim_created', TIM_CREATED, 'tim_updated', TIM_UPDATED,
  'status', ANALYSIS_STATUS, 'note', ANALYSIS_NOTE, 'ticket', TICKET_ID,
  'evals', EVALUATION_IDS, 'tim_analysed', TIM_ANALYSED) AS js, ID_FEEDBACK AS id FROM T_WC_T2S_FEEDBACK WHERE FEEDBACK_UID IS NOT NULL) z);
CREATE TEMPORARY TABLE fb_in (
  uid CHAR(32), src VARCHAR(30), id INT, request_id VARCHAR(64), question MEDIUMTEXT,
  question_hashed VARCHAR(64), ui_language VARCHAR(5), api_version VARCHAR(20), client VARCHAR(30),
  rating TINYINT, comment TEXT, sql_query MEDIUMTEXT, result_entity VARCHAR(50), deleted INT,
  dat_creat DATE, tim_created DATETIME, tim_updated DATETIME, status VARCHAR(20), note MEDIUMTEXT,
  ticket VARCHAR(50), evals VARCHAR(500), tim_analysed DATETIME
) DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci;
-- JSON_TABLE only numbers the objects; every value is read with JSON_VALUE. On pv7's MariaDB
-- 11.2.3, JSON_TABLE PATH columns keep JSON escapes (a comment holding "Result" was stored with
-- backslashes, line breaks of SQL_QUERY as a literal \n) and JSON_UNQUOTE turns 4-byte characters
-- such as emoji into '?'; JSON_VALUE decodes both right (probe of 2026-12-19, fastapi-text2sql
-- doc/sql/probe-json-table-unescape.sql). JSON null gives SQL NULL.
INSERT INTO fb_in
SELECT JSON_VALUE(o, '$.uid'), JSON_VALUE(o, '$.src'), JSON_VALUE(o, '$.id'),
       JSON_VALUE(o, '$.request_id'), JSON_VALUE(o, '$.question'), JSON_VALUE(o, '$.question_hashed'),
       JSON_VALUE(o, '$.ui_language'), JSON_VALUE(o, '$.api_version'), JSON_VALUE(o, '$.client'),
       JSON_VALUE(o, '$.rating'), JSON_VALUE(o, '$.comment'), JSON_VALUE(o, '$.sql_query'),
       JSON_VALUE(o, '$.result_entity'), JSON_VALUE(o, '$.deleted'), JSON_VALUE(o, '$.dat_creat'),
       JSON_VALUE(o, '$.tim_created'), JSON_VALUE(o, '$.tim_updated'), JSON_VALUE(o, '$.status'),
       JSON_VALUE(o, '$.note'), JSON_VALUE(o, '$.ticket'), JSON_VALUE(o, '$.evals'),
       JSON_VALUE(o, '$.tim_analysed')
FROM (SELECT JSON_EXTRACT(@j, CONCAT('$[', t.k - 1, ']')) AS o
      FROM JSON_TABLE(@j, '$[*]' COLUMNS (k FOR ORDINALITY)) AS t) AS x;
SELECT COUNT(*) AS rows_live, (SELECT COUNT(*) FROM fb_in) AS rows_parsed,
  SUM(NOT (i.uid <=> f.FEEDBACK_UID)) AS uid_diff, SUM(NOT (i.question <=> f.QUESTION)) AS question_diff,
  SUM(NOT (i.comment <=> f.COMMENT)) AS comment_diff, SUM(NOT (i.sql_query <=> f.SQL_QUERY)) AS sql_query_diff,
  SUM(NOT (i.note <=> f.ANALYSIS_NOTE)) AS note_diff, SUM(NOT (i.rating <=> f.RATING)) AS rating_diff,
  SUM(NOT (i.tim_created <=> f.TIM_CREATED)) AS tim_created_diff, SUM(NOT (i.tim_analysed <=> f.TIM_ANALYSED)) AS tim_analysed_diff,
  SUM(NOT (i.status <=> f.ANALYSIS_STATUS)) AS status_diff, SUM(NOT (i.evals <=> f.EVALUATION_IDS)) AS evals_diff,
  SUM(NOT (i.dat_creat <=> f.DAT_CREAT)) AS dat_creat_diff, SUM(NOT (i.deleted <=> f.DELETED)) AS deleted_diff,
  SUM(NOT (i.src <=> f.SOURCE_INSTANCE)) AS src_diff
FROM T_WC_T2S_FEEDBACK f JOIN fb_in i ON i.id = f.ID_FEEDBACK;
SET @p = (SELECT CONCAT('[', GROUP_CONCAT(JSON_OBJECT('uid', FEEDBACK_UID, 'status', ANALYSIS_STATUS, 'note', ANALYSIS_NOTE,
  'ticket', TICKET_ID, 'evals', EVALUATION_IDS, 'tim', TIM_ANALYSED) SEPARATOR ','), ']') FROM T_WC_T2S_FEEDBACK);
SELECT COUNT(*) AS push_rows, SUM(NOT (j.note <=> f.ANALYSIS_NOTE)) AS note_diff, SUM(NOT (j.tim <=> f.TIM_ANALYSED)) AS tim_diff, SUM(NOT (j.status <=> f.ANALYSIS_STATUS)) AS status_diff
FROM T_WC_T2S_FEEDBACK f JOIN (
  -- JSON_TABLE only numbers the objects; values are read with JSON_VALUE, which decodes JSON
  -- escapes and keeps emoji on MariaDB 11.2.3 (pv7), where JSON_TABLE PATH columns keep the
  -- backslashes and JSON_UNQUOTE turns 4-byte characters into '?' (probe of 2026-12-19).
  SELECT JSON_VALUE(o, '$.uid') AS uid, JSON_VALUE(o, '$.status') AS status,
         JSON_VALUE(o, '$.note') AS note, JSON_VALUE(o, '$.ticket') AS ticket,
         JSON_VALUE(o, '$.evals') AS evals, CAST(JSON_VALUE(o, '$.tim') AS DATETIME) AS tim
  FROM (SELECT JSON_EXTRACT(@p, CONCAT('$[', t.k - 1, ']')) AS o
        FROM JSON_TABLE(@p, '$[*]' COLUMNS (k FOR ORDINALITY)) AS t) AS x
) j ON f.FEEDBACK_UID = j.uid COLLATE utf8mb4_unicode_ci;
