-- FASTAPI-TEXT2SQL-464: put the trade back in 74 cached answers that print the stored department.
-- The sentence of a cached answer is served as it was written, so the corrected code does not help
-- here: "Here are Japanese Directing" stays until the row is changed. Only the sentence is wrong,
-- the SQL is right, so the rows are corrected and not retired (no model call to pay again).
-- Each correction was written after reading the row (cache-census-464-department-word.sql, 2027-01-01).
-- WRITES: ANSWER on 74 rows of T_WC_T2S_CACHE, one sentence fragment each, guarded by the old fragment.
-- Safe to run twice. Undo: the old sentences are in the census result of the same day.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SET @done = 0;
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'described as working in Camera', 'cinematographer')
WHERE ID_ROW IN (34935) AND LOCATE(BINARY 'described as working in Camera', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'described as Writing', 'writer')
WHERE ID_ROW IN (35418) AND LOCATE(BINARY 'described as Writing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'birth countries of Directing Palme d''Or winners', 'birth countries of the directors of Palme d''Or winners')
WHERE ID_ROW IN (36956) AND LOCATE(BINARY 'birth countries of Directing Palme d''Or winners', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'des Directing lauréats', 'des réalisateurs lauréats')
WHERE ID_ROW IN (39181) AND LOCATE(BINARY 'des Directing lauréats', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'known for Directing or Writing', 'known for directing or writing')
WHERE ID_ROW IN (40021, 40515) AND LOCATE(BINARY 'known for Directing or Writing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'the Directing and Writing associated with suicide', 'the directors and writers whose death is associated with suicide')
WHERE ID_ROW IN (40263, 40760) AND LOCATE(BINARY 'the Directing and Writing associated with suicide', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'Directing ou Writing morts', 'réalisateurs ou scénaristes morts')
WHERE ID_ROW IN (40023, 40025) AND LOCATE(BINARY 'Directing ou Writing morts', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'Directing ou Writing associés à suicide', 'réalisateurs ou scénaristes morts par suicide')
WHERE ID_ROW IN (40265, 40267) AND LOCATE(BINARY 'Directing ou Writing associés à suicide', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'Directing ou Writing dont le décès correspond à suicide', 'réalisateurs ou scénaristes morts par suicide')
WHERE ID_ROW IN (40762) AND LOCATE(BINARY 'Directing ou Writing dont le décès correspond à suicide', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'Directing or Writing', 'directors or writers')
WHERE ID_ROW IN (42219) AND LOCATE(BINARY 'Directing or Writing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'Directing ou Writing qui se sont suicide', 'réalisateurs ou scénaristes qui se sont suicidés')
WHERE ID_ROW IN (44764) AND LOCATE(BINARY 'Directing ou Writing qui se sont suicide', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'Writing credits', 'writing credits')
WHERE ID_ROW IN (41044) AND LOCATE(BINARY 'Writing credits', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'featuring Raoul Coutard in the Camera department', 'with Raoul Coutard as cinematographer')
WHERE ID_ROW IN (41069) AND LOCATE(BINARY 'featuring Raoul Coutard in the Camera department', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'the Camera who', 'the cinematographers who')
WHERE ID_ROW IN (41177, 41179) AND LOCATE(BINARY 'the Camera who', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'French Camera', 'French cinematographers')
WHERE ID_ROW IN (41476) AND LOCATE(BINARY 'French Camera', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'the Camera of', 'the cinematographer of')
WHERE ID_ROW IN (42530) AND LOCATE(BINARY 'the Camera of', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'known for Directing', 'known for directing')
WHERE ID_ROW IN (42358) AND LOCATE(BINARY 'known for Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'a female Directing', 'a female director')
WHERE ID_ROW IN (43291) AND LOCATE(BINARY 'a female Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'actor and Directing', 'actor and director')
WHERE ID_ROW IN (43319, 46460, 46637, 46832) AND LOCATE(BINARY 'actor and Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'a single Directing', 'a single director')
WHERE ID_ROW IN (43321) AND LOCATE(BINARY 'a single Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'Directing', 'directors')
WHERE ID_ROW IN (41026, 41121, 41263, 41275, 41285, 42160, 42242, 42244, 42246, 42477, 42512, 42706, 43397, 46483, 46488, 46534, 46664, 46698, 46845, 46865, 46879) AND LOCATE(BINARY 'Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'membres du département Camera ayant', 'directeurs de la photographie ayant')
WHERE ID_ROW IN (43724) AND LOCATE(BINARY 'membres du département Camera ayant', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'le Camera Darius', 'le directeur de la photographie Darius')
WHERE ID_ROW IN (44020) AND LOCATE(BINARY 'le Camera Darius', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'les Camera français', 'les directeurs de la photographie français')
WHERE ID_ROW IN (44022) AND LOCATE(BINARY 'les Camera français', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'la personne chargée de Camera pour le film', 'le directeur de la photographie du film')
WHERE ID_ROW IN (45072) AND LOCATE(BINARY 'la personne chargée de Camera pour le film', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'Directing', 'réalisateurs')
WHERE ID_ROW IN (43670, 43794, 43809, 43831, 44705, 44788, 44790, 45019, 45054, 45237, 45581, 45652, 45936, 45981, 45991) AND LOCATE(BINARY 'Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'personnalités du département Directing nées', 'réalisateurs nés')
WHERE ID_ROW IN (44792) AND LOCATE(BINARY 'personnalités du département Directing nées', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'les personnalités les plus populaires dans le domaine Directing', 'les réalisateurs les plus populaires')
WHERE ID_ROW IN (44900) AND LOCATE(BINARY 'les personnalités les plus populaires dans le domaine Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'ayant une Directing', 'ayant une réalisatrice')
WHERE ID_ROW IN (45828) AND LOCATE(BINARY 'ayant une Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'un Directing', 'un réalisateur')
WHERE ID_ROW IN (45858) AND LOCATE(BINARY 'un Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'd''un même Directing', 'd''un même réalisateur')
WHERE ID_ROW IN (45860) AND LOCATE(BINARY 'd''un même Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = REPLACE(ANSWER, 'en tant que Directing', 'en tant que réalisateurs')
WHERE ID_ROW IN (46336) AND LOCATE(BINARY 'en tant que Directing', ANSWER) > 0;
SET @done = @done + ROW_COUNT();
SELECT @done AS CORRECTED_EXPECTED_74;
SELECT ID_ROW, DELETED, UI_LANGUAGE, ANSWER FROM T_WC_T2S_CACHE
WHERE ID_ROW IN (34935, 35418, 36956, 39181, 40021, 40023, 40025, 40263, 40265, 40267, 40515, 40760, 40762, 41026, 41044, 41069, 41121, 41177, 41179, 41263, 41275, 41285, 41476, 42160, 42219, 42242, 42244, 42246, 42358, 42477, 42512, 42530, 42706, 43291, 43319, 43321, 43397, 43670, 43724, 43794, 43809, 43831, 44020, 44022, 44705, 44764, 44788, 44790, 44792, 44900, 45019, 45054, 45072, 45237, 45581, 45652, 45828, 45858, 45860, 45936, 45981, 45991, 46336, 46460, 46483, 46488, 46534, 46637, 46664, 46698, 46832, 46845, 46865, 46879)
ORDER BY ID_ROW;
SELECT ID_ROW, ANSWER AS STILL_PRINTS_A_DEPARTMENT_EXPECTED_NONE FROM T_WC_T2S_CACHE
WHERE COALESCE(DELETED, 0) = 0 AND API_VERSION = '001.001.021'
  AND ANSWER REGEXP BINARY '(^|[^A-Za-z])(Directing|Writing|Editing|Camera)([^A-Za-z]|$)';
