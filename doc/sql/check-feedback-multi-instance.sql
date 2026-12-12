-- Read-only check after the multi-server feedback migration (2026-12-12), any server.
-- Confirms: the two columns and their defaults, one distinct id per rating, ids equal to the
-- deterministic formula of the backfill, and, where the central tables exist, their structure.

SELECT VERSION() AS mariadb_version;

SELECT COLUMN_NAME, COLUMN_TYPE, COLUMN_DEFAULT
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'T_WC_T2S_FEEDBACK'
  AND COLUMN_NAME IN ('FEEDBACK_UID', 'SOURCE_INSTANCE')
ORDER BY ORDINAL_POSITION;

SELECT INDEX_NAME, NON_UNIQUE
FROM information_schema.STATISTICS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'T_WC_T2S_FEEDBACK' AND COLUMN_NAME = 'FEEDBACK_UID';

SELECT COUNT(*) AS rows_total,
       COUNT(DISTINCT FEEDBACK_UID) AS distinct_uid,
       COUNT(SOURCE_INSTANCE) AS rows_marked_copy,
       MIN(ID_FEEDBACK) AS first_id, MAX(ID_FEEDBACK) AS last_id
FROM T_WC_T2S_FEEDBACK;

-- Rows whose id matches the backfill formula of each origin (pv7: own rows; pv8: copies 1 to 17
-- under pv7's name, the rest under its own). Rows created after the migration carry a UUID instead.
SELECT SUM(FEEDBACK_UID = MD5(CONCAT('pv7:', ID_FEEDBACK))) AS uid_like_pv7,
       SUM(FEEDBACK_UID = MD5(CONCAT('pv8:', ID_FEEDBACK))) AS uid_like_pv8
FROM T_WC_T2S_FEEDBACK;

SELECT ID_FEEDBACK, FEEDBACK_UID, SOURCE_INSTANCE
FROM T_WC_T2S_FEEDBACK WHERE ID_FEEDBACK IN (1, 17) ORDER BY ID_FEEDBACK;

SELECT TABLE_NAME, TABLE_ROWS
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME LIKE 'T\_WC\_T2S\_FEEDBACK\_HUB%'
ORDER BY TABLE_NAME;

SELECT TABLE_NAME, COUNT(*) AS columns_n, GROUP_CONCAT(COLUMN_NAME ORDER BY ORDINAL_POSITION) AS columns_list
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME LIKE 'T\_WC\_T2S\_FEEDBACK\_HUB%'
GROUP BY TABLE_NAME;
