-- Central feedback table, on the analysis server only (pv7) (DRAFT, 2026-12-10).
-- Run after migration-feedback-multi-instance.sql and its backfill on every server.
--
-- One row per rating, whatever server it was given on, keyed by FEEDBACK_UID. A collector copies
-- the rows of every server here (pv7's own included, the same way as the others), and the
-- analysis (skill analyse-feedback, the daily routine) reads and writes this table only.
--
-- Why not pv7's own T_WC_T2S_FEEDBACK: pv7's API reads that table to decide when to skip its
-- cache (an open thumbs down bypasses every cache tier for that question). Rows of other servers
-- there would make pv7 bypass its cache for questions asked elsewhere.
--
-- Two directions, one owner per column, so the two never overwrite each other:
--   server to hub  (collector, insert or update): the columns the API writes, plus DELETED
--   hub to servers (collector, after the analysis): ANALYSIS_STATUS, ANALYSIS_NOTE, TICKET_ID,
--                  EVALUATION_IDS, TIM_ANALYSED, sent to EVERY server that holds the rating.
-- The verdict has to go back: on the server that served the search, an open thumbs down keeps
-- that question out of the cache until its analysis says fixed or not_a_defect.
--
-- T_WC_T2S_FEEDBACK_HUB_COPY lists where each rating exists, one row per (rating, server): a
-- rating copied by a seed dump lives on two servers and its verdict must reach both.

CREATE TABLE IF NOT EXISTS T_WC_T2S_FEEDBACK_HUB (
  FEEDBACK_UID      CHAR(32)     NOT NULL,
  SOURCE_INSTANCE   VARCHAR(30)  NOT NULL COMMENT 'Server whose API stored the rating',
  SOURCE_ID         INT(11)      NOT NULL COMMENT 'ID_FEEDBACK on that server',
  REQUEST_ID        VARCHAR(64)  DEFAULT NULL COMMENT 'Search request id; its journal is in the logs of SOURCE_INSTANCE',
  QUESTION          MEDIUMTEXT   DEFAULT NULL,
  QUESTION_HASHED   VARCHAR(64)  DEFAULT NULL,
  UI_LANGUAGE       VARCHAR(5)   DEFAULT NULL,
  API_VERSION       VARCHAR(20)  DEFAULT NULL,
  CLIENT            VARCHAR(30)  DEFAULT NULL,
  RATING            TINYINT(4)   DEFAULT NULL,
  COMMENT           TEXT         DEFAULT NULL,
  SQL_QUERY         MEDIUMTEXT   DEFAULT NULL,
  RESULT_ENTITY     VARCHAR(50)  DEFAULT NULL,
  DELETED           INT(5)       DEFAULT 0,
  DAT_CREAT         DATE         DEFAULT NULL,
  TIM_CREATED       DATETIME     DEFAULT NULL COMMENT 'When the server stored the rating',
  TIM_SOURCE_UPDATED DATETIME    DEFAULT NULL COMMENT 'TIM_UPDATED on the source server at the last pull',
  ANALYSIS_STATUS   VARCHAR(20)  NOT NULL DEFAULT 'new',
  ANALYSIS_NOTE     MEDIUMTEXT   DEFAULT NULL,
  TICKET_ID         VARCHAR(50)  DEFAULT NULL,
  EVALUATION_IDS    VARCHAR(500) DEFAULT NULL,
  TIM_ANALYSED      DATETIME     DEFAULT NULL,
  TIM_PULLED        DATETIME     DEFAULT NULL COMMENT 'Last time the collector copied this rating here',
  PRIMARY KEY (FEEDBACK_UID),
  KEY SOURCE (SOURCE_INSTANCE, SOURCE_ID),
  KEY REQUEST_ID (REQUEST_ID),
  KEY QUESTION_HASHED (QUESTION_HASHED),
  KEY ANALYSIS_STATUS (ANALYSIS_STATUS),
  KEY RATING (RATING),
  KEY TIM_CREATED (TIM_CREATED)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='User feedback of every API server, for one analysis; verdicts are sent back to each server';

CREATE TABLE IF NOT EXISTS T_WC_T2S_FEEDBACK_HUB_COPY (
  FEEDBACK_UID        CHAR(32)    NOT NULL,
  INSTANCE            VARCHAR(30) NOT NULL COMMENT 'Server that holds this rating, as its own or as a copy',
  ID_FEEDBACK         INT(11)     NOT NULL COMMENT 'ID_FEEDBACK on that server',
  TIM_PULLED          DATETIME    DEFAULT NULL,
  TIM_VERDICT_PUSHED  DATETIME    DEFAULT NULL COMMENT 'Last verdict written back to that server; pushed again when TIM_ANALYSED is later',
  PRIMARY KEY (FEEDBACK_UID, INSTANCE),
  KEY INSTANCE (INSTANCE, ID_FEEDBACK)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Where each rating of T_WC_T2S_FEEDBACK_HUB exists, so its verdict reaches every copy';
