-- feedback-fixed-pv8-018.sql
-- Closes user feedback pv8 #18 ("Films directed by a woman in 1975?", public demo, 2026-12-07):
-- analysed becomes fixed. Follows feedback-verdict-pv8-018.sql, which holds the diagnosis.
-- Written in the feedback hub on pv7; the hourly collector sends it to pv8, which holds the rating.
-- Writes 1 row of T_WC_T2S_FEEDBACK_HUB, only while its status is still analysed:
--   ssh vps-agent run -e fastapi-text2sql-ops/maintenance/feedback-fixed-pv8-018.sql
--
-- WHY fixed IS SAFE NOW: a thumbs down that is no longer open lets the cache serve the question again,
-- so the wrong cached answers had to go first. On 2026-12-24 the pv8 rows 34838, 39683, 39686, 39687
-- and 39688 of T_WC_T2S_CACHE were flagged DELETED = 1, and no servable row there keeps the faulty
-- pattern (GENDER = 1 with CREW_DEPARTMENT = 'Directing').
-- TIM_ANALYSED must move too: the collector only sends a verdict whose date has changed.

SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

UPDATE T_WC_T2S_FEEDBACK_HUB SET
  ANALYSIS_STATUS = 'fixed',
  ANALYSIS_NOTE = REPLACE(ANALYSIS_NOTE,
    'Still open: pv8 cache row 34838 holds the wrong answer, to retire before fixed.',
    'Fixed 2026-12-24: pv8 cache rows 34838, 39683, 39686, 39687, 39688 retired.'),
  TIM_ANALYSED = NOW()
WHERE SOURCE_INSTANCE = 'pv8' AND SOURCE_ID = 18 AND ANALYSIS_STATUS = 'analysed';

SELECT ROW_COUNT() AS ROWS_WRITTEN;

SELECT SOURCE_INSTANCE, SOURCE_ID, ANALYSIS_STATUS, TICKET_ID, EVALUATION_IDS, TIM_ANALYSED, RIGHT(ANALYSIS_NOTE, 80) AS NOTE_END
FROM T_WC_T2S_FEEDBACK_HUB WHERE SOURCE_INSTANCE = 'pv8' AND SOURCE_ID = 18;
