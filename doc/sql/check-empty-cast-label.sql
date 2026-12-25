-- TMDB-MOVIE-PREPROCESS-086, read-only. Should a cast credit with an empty role label count as
-- a self credit? Case: "Movies starring Lauren Bacall and Humphrey Bogart" returns the
-- documentary Hollywood: The Fabulous Era (924917), where both labels are empty.

-- 1. Cast credits by documentary flag, empty label and IS_SELF_CREDIT
SELECT m.IS_DOCUMENTARY, pm.CAST_CHARACTER = '' AS EMPTY_LABEL, pm.IS_SELF_CREDIT,
       COUNT(*) AS CREDITS, COUNT(DISTINCT pm.ID_MOVIE) AS MOVIES
FROM T_WC_T2S_PERSON_MOVIE pm JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = pm.ID_MOVIE
WHERE pm.CREDIT_TYPE = 'cast'
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;

-- 2. Best-known fiction films with empty labels: real roles an "empty = self" rule would drop
SELECT m.ID_MOVIE, m.MOVIE_TITLE, m.RELEASE_YEAR, m.IMDB_VOTES, COUNT(*) AS EMPTY_CREDITS,
       MIN(pm.DISPLAY_ORDER) AS FIRST_ORDER
FROM T_WC_T2S_PERSON_MOVIE pm JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = pm.ID_MOVIE
WHERE pm.CREDIT_TYPE = 'cast' AND pm.CAST_CHARACTER = '' AND m.IS_DOCUMENTARY = 0
GROUP BY m.ID_MOVIE ORDER BY m.IMDB_VOTES DESC LIMIT 15;

-- 3. Best-known documentaries with empty labels: what the narrow rule would drop
SELECT m.ID_MOVIE, m.MOVIE_TITLE, m.RELEASE_YEAR, m.IMDB_VOTES, m.IS_MOVIE, COUNT(*) AS EMPTY_CREDITS
FROM T_WC_T2S_PERSON_MOVIE pm JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = pm.ID_MOVIE
WHERE pm.CREDIT_TYPE = 'cast' AND pm.CAST_CHARACTER = '' AND m.IS_DOCUMENTARY = 1
GROUP BY m.ID_MOVIE ORDER BY m.IMDB_VOTES DESC LIMIT 25;

-- 4. Films with both Bacall and Bogart in the cast
SELECT m.ID_MOVIE, m.MOVIE_TITLE, m.RELEASE_YEAR, m.IS_DOCUMENTARY,
       a.CAST_CHARACTER AS BACALL, a.IS_SELF_CREDIT AS BACALL_SELF,
       b.CAST_CHARACTER AS BOGART, b.IS_SELF_CREDIT AS BOGART_SELF
FROM T_WC_T2S_PERSON pa
JOIN T_WC_T2S_PERSON_MOVIE a ON a.ID_PERSON = pa.ID_PERSON AND a.CREDIT_TYPE = 'cast'
JOIN T_WC_T2S_PERSON_MOVIE b ON b.ID_MOVIE = a.ID_MOVIE AND b.CREDIT_TYPE = 'cast' AND b.ID_PERSON = 4110
JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = a.ID_MOVIE
WHERE pa.PERSON_NAME = 'Lauren Bacall'
ORDER BY m.IS_DOCUMENTARY, m.RELEASE_YEAR;
