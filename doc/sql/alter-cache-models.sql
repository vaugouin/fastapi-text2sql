-- FASTAPI-TEXT2SQL-454, 2026-12-22: the models behind each row of T_WC_T2S_CACHE.
--
-- The same question gets a different SQL from another model, and several models write to this
-- table (production, evaluation campaigns), so a row must say who produced it.
--   TEXT2SQL_MODEL           the model that wrote the SQL
--   ENTITY_EXTRACTION_MODEL  the model that extracted the entities
--   COMPLEX_MODEL            the stronger model that rewrote the question, on the row stored
--                            under the original wording after a retry; NULL everywhere else
-- NULL means unknown (every row written before this migration) or not involved.
--
-- ORDER: run this BEFORE restarting an instance on the new code. sql_cache.py works without the
-- columns, but it remembers their absence until its next restart.
--
-- ROUTING: DDL, so voie 2 (the agent account has no ALTER):
--   cd ~/docker/fastapi-text2sql-green && git pull
--   ~/docker/tools/runsqlvaugouindb.sh ~/docker/fastapi-text2sql-green/doc/sql/alter-cache-models.sql
-- Nullable columns added at the end: an INSTANT ALTER on MariaDB, no table rebuild.

ALTER TABLE T_WC_T2S_CACHE
  ADD COLUMN IF NOT EXISTS TEXT2SQL_MODEL varchar(100) DEFAULT NULL AFTER RESULT_INTENT,
  ADD COLUMN IF NOT EXISTS ENTITY_EXTRACTION_MODEL varchar(100) DEFAULT NULL AFTER TEXT2SQL_MODEL,
  ADD COLUMN IF NOT EXISTS COMPLEX_MODEL varchar(100) DEFAULT NULL AFTER ENTITY_EXTRACTION_MODEL;

-- Check: three columns, and how many rows carry a model (0 right after).
SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'T_WC_T2S_CACHE'
    AND COLUMN_NAME IN ('TEXT2SQL_MODEL', 'ENTITY_EXTRACTION_MODEL', 'COMPLEX_MODEL');
SELECT COUNT(*) AS rows_total, COUNT(TEXT2SQL_MODEL) AS rows_with_model FROM T_WC_T2S_CACHE;
