-- FASTAPI-TEXT2SQL-450, question 99 ("good movies like Inception"): what would a "movies like X"
-- built from shared topics cost at query time? TMDb's similar and recommended lists are weak for
-- Inception (27205), so the candidate pool would come from the films that share its topics, each
-- topic weighted by its rarity (inverse document frequency: LN(films in the catalogue / films
-- holding the topic)), so "dreams" weighs much more than "death" or "paris". The cost depends on
-- the size of each topic's posting list, not on how many topics the film has. SELECT only (voie 1).

-- 1. Inception's topics and the number of films holding each one.
SELECT t.ID_TOPIC, t.TOPIC_NAME, t.TOPIC_TYPE, t.MOVIE_COUNT,
       ROUND(LN(620000 / GREATEST(t.MOVIE_COUNT, 1)), 2) AS IDF
FROM T_WC_T2S_MOVIE_TOPIC mt
JOIN T_WC_T2S_TOPIC t ON t.ID_TOPIC = mt.ID_TOPIC
WHERE mt.ID_MOVIE = 27205 AND COALESCE(mt.DELETED, 0) = 0
ORDER BY t.MOVIE_COUNT DESC;

-- 2. Rows a query would read: all topics, then without topics held by more than 5,000 films.
SELECT SUM(t.MOVIE_COUNT) AS POSTINGS_ALL,
       SUM(CASE WHEN t.MOVIE_COUNT <= 5000 THEN t.MOVIE_COUNT ELSE 0 END) AS POSTINGS_UNDER_5000,
       SUM(t.MOVIE_COUNT > 5000) AS TOPICS_OVER_5000
FROM T_WC_T2S_MOVIE_TOPIC mt
JOIN T_WC_T2S_TOPIC t ON t.ID_TOPIC = mt.ID_TOPIC
WHERE mt.ID_MOVIE = 27205 AND COALESCE(mt.DELETED, 0) = 0;

-- 3. The overlap query itself, timed (wall clock before and after).
SELECT NOW(6) AS T_START;
SELECT m.ID_MOVIE, m.MOVIE_TITLE, m.RELEASE_YEAR, m.IMDB_RATING, m.IMDB_VOTES,
       ROUND(o.SCORE, 2) AS SCORE, o.SHARED
FROM (
    SELECT mt2.ID_MOVIE,
           SUM(LN(620000 / GREATEST(t.MOVIE_COUNT, 1))) AS SCORE,
           COUNT(*) AS SHARED
    FROM T_WC_T2S_MOVIE_TOPIC mt
    JOIN T_WC_T2S_TOPIC t ON t.ID_TOPIC = mt.ID_TOPIC AND t.MOVIE_COUNT <= 5000
    JOIN T_WC_T2S_MOVIE_TOPIC mt2 ON mt2.ID_TOPIC = mt.ID_TOPIC AND mt2.ID_MOVIE <> mt.ID_MOVIE
         AND COALESCE(mt2.DELETED, 0) = 0
    WHERE mt.ID_MOVIE = 27205 AND COALESCE(mt.DELETED, 0) = 0
    GROUP BY mt2.ID_MOVIE
    HAVING COUNT(*) >= 2
) o
JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = o.ID_MOVIE
WHERE m.IMDB_RATING >= 7 AND m.IMDB_VOTES >= 10000 AND COALESCE(m.DELETED, 0) = 0
ORDER BY o.SCORE DESC, m.IMDB_RATING DESC
LIMIT 30;
SELECT NOW(6) AS T_END;
