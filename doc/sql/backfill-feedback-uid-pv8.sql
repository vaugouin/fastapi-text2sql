-- Server pv8 (DRAFT, 2026-12-10): deterministic FEEDBACK_UID for the ratings older than the column.
-- Run after migration-feedback-multi-instance.sql, as root on pv8 (no agent gate there).
--
-- pv8's database was seeded from the pv7 dump of 2026-11-30. Its rows 1 to 17 (created before
-- 2026-12-01) are copies of pv7's rows 1 to 17: same formula as backfill-feedback-uid-pv7.sql,
-- so they get the same ids as on pv7, and they are marked as pv7's. Rows from 18 on were written
-- by pv8's own API (first one 2026-12-06). Checked on 2026-12-10: MAX(ID_FEEDBACK) of the rows
-- created before 2026-12-01 is 17. Re-check before running; the boundary is the seed, not a date
-- chosen here.

SET @seed_max_id = (SELECT MAX(ID_FEEDBACK) FROM T_WC_T2S_FEEDBACK WHERE TIM_CREATED < '2026-12-01');
SELECT @seed_max_id AS seed_max_id_must_be_17;

UPDATE T_WC_T2S_FEEDBACK
SET FEEDBACK_UID = IF(ID_FEEDBACK <= @seed_max_id, MD5(CONCAT('pv7:', ID_FEEDBACK)), MD5(CONCAT('pv8:', ID_FEEDBACK))),
    SOURCE_INSTANCE = IF(ID_FEEDBACK <= @seed_max_id, 'pv7', NULL);

SELECT COALESCE(SOURCE_INSTANCE, 'pv8 (own)') AS origin, COUNT(*) AS rows_n, MIN(ID_FEEDBACK) AS first_id, MAX(ID_FEEDBACK) AS last_id
FROM T_WC_T2S_FEEDBACK GROUP BY origin;
SELECT ID_FEEDBACK, FEEDBACK_UID FROM T_WC_T2S_FEEDBACK WHERE ID_FEEDBACK IN (1, 17) ORDER BY ID_FEEDBACK;
