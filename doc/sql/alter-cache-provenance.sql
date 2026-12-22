-- FASTAPI-TEXT2SQL-454, 2026-12-22: where each row of T_WC_T2S_CACHE comes from.
--
-- The same question gets a different SQL from another model or another version of the prompt, and
-- several clients write to this table (sites, voice, evaluation campaigns): a row must say who
-- produced it.
--   TEXT2SQL_MODEL           the model that wrote the SQL
--   ENTITY_EXTRACTION_MODEL  the model that extracted the entities
--   COMPLEX_MODEL            the stronger model that rewrote the question, on the row stored
--                            under the original wording after a retry; NULL everywhere else
--   PROMPT_FINGERPRINT       text2sql=<id>;entity_extraction=<id>, git blob ids of the prompts
--   LLM_COST_USD             cost of the whole request at list prices. The rows of one request
--                            carry the same figure: count it once per REQUEST_ID
--   REQUEST_ID               the JSON journal of the request
--   REQUEST_SOURCE           the client that asked (header X-T2S-Client)
-- NULL means unknown (every row written before this migration) or not involved.
--
-- ORDER: run this BEFORE restarting an instance on the new code. sql_cache.py works without the
-- columns, but it remembers their absence until its next restart.
--
-- ROUTING: DDL, so voie 2 (the agent account has no ALTER):
--   cd ~/docker/fastapi-text2sql-green && git pull
--   ~/docker/tools/runsqlvaugouindb.sh ~/docker/fastapi-text2sql-green/doc/sql/alter-cache-provenance.sql
-- Nullable columns added at the end, then one small index (REQUEST_ID, to go from a feedback or
-- a journal to its rows).

ALTER TABLE T_WC_T2S_CACHE
  ADD COLUMN IF NOT EXISTS TEXT2SQL_MODEL varchar(100) DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS ENTITY_EXTRACTION_MODEL varchar(100) DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS COMPLEX_MODEL varchar(100) DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS PROMPT_FINGERPRINT varchar(100) DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS LLM_COST_USD double DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS REQUEST_ID varchar(64) DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS REQUEST_SOURCE varchar(40) DEFAULT NULL;

ALTER TABLE T_WC_T2S_CACHE ADD INDEX IF NOT EXISTS REQUEST_ID (REQUEST_ID);

-- Check: seven columns, and how many rows carry a model (0 right after).
SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'T_WC_T2S_CACHE'
    AND COLUMN_NAME IN ('TEXT2SQL_MODEL', 'ENTITY_EXTRACTION_MODEL', 'COMPLEX_MODEL',
                        'PROMPT_FINGERPRINT', 'LLM_COST_USD', 'REQUEST_ID', 'REQUEST_SOURCE');
SELECT COUNT(*) AS rows_total, COUNT(TEXT2SQL_MODEL) AS rows_with_model FROM T_WC_T2S_CACHE;
