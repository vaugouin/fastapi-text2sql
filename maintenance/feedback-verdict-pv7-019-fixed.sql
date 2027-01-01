-- feedback-verdict-pv7-019-fixed.sql
-- Closes user feedback pv7 #19 (2026-12-25 17:53, t2s-front), "Which occupations do Agnès Varda and
-- Stanley Kubrick have in common?": the occupations are now drawn as cards in French too.
-- Written in the feedback hub on pv7; the hourly collector sends it to pv7's own table, and the
-- question can enter the cache again.
-- Writes 1 row of T_WC_T2S_FEEDBACK_HUB, only while its status is still analysed:
--   ssh vps-agent run -e fastapi-text2sql-ops/maintenance/feedback-verdict-pv7-019-fixed.sql

SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

UPDATE T_WC_T2S_FEEDBACK_HUB SET
  ANALYSIS_STATUS = 'fixed',
  ANALYSIS_NOTE = 'presentation : right rows, drawn as bars in French because the stored PERSON_COUNT, a sort key on occupation rows, was read as a ranking. Repaired in result_shape.py (commit 2ca7268), live on pv7 since 2026-12-27. Replayed 2027-01-01 on brown, the live instance, cache off, EN and FR: 7 occupations, card-grid. Data left: director and film producer have no Wikipedia picture, 2 of the 7.',
  TICKET_ID = 'FASTAPI-TEXT2SQL-458',
  EVALUATION_IDS = '3135',
  TIM_ANALYSED = NOW()
WHERE SOURCE_INSTANCE = 'pv7' AND SOURCE_ID = 19 AND ANALYSIS_STATUS = 'analysed';

SELECT ROW_COUNT() AS ROWS_WRITTEN_019;

SELECT SOURCE_INSTANCE, SOURCE_ID, ANALYSIS_STATUS, TICKET_ID, EVALUATION_IDS, TIM_ANALYSED, LEFT(ANALYSIS_NOTE, 60) AS NOTE_START
FROM T_WC_T2S_FEEDBACK_HUB WHERE SOURCE_INSTANCE = 'pv7' AND SOURCE_ID IN (18, 19);

-- pv7's own table: #18 shows that the collector sent the previous verdict back.
SELECT * FROM T_WC_T2S_FEEDBACK WHERE ANALYSIS_STATUS IN ('fixed', 'analysed') ORDER BY TIM_ANALYSED DESC LIMIT 3;
