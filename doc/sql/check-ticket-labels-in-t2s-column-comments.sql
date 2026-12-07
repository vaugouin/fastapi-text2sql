-- List the T2S column comments that still carry a ticket label such as (-234),
-- after migration-strip-ticket-ids-evaluation-execution-comments.sql left 5 behind.
SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, COLUMN_COMMENT
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME LIKE 'T\_WC\_T2S\_%'
  AND COLUMN_COMMENT REGEXP '[(]-[0-9]{3}[)]'
ORDER BY TABLE_NAME, ORDINAL_POSITION;
