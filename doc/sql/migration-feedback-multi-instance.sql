-- Feedback from several API servers: a global id and the origin of copied rows (DRAFT, 2026-12-10).
-- To run on EVERY database that stores user feedback, before its backfill file:
--   1. this file (structure, same on every server)
--   2. backfill-feedback-uid-<server>.sql (existing rows, different on each server)
--
-- Why. Each API server writes T_WC_T2S_FEEDBACK in its own database, and the ratings are analysed
-- in one place. ID_FEEDBACK cannot identify a rating across servers: every server counts from 1,
-- and a server seeded from another server's dump starts with copies of that server's rows, under
-- the same numbers. FEEDBACK_UID is the identity that holds everywhere: generated once, when the
-- rating is stored, and carried unchanged by every copy, so the central table recognises a copy
-- as the same rating instead of counting it twice.
--
-- FEEDBACK_UID: 32 hex characters. New rows get it from the column default (MariaDB UUID(), whose
-- node part differs from one server to another), so the API code and every other writer (back
-- office, manual inserts) need no change. Existing rows get a deterministic value from the
-- backfill files, MD5('<origin server>:<ID_FEEDBACK>'), so that a copied row receives the same
-- id on the server that wrote it and on the server that holds the copy, without any transfer.
--
-- SOURCE_INSTANCE: NULL means "written by the API of this server", the normal case. A non-NULL
-- value names the server that wrote a row this database only holds as a copy (rows that came
-- with a seed dump). The collector that feeds the central table reads it as
-- COALESCE(SOURCE_INSTANCE, <server it is reading>), so the API never has to know its own name.
--
-- Expression defaults need MariaDB 10.2.1 or later (checked on 12.3, 2026-12-10).

ALTER TABLE T_WC_T2S_FEEDBACK
  ADD COLUMN FEEDBACK_UID CHAR(32) NULL DEFAULT (REPLACE(UUID(), '-', ''))
    COMMENT 'Identity of the rating across servers: column default for new rows, MD5(origin:id) for rows older than this column'
    AFTER ID_FEEDBACK,
  ADD COLUMN SOURCE_INSTANCE VARCHAR(30) NULL DEFAULT NULL
    COMMENT 'NULL: written by this server. Otherwise the server that wrote this row, held here as a copy'
    AFTER FEEDBACK_UID;

-- The ADD COLUMN above already gave every existing row a random value from the default; the
-- backfill file replaces it with the deterministic one before this key is relied on.
ALTER TABLE T_WC_T2S_FEEDBACK ADD UNIQUE KEY FEEDBACK_UID (FEEDBACK_UID);

SELECT COUNT(*) AS rows_total, COUNT(FEEDBACK_UID) AS rows_with_uid, COUNT(SOURCE_INSTANCE) AS rows_marked_copy
FROM T_WC_T2S_FEEDBACK;
