-- Server pv7 (DRAFT, 2026-12-10): deterministic FEEDBACK_UID for the ratings older than the column.
-- Run after migration-feedback-multi-instance.sql. Every existing row was written by pv7's API.
-- The formula must stay identical to backfill-feedback-uid-pv8.sql: the 17 rows pv8 received
-- with its seed dump get the same ids there.

UPDATE T_WC_T2S_FEEDBACK
SET FEEDBACK_UID = MD5(CONCAT('pv7:', ID_FEEDBACK)),
    SOURCE_INSTANCE = NULL;

SELECT COUNT(*) AS rows_total, COUNT(DISTINCT FEEDBACK_UID) AS distinct_uid, MAX(ID_FEEDBACK) AS max_id
FROM T_WC_T2S_FEEDBACK;
SELECT ID_FEEDBACK, FEEDBACK_UID FROM T_WC_T2S_FEEDBACK WHERE ID_FEEDBACK IN (1, 17) ORDER BY ID_FEEDBACK;
