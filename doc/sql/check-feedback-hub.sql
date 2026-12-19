-- Check of the central feedback table on pv7, after the collector (tools/feedback-collector.sh) has run.
-- Read-only: SELECT only, runs under the agent account (ssh vps-agent run).
--
-- What should hold, once every server is collected:
--   1. one row per rating: as many distinct FEEDBACK_UID as rows in the hub;
--   2. every rating of pv7's own table is in the hub, marked pv7, with its pv7 id;
--   3. ratings held on two servers (pv8's rows copied from pv7 by the seed dump) have one row in
--      the hub and one copy row per server, and their origin is pv7;
--   4. no rating where a server's verdict is later than the hub's (the merge takes the later one);
--   5. what the next push would send, per server (0 when every server holds the hub's verdict).

SELECT 'hub' AS what, COUNT(*) AS n_rows, COUNT(DISTINCT FEEDBACK_UID) AS n_distinct_uid,
       MIN(TIM_PULLED) AS first_pull, MAX(TIM_PULLED) AS last_pull
FROM T_WC_T2S_FEEDBACK_HUB;

SELECT SOURCE_INSTANCE, COUNT(*) AS n_ratings, MIN(SOURCE_ID) AS min_id, MAX(SOURCE_ID) AS max_id,
       SUM(RATING = -1) AS thumbs_down, SUM(RATING = 1) AS thumbs_up, SUM(DELETED <> 0) AS deleted
FROM T_WC_T2S_FEEDBACK_HUB GROUP BY SOURCE_INSTANCE ORDER BY SOURCE_INSTANCE;

SELECT SOURCE_INSTANCE, ANALYSIS_STATUS, COUNT(*) AS n
FROM T_WC_T2S_FEEDBACK_HUB GROUP BY SOURCE_INSTANCE, ANALYSIS_STATUS ORDER BY SOURCE_INSTANCE, ANALYSIS_STATUS;

-- 2. pv7's own table against the hub: every row present, same origin and id (expected: 0 missing, 0 different).
SELECT COUNT(*) AS pv7_rows,
       SUM(h.FEEDBACK_UID IS NULL) AS missing_in_hub,
       SUM(h.FEEDBACK_UID IS NOT NULL AND NOT (h.SOURCE_INSTANCE = 'pv7' AND h.SOURCE_ID = f.ID_FEEDBACK)) AS wrong_origin,
       SUM(h.FEEDBACK_UID IS NOT NULL AND NOT (h.QUESTION <=> f.QUESTION AND h.COMMENT <=> f.COMMENT
           AND h.RATING <=> f.RATING AND h.TIM_CREATED <=> f.TIM_CREATED AND h.SQL_QUERY <=> f.SQL_QUERY)) AS different_content,
       SUM(h.FEEDBACK_UID IS NOT NULL AND NOT (h.ANALYSIS_NOTE <=> f.ANALYSIS_NOTE AND h.ANALYSIS_STATUS <=> f.ANALYSIS_STATUS)) AS different_verdict
FROM T_WC_T2S_FEEDBACK f
LEFT JOIN T_WC_T2S_FEEDBACK_HUB h ON h.FEEDBACK_UID = f.FEEDBACK_UID COLLATE utf8mb4_unicode_ci;

-- 3. copy rows per server, and ratings held on more than one server.
SELECT INSTANCE, COUNT(*) AS n_copies, MIN(ID_FEEDBACK) AS min_id, MAX(ID_FEEDBACK) AS max_id, MAX(TIM_PULLED) AS last_pull
FROM T_WC_T2S_FEEDBACK_HUB_COPY GROUP BY INSTANCE ORDER BY INSTANCE;

SELECT COUNT(*) AS ratings_on_two_or_more_servers,
       SUM(h.SOURCE_INSTANCE = 'pv7') AS of_which_origin_pv7,
       MIN(h.SOURCE_ID) AS min_source_id, MAX(h.SOURCE_ID) AS max_source_id
FROM (SELECT FEEDBACK_UID FROM T_WC_T2S_FEEDBACK_HUB_COPY GROUP BY FEEDBACK_UID HAVING COUNT(*) >= 2) m
JOIN T_WC_T2S_FEEDBACK_HUB h ON h.FEEDBACK_UID = m.FEEDBACK_UID;

-- Ratings in the hub without any copy row, or copy rows without a hub row (expected: 0 and 0).
SELECT (SELECT COUNT(*) FROM T_WC_T2S_FEEDBACK_HUB h
        WHERE NOT EXISTS (SELECT 1 FROM T_WC_T2S_FEEDBACK_HUB_COPY c WHERE c.FEEDBACK_UID = h.FEEDBACK_UID)) AS hub_without_copy,
       (SELECT COUNT(*) FROM T_WC_T2S_FEEDBACK_HUB_COPY c
        WHERE NOT EXISTS (SELECT 1 FROM T_WC_T2S_FEEDBACK_HUB h WHERE h.FEEDBACK_UID = c.FEEDBACK_UID)) AS copy_without_hub;

-- 4. and 5. verdicts: servers behind the hub (to push) and ahead of it (should be 0 after a pull).
SELECT c.INSTANCE,
       SUM(h.TIM_ANALYSED > COALESCE(c.TIM_VERDICT_PUSHED, '1000-01-01')) AS hub_verdict_later_to_push,
       SUM(c.TIM_VERDICT_PUSHED > COALESCE(h.TIM_ANALYSED, '1000-01-01')) AS server_verdict_later_not_merged
FROM T_WC_T2S_FEEDBACK_HUB_COPY c JOIN T_WC_T2S_FEEDBACK_HUB h ON h.FEEDBACK_UID = c.FEEDBACK_UID
GROUP BY c.INSTANCE ORDER BY c.INSTANCE;

-- Feedback #18 of pv8 (the woman-director question still waiting for its verdict).
SELECT h.SOURCE_INSTANCE, h.SOURCE_ID, h.RATING, h.ANALYSIS_STATUS, h.TICKET_ID, h.TIM_CREATED,
       LEFT(h.QUESTION, 60) AS question, LEFT(h.COMMENT, 60) AS comment
FROM T_WC_T2S_FEEDBACK_HUB h WHERE h.SOURCE_INSTANCE = 'pv8' AND h.SOURCE_ID = 18;
