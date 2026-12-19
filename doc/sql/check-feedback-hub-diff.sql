-- Which pv7 rating differs between pv7's own T_WC_T2S_FEEDBACK and the hub, and on which column.
-- Read-only, companion of check-feedback-hub.sql (its result of 2026-12-19 found one such row).
SELECT f.ID_FEEDBACK,
       h.QUESTION <=> f.QUESTION AS same_question, h.COMMENT <=> f.COMMENT AS same_comment,
       h.RATING <=> f.RATING AS same_rating, h.TIM_CREATED <=> f.TIM_CREATED AS same_tim_created,
       LENGTH(f.QUESTION) AS len_q_pv7, LENGTH(h.QUESTION) AS len_q_hub,
       LENGTH(f.COMMENT) AS len_c_pv7, LENGTH(h.COMMENT) AS len_c_hub,
       HEX(f.COMMENT) AS hex_c_pv7, HEX(h.COMMENT) AS hex_c_hub,
       f.TIM_UPDATED AS pv7_tim_updated, h.TIM_SOURCE_UPDATED AS hub_tim_source_updated, h.TIM_PULLED
FROM T_WC_T2S_FEEDBACK f
JOIN T_WC_T2S_FEEDBACK_HUB h ON h.FEEDBACK_UID = f.FEEDBACK_UID COLLATE utf8mb4_unicode_ci
WHERE NOT (h.QUESTION <=> f.QUESTION AND h.COMMENT <=> f.COMMENT AND h.RATING <=> f.RATING AND h.TIM_CREATED <=> f.TIM_CREATED);
