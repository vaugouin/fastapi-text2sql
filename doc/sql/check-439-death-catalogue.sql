-- FASTAPI-TEXT2SQL-439: every cause of death the Death_name resolver can return, in both languages,
-- with its weight (read only, voie 1, 2026-12-11). Feeds the offline measure of descriptor words
-- ("décès dû au", "death from") stripped before the fuzz gate, against the whole catalogue rather
-- than a ChromaDB shortlist, which is the stricter test.
--   ssh vps-agent run fastapi-text2sql-green/doc/sql/check-439-death-catalogue.sql

SELECT COUNT(*) AS DEATHS, SUM(DEATH_NAME_FR IS NULL OR DEATH_NAME_FR = '') AS NO_FR FROM T_WC_T2S_DEATH;

SELECT ID_DEATH, DEATH_NAME, DEATH_NAME_FR, PERSON_COUNT
FROM T_WC_T2S_DEATH
ORDER BY PERSON_COUNT DESC, ID_DEATH;
