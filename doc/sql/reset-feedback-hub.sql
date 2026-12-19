-- Empties T_WC_T2S_FEEDBACK_HUB and T_WC_T2S_FEEDBACK_HUB_COPY on pv7, so that the next run of
-- tools/feedback-collector.sh fills them again from every server.
--
-- Why, 2026-12-19: the first collection (17:58) parsed the servers' JSON with JSON_TABLE PATH
-- columns, which on pv7's MariaDB 11.2.3 keep JSON escapes: a comment holding "Result" was stored
-- with backslashes, line breaks as a literal backslash-n. Since the tools commit that follows f081ab7,
-- values are read with JSON_VALUE. The next pull rewrites the rating columns but not a verdict whose
-- TIM_ANALYSED has not changed, so the notes would stay escaped: emptying is the clean repair.
-- Safe while the analysis still writes each server's own table (DEPLOYMENT-027 step 5 not done):
-- the hub holds nothing the servers do not hold.
--
-- Route 2 (DELETE on tables outside the agent account's list):
--   cd ~/docker/fastapi-text2sql-green && git pull
--   ~/docker/tools/runsqlvaugouindb.sh ~/docker/fastapi-text2sql-green/doc/sql/reset-feedback-hub.sql
-- then: ~/docker/tools/feedback-collector.sh

SELECT 'before' AS step, (SELECT COUNT(*) FROM T_WC_T2S_FEEDBACK_HUB) AS hub_rows,
       (SELECT COUNT(*) FROM T_WC_T2S_FEEDBACK_HUB_COPY) AS copy_rows;
DELETE FROM T_WC_T2S_FEEDBACK_HUB_COPY;
DELETE FROM T_WC_T2S_FEEDBACK_HUB;
SELECT 'after' AS step, (SELECT COUNT(*) FROM T_WC_T2S_FEEDBACK_HUB) AS hub_rows,
       (SELECT COUNT(*) FROM T_WC_T2S_FEEDBACK_HUB_COPY) AS copy_rows;
