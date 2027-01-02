-- Read-only. Cached answers that may predate the character answers (before 2027-01-02 17:25):
-- questions about characters whose stored entity is not "character".
SELECT ID_ROW, API_VERSION, UI_LANGUAGE, IS_ANONYMIZED, RESULT_ENTITY, TIM_UPDATED, LEFT(QUESTION, 110) AS QUESTION
FROM T_WC_T2S_CACHE
WHERE COALESCE(DELETED, 0) = 0 AND API_VERSION = '001.001.021' AND COALESCE(RESULT_ENTITY, '') <> 'character'
  AND (QUESTION REGEXP '(which|what|how many|most|quels?|combien|liste?) .*(characters?|personnages?)'
    OR QUESTION REGEXP '^(who is|who was|qui est|tell me about|parle-moi) .*[{]Character_name'
    OR QUESTION REGEXP 'portrayed|incarn')
ORDER BY QUESTION LIMIT 200;
