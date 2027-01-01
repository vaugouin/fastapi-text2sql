-- READ ONLY. Facts behind four defects of the 100-question judge run of 2026-12-26:
-- TV specials counted as films, "death of a dog" matched to "death of a loved one", Academy Award
-- acting nominations that match nothing, "Directing" printed in place of "directors".
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
-- 1. The two programmes taken for feature films, and the flags that could tell them apart.
SELECT ID_MOVIE, MOVIE_TITLE, DAT_RELEASE, RUNTIME, IS_MOVIE, IS_DOCUMENTARY, IS_SHORT_FILM, IMDB_VOTES
FROM T_WC_T2S_MOVIE
WHERE ID_MOVIE = 1218915 OR MOVIE_TITLE LIKE '%Survivor Series%1996%' OR MOVIE_TITLE IN ('The Shootist', 'The Mummy Returns');
SELECT IS_MOVIE, COUNT(*) AS FILMS FROM T_WC_T2S_MOVIE GROUP BY IS_MOVIE;
SELECT g.ID_GENRE, COUNT(*) AS FILMS FROM T_WC_T2S_MOVIE_GENRE g WHERE g.ID_GENRE = 10770 GROUP BY g.ID_GENRE;
SELECT ID_MOVIE, ID_GENRE FROM T_WC_T2S_MOVIE_GENRE WHERE ID_MOVIE = 1218915;
-- 2. Topics that could stand for the death of a dog.
SELECT t.ID_TOPIC, t.TOPIC_NAME, COUNT(mt.ID_MOVIE) AS FILMS
FROM T_WC_T2S_TOPIC t LEFT JOIN T_WC_T2S_MOVIE_TOPIC mt ON mt.ID_TOPIC = t.ID_TOPIC
WHERE t.TOPIC_NAME LIKE '%death of%' OR t.TOPIC_NAME LIKE '%dog%' OR t.TOPIC_NAME LIKE '%animal death%' OR t.TOPIC_NAME LIKE '%pet %'
GROUP BY t.ID_TOPIC, t.TOPIC_NAME ORDER BY FILMS DESC LIMIT 60;
-- 3. The stored names of the Academy Award nominations.
SELECT n.ID_NOMINATION, n.NOMINATION_NAME, COUNT(pn.ID_ROW) AS PERSON_ROWS
FROM T_WC_T2S_NOMINATION n LEFT JOIN T_WC_T2S_PERSON_NOMINATION pn ON pn.ID_NOMINATION = n.ID_NOMINATION
WHERE n.NOMINATION_NAME LIKE '%Academy Award%' GROUP BY n.ID_NOMINATION, n.NOMINATION_NAME ORDER BY PERSON_ROWS DESC LIMIT 40;
-- 4. Served cached answers that print a department name as a noun.
SELECT ID_ROW, API_VERSION, IS_ANONYMIZED, UI_LANGUAGE, TIM_UPDATED, LEFT(QUESTION, 100) AS QUESTION, LEFT(ANSWER, 160) AS ANSWER
FROM T_WC_T2S_CACHE
WHERE COALESCE(DELETED, 0) = 0 AND API_VERSION = '001.001.021'
  AND ANSWER REGEXP BINARY '(^|[^A-Za-z])(Directing|Writing|Editing|Camera|Sound|Production|Costume & Make-Up|Visual Effects|Lighting|Crew|Art)([^A-Za-z]|$)'
ORDER BY ID_ROW;
