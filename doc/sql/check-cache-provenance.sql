-- FASTAPI-TEXT2SQL-454, read-only: is the provenance written on the rows created since the
-- migration of 2026-12-22? Run it after an instance restarts on the new code, on either server.
-- An instance that started BEFORE the migration remembers that the columns are absent and
-- writes NULL everywhere until its next restart: rows without REQUEST_ID, by hour, show it.

SELECT DATE_FORMAT(TIM_UPDATED, '%Y-%m-%d %H:00') AS hour_written, REQUEST_SOURCE,
       COUNT(*) AS rows_written, COUNT(REQUEST_ID) AS with_request_id,
       COUNT(TEXT2SQL_MODEL) AS with_model, COUNT(PROMPT_FINGERPRINT) AS with_prompts,
       COUNT(LLM_COST_USD) AS with_cost
  FROM T_WC_T2S_CACHE
  WHERE TIM_UPDATED >= NOW() - INTERVAL 12 HOUR
  GROUP BY 1, 2 ORDER BY 1 DESC, 2;

SELECT ID_ROW, TIM_UPDATED, IS_ANONYMIZED, REQUEST_SOURCE, TEXT2SQL_MODEL, ENTITY_EXTRACTION_MODEL,
       COMPLEX_MODEL, PROMPT_FINGERPRINT, LLM_COST_USD, REQUEST_ID
  FROM T_WC_T2S_CACHE ORDER BY ID_ROW DESC LIMIT 12;
