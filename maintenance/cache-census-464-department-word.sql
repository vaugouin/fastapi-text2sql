-- FASTAPI-TEXT2SQL-464: cached answers (1.1.21) that print the stored department (Directing, Writing,
-- Camera...) where the visitor wrote "directors", "scénaristes"... READ ONLY.
-- Full question, answer and justification, to write each correction by hand.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SELECT ID_ROW, UI_LANGUAGE, IS_ANONYMIZED, QUESTION, ANSWER, JUSTIFICATION
FROM T_WC_T2S_CACHE
WHERE COALESCE(DELETED, 0) = 0 AND API_VERSION = '001.001.021'
  AND ANSWER REGEXP BINARY '(^|[^A-Za-z])(Directing|Writing|Editing|Camera|Production|Costume & Make-Up|Visual Effects|Lighting|Crew|Art)([^A-Za-z]|$)'
  AND ANSWER NOT LIKE '%{{%'
ORDER BY ID_ROW;
