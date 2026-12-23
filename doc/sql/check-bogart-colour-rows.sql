-- "Bogart in colour" returned no row on 2026-12-23 with the SQL the API now writes
-- (m.IS_COLOR = 1 and the self exclusions). Lists Humphrey Bogart's cast credits with the colour
-- flags and whether each clause of the exclusion keeps them, to see which condition empties it.
SELECT m.ID_MOVIE, m.MOVIE_TITLE, m.RELEASE_YEAR, m.IS_COLOR, m.IS_BLACK_AND_WHITE, m.IS_DOCUMENTARY,
       pm.CAST_CHARACTER,
       (pm.CAST_CHARACTER NOT IN ('Self', 'Himself', 'Herself', '(archive footage)', 'Self (archive footage)', 'Self (archive footage) (uncredited)', 'Self (uncredited)')) AS KEEP_LIST,
       (pm.CAST_CHARACTER NOT LIKE '%archive footage%') AS KEEP_ARCHIVE,
       (pm.CAST_CHARACTER NOT LIKE 'Self - %') AS KEEP_DASH
FROM T_WC_T2S_PERSON p
JOIN T_WC_T2S_PERSON_MOVIE pm ON pm.ID_PERSON = p.ID_PERSON AND pm.CREDIT_TYPE = 'cast'
JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = pm.ID_MOVIE
WHERE p.PERSON_NAME = 'Humphrey Bogart' AND (m.IS_COLOR = 1 OR m.RELEASE_YEAR >= 1950)
ORDER BY m.RELEASE_YEAR;
