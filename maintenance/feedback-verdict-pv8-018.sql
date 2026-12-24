-- feedback-verdict-pv8-018.sql
-- Verdict on user feedback pv8 #18 (t2s-front on the public demo, API 1.1.21, 2026-12-07 18:08):
-- "Films directed by a woman in 1975?", comment "Jaws and Dersu Usala directed by a woman, really ?!?!".
-- Written in the feedback hub on pv7; the hourly collector sends it to pv8, which holds the rating.
-- Writes 1 row of T_WC_T2S_FEEDBACK_HUB, only while its status is still new:
--   ssh vps-agent run -e fastapi-text2sql-ops/maintenance/feedback-verdict-pv8-018.sql
--
-- WHY analysed AND NOT fixed: the generation is repaired (prompt rule "a director is CREW_JOB =
-- 'Director', never the whole Directing department", 2026-12-14; on 2026-12-24 the three evaluation
-- questions, EN and FR, cache off, gave no intruder), but the cache of pv8 still holds the wrong
-- answer, T_WC_T2S_CACHE row 34838, same API version. An open thumbs down keeps that row from being
-- served; fixed would serve it again. Order: flag the row DELETED = 1 on pv8, then write fixed here.

SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

UPDATE T_WC_T2S_FEEDBACK_HUB SET
  ANALYSIS_STATUS = 'analysed',
  ANALYSIS_NOTE = 'sql_generation : "directed by a woman" became GENDER = 1 AND CREW_DEPARTMENT = ''Directing'' with no CREW_JOB = ''Director'', so any woman of the directing crew matched: Verna Fields, second unit director of Jaws; Teruyo Nogami, script supervisor of Dersu Uzala. Truth: 161 films of 1975 with a woman as Director, the served query matched 232 (71 intruders). Generation repaired by the prompt of 2026-12-14; replayed 2026-12-24 on 1.1.21, 6 of 6 without intruder. Still open: pv8 cache row 34838 holds the wrong answer, to retire before fixed.',
  TICKET_ID = 'FASTAPI-TEXT2SQL-427',
  EVALUATION_IDS = '3012,3013,3014',
  TIM_ANALYSED = NOW()
WHERE SOURCE_INSTANCE = 'pv8' AND SOURCE_ID = 18 AND ANALYSIS_STATUS = 'new';

SELECT ROW_COUNT() AS ROWS_WRITTEN;

SELECT SOURCE_INSTANCE, SOURCE_ID, ANALYSIS_STATUS, TICKET_ID, EVALUATION_IDS, TIM_ANALYSED, LEFT(ANALYSIS_NOTE, 60) AS NOTE_START
FROM T_WC_T2S_FEEDBACK_HUB WHERE SOURCE_INSTANCE = 'pv8' AND SOURCE_ID = 18;

SELECT INSTANCE, ID_FEEDBACK, TIM_PULLED, TIM_VERDICT_PUSHED FROM T_WC_T2S_FEEDBACK_HUB_COPY
WHERE FEEDBACK_UID = (SELECT FEEDBACK_UID FROM T_WC_T2S_FEEDBACK_HUB WHERE SOURCE_INSTANCE = 'pv8' AND SOURCE_ID = 18);
