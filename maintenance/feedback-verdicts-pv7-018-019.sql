-- feedback-verdicts-pv7-018-019.sql
-- Verdicts on user feedback pv7 #18 (2026-12-24 14:57) and #19 (2026-12-25 17:53), both t2s-front,
-- API 1.1.21, "Which occupations do Agnès Varda and Stanley Kubrick have in common?".
-- Written in the feedback hub on pv7; the hourly collector sends them to pv7's own table.
-- Writes 2 rows of T_WC_T2S_FEEDBACK_HUB, only while their status is still new:
--   ssh vps-agent run -e fastapi-text2sql-ops/maintenance/feedback-verdicts-pv7-018-019.sql
--
-- #18 is fixed: the occupation pass is live and the two wrong cache rows (46274, 46275) are retired.
-- #19 stays analysed: the French question is still drawn as bars. While it is open the question
-- stays out of the cache, for #18 too, since both ratings carry the same question.

SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

UPDATE T_WC_T2S_FEEDBACK_HUB SET
  ANALYSIS_STATUS = 'fixed',
  ANALYSIS_NOTE = 'sql_generation : the first pass knew no occupation and matched the two persons on KNOWN_FOR_DEPARTMENT, so it returned the two directors themselves. Repaired by the occupation pass, live since 2026-12-25; cache rows 46274 and 46275 retired the same day. Replayed 2026-12-26 on violet, cache off, EN and FR: the 7 shared occupations, equal to the intersection of the two person pages.',
  TICKET_ID = 'FASTAPI-TEXT2SQL-456',
  EVALUATION_IDS = '3135',
  TIM_ANALYSED = NOW()
WHERE SOURCE_INSTANCE = 'pv7' AND SOURCE_ID = 18 AND ANALYSIS_STATUS = 'new';

SELECT ROW_COUNT() AS ROWS_WRITTEN_018;

UPDATE T_WC_T2S_FEEDBACK_HUB SET
  ANALYSIS_STATUS = 'analysed',
  ANALYSIS_NOTE = 'presentation : right rows, no picture on the cards at the time of the click. Picture cards written in t2s-front 1.45.1 an hour later. Still open: the French question is ordered by PERSON_COUNT, a stored column that result_shape.py does not list among the default sort keys, so it is drawn as ranked-bars (replay of 2026-12-26, English gives card-grid). Data: director and film producer have no Wikipedia picture, 2 of the 7.',
  TICKET_ID = 'FASTAPI-TEXT2SQL-458',
  EVALUATION_IDS = '3135',
  TIM_ANALYSED = NOW()
WHERE SOURCE_INSTANCE = 'pv7' AND SOURCE_ID = 19 AND ANALYSIS_STATUS = 'new';

SELECT ROW_COUNT() AS ROWS_WRITTEN_019;

SELECT SOURCE_INSTANCE, SOURCE_ID, ANALYSIS_STATUS, TICKET_ID, EVALUATION_IDS, TIM_ANALYSED, LEFT(ANALYSIS_NOTE, 60) AS NOTE_START
FROM T_WC_T2S_FEEDBACK_HUB WHERE SOURCE_INSTANCE = 'pv7' AND SOURCE_ID IN (18, 19);
