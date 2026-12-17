-- FASTAPI-TEXT2SQL-450, question 83 ("Disney movies from when I was a kid, 1990 to 1999"):
-- the mention "Disney" resolves to Disney Television Animation (3475), the only well-credited
-- company whose name, once the trailing descriptors are stripped, is exactly "disney". Before
-- choosing which company a bare brand word should name, count what each Disney company holds:
-- all its films, its films of the 1990s, and among those the feature films (60 minutes or more).
-- SELECT only (voie 1).

SELECT c.ID_COMPANY,
       c.COMPANY_NAME,
       c.ID_PARENT,
       c.MOVIE_COUNT,
       c.SERIE_COUNT,
       SUM(m.RELEASE_YEAR BETWEEN 1990 AND 1999)                        AS MOVIES_1990S,
       SUM(m.RELEASE_YEAR BETWEEN 1990 AND 1999 AND m.RUNTIME >= 60)    AS FEATURES_1990S,
       SUM(m.RELEASE_YEAR BETWEEN 1990 AND 1999 AND m.RUNTIME >= 60
           AND m.IMDB_VOTES >= 10000)                                   AS KNOWN_FEATURES_1990S,
       MIN(m.RELEASE_YEAR)                                              AS FIRST_YEAR,
       MAX(m.RELEASE_YEAR)                                              AS LAST_YEAR
FROM T_WC_T2S_COMPANY c
LEFT JOIN T_WC_T2S_MOVIE_COMPANY mc ON mc.ID_COMPANY = c.ID_COMPANY AND COALESCE(mc.DELETED, 0) = 0
LEFT JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = mc.ID_MOVIE AND COALESCE(m.DELETED, 0) = 0
WHERE c.COMPANY_NAME LIKE '%disney%'
  AND COALESCE(c.DELETED, 0) = 0
  AND COALESCE(c.MOVIE_COUNT, 0) + COALESCE(c.SERIE_COUNT, 0) >= 5
GROUP BY c.ID_COMPANY, c.COMPANY_NAME, c.ID_PARENT, c.MOVIE_COUNT, c.SERIE_COUNT
ORDER BY KNOWN_FEATURES_1990S DESC, FEATURES_1990S DESC, c.MOVIE_COUNT DESC;

-- The 1990s known features of Walt Disney Pictures (2) that Walt Disney Productions (3166) or
-- Disney Television Animation (3475) also carry, to see whether one company covers the other.
SELECT c.COMPANY_NAME, COUNT(*) AS SHARED_WITH_WDP
FROM T_WC_T2S_MOVIE_COMPANY a
JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = a.ID_MOVIE AND m.RELEASE_YEAR BETWEEN 1990 AND 1999 AND m.RUNTIME >= 60
JOIN T_WC_T2S_MOVIE_COMPANY b ON b.ID_MOVIE = a.ID_MOVIE AND b.ID_COMPANY <> a.ID_COMPANY
JOIN T_WC_T2S_COMPANY c ON c.ID_COMPANY = b.ID_COMPANY AND c.COMPANY_NAME LIKE '%disney%'
WHERE a.ID_COMPANY = 2
GROUP BY c.COMPANY_NAME
ORDER BY SHARED_WITH_WDP DESC;
