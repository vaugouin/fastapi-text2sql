-- FASTAPI-TEXT2SQL-450, question 99: why do mood words ("bold", "awestruck", "powerful") sit in
-- T_WC_T2S_TOPIC? A keyword becomes a T2S topic only when T_WC_TMDB_KEYWORD.USED_FOR_T2S_TOPIC > 0
-- (classified offline on 2026-03-25 by keywords-processing, then by process 81 of
-- tmdb-movie-preprocess for the keywords still NULL) or USE_FOR_TAGGING > 0. SELECT only (voie 1).

-- 1. The 31 keywords of Inception (27205): their classification and whether they became a topic.
SELECT k.ID_KEYWORD, k.NAME, k.CLASSIFIER_CATEGORY, k.USED_FOR_T2S_TOPIC, k.TOPIC_DECISION_SOURCE, k.USE_FOR_TAGGING,
       t.ID_TOPIC, t.MOVIE_COUNT
FROM T_WC_TMDB_MOVIE_KEYWORD mk
JOIN T_WC_TMDB_KEYWORD k ON k.ID_KEYWORD = mk.ID_KEYWORD
LEFT JOIN T_WC_T2S_TOPIC t ON t.ID_RECORD = k.ID_KEYWORD AND t.TOPIC_SOURCE = 'keyword'
WHERE mk.ID_MOVIE = 27205
ORDER BY t.ID_TOPIC IS NULL, k.CLASSIFIER_CATEGORY, k.NAME;

-- 2. Topics per classifier category, with their films, to see how many mood-like keywords are topics.
SELECT k.CLASSIFIER_CATEGORY, k.USED_FOR_T2S_TOPIC, k.USE_FOR_TAGGING,
       COUNT(*) AS KEYWORDS, COUNT(t.ID_TOPIC) AS TOPICS, SUM(t.MOVIE_COUNT) AS MOVIE_LINKS
FROM T_WC_TMDB_KEYWORD k
LEFT JOIN T_WC_T2S_TOPIC t ON t.ID_RECORD = k.ID_KEYWORD AND t.TOPIC_SOURCE = 'keyword'
GROUP BY k.CLASSIFIER_CATEGORY, k.USED_FOR_T2S_TOPIC, k.USE_FOR_TAGGING
HAVING TOPICS > 0
ORDER BY MOVIE_LINKS DESC;
