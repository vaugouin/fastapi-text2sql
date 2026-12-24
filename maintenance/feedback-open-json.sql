-- feedback-open-json.sql
-- The open ratings of every API server, one JSON object per row, for a program to read: the daily
-- triage script runs it through the agent gate (ssh vps-agent run -f fastapi-text2sql-ops/...).
-- SELECT only. Same rows as section 1 of feedback-open.sql. JSON because question and comment are
-- free text typed by the public: a line break or a | in them would break the table the client
-- prints, JSON_OBJECT escapes line breaks and the reader cuts each line at its first and last brace.
-- The last row, {"end": N}, proves the result is complete, an empty list included.

SELECT JSON_OBJECT(
  'feedback_uid', FEEDBACK_UID, 'source', SOURCE_INSTANCE, 'id_feedback', SOURCE_ID,
  'rating', RATING, 'ui_language', UI_LANGUAGE, 'client', CLIENT, 'api_version', API_VERSION,
  'tim_created', CAST(TIM_CREATED AS CHAR), 'tim_pulled', CAST(TIM_PULLED AS CHAR),
  'request_id', REQUEST_ID, 'question', QUESTION, 'comment', COMMENT,
  'sql_query', SQL_QUERY, 'result_entity', RESULT_ENTITY) AS J
FROM T_WC_T2S_FEEDBACK_HUB
WHERE (DELETED IS NULL OR DELETED = 0)
  AND ANALYSIS_STATUS = 'new'
  AND (RATING < 0 OR (COMMENT IS NOT NULL AND COMMENT <> ''))
ORDER BY TIM_CREATED, SOURCE_INSTANCE, SOURCE_ID;

SELECT JSON_OBJECT('end', COUNT(*), 'last_pull',
  (SELECT CAST(MAX(TIM_PULLED) AS CHAR) FROM T_WC_T2S_FEEDBACK_HUB)) AS J
FROM T_WC_T2S_FEEDBACK_HUB
WHERE (DELETED IS NULL OR DELETED = 0)
  AND ANALYSIS_STATUS = 'new'
  AND (RATING < 0 OR (COMMENT IS NOT NULL AND COMMENT <> ''));
