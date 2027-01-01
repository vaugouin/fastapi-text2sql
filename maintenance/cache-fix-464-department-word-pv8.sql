-- FASTAPI-TEXT2SQL-464, ovh-pv8 ONLY (the row ids are those of the demo, never run it on pv7): put the
-- trade back in 68 cached answers that print the stored department ("the Camera professional").
-- Why by hand: no refresh replaces the demo's cache, and the hourly copy from pv7 compares the SQL, not
-- the sentence, so a corrected sentence never travels. Approved by Philippe, 2027-01-01.
-- 15 sentences are those already corrected on pv7, the other 53 are the demo's own wording.
-- WRITES: ANSWER on 68 rows, each guarded by its id AND its full old sentence. Safe to run twice.
-- Undo: the old sentence is in each WHERE. Run under the API account (t2s_api) of the demo.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SET @done = 0;
START TRANSACTION;
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the directors who starred in more than one of their own films.'
WHERE ID_ROW = 34849 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the people who worked in Directing and starred in more than one of their own films.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the directors who have won Palme d''Or twice.'
WHERE ID_ROW = 34923 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the people known for Directing who have won Palme d''Or twice.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are directors credited on just one film that earned an IMDb rating of at least 7.'
WHERE ID_ROW = 34953 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people in Directing credited on just one film that earned an IMDb rating of at least 7.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the directors with the most movies in The Criterion Collection, along with each person''s movie count.'
WHERE ID_ROW = 35115 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the Directing directors with the most movies in The Criterion Collection, along with each person''s movie count.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the movies with a writing credit for Terry Southern.'
WHERE ID_ROW = 35133 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the movies with a Writing credit for Terry Southern.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here’s the profile for Darius Khondji, cinematographer.'
WHERE ID_ROW = 35154 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here’s the profile for Darius Khondji, described as working in Camera.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are movies with Raoul Coutard as cinematographer.'
WHERE ID_ROW = 35156 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are movies where Raoul Coutard worked in Camera.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are directors born in Japan.'
WHERE ID_ROW = 35209 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people born in Japan known for Directing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here’s the cinematographer who worked on the most films that won the Academy Award for Best Picture.'
WHERE ID_ROW = 35265 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here’s the Camera professional who worked on the most films that won the Academy Award for Best Picture.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here’s the cinematographer who worked on the most films that won the Academy Award for Best Picture.'
WHERE ID_ROW = 35267 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here’s the Camera professional who worked on the most films that won the Academy Award for Best Picture.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the 10 directors with the most films in The Criterion Collection.'
WHERE ID_ROW = 35336 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the 10 people in Directing with the most films in The Criterion Collection.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the cinematographers credited on Le Mépris.'
WHERE ID_ROW = 35338 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the people credited for Camera on Le Mépris.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the directors with the most movies in Sight & Sound 2022, ranked by film count.'
WHERE ID_ROW = 35351 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the Directing contributors with the most movies in Sight & Sound 2022, ranked by film count.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the directors with the most movies in The Criterion Collection, along with each person’s movie count.'
WHERE ID_ROW = 35363 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the Directing with the most movies in The Criterion Collection, along with each person’s movie count.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are French movie directors ranked by the combined box-office revenue of the movies they directed.'
WHERE ID_ROW = 35373 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are French movie Directing ranked by the combined box-office revenue of the movies they directed.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here’s Steve McQueen, if they’re known for directing.'
WHERE ID_ROW = 35545 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here’s Steve McQueen, if they’re known for Directing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are movies with Darius Khondji as cinematographer.'
WHERE ID_ROW = 35561 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are movies where Darius Khondji worked in Camera.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are cinematographers born in France.'
WHERE ID_ROW = 35563 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people born in France known for Camera.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here’s the profile for Oscar Wilde, writer.'
WHERE ID_ROW = 35635 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here’s the profile for Oscar Wilde, described as Writing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are directors born in Japan.'
WHERE ID_ROW = 36223 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people born in Japan who are known for Directing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are directors or writers whose deaths are associated with suicide.'
WHERE ID_ROW = 36281 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people known for Directing or Writing whose deaths are associated with suicide.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are directors who died in 2025.'
WHERE ID_ROW = 36304 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people known for Directing who died in 2025.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are directors who were born in the nineteenth century.'
WHERE ID_ROW = 36306 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people known for Directing who were born in the nineteenth century.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are directors who were born before the 20th century.'
WHERE ID_ROW = 36308 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people known for Directing who were born before the 20th century.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are people known for directing.'
WHERE ID_ROW = 36405 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people known for Directing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are movie directors born in the 1950s.'
WHERE ID_ROW = 36520 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people in movie Directing born in the 1950s.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are directors who died in 2010.'
WHERE ID_ROW = 36558 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are people known for Directing who died in 2010.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here’s the cinematographer of Taxi Driver with Robert De Niro.'
WHERE ID_ROW = 36576 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here’s the Camera for Taxi Driver with Robert De Niro.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the 20 directors credited on the most feature films.'
WHERE ID_ROW = 36731 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the 20 people in Directing credited on the most feature films.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here’s the gender breakdown of the directors credited on films in Sight & Sound 2022.'
WHERE ID_ROW = 37071 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here’s the gender breakdown of the Directing credited on films in Sight & Sound 2022.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the most common recorded countries of birth among the directors of films that won Palme d''Or.'
WHERE ID_ROW = 37099 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the most common recorded countries of birth among Directing crew members on films that won Palme d''Or.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the available countries. I couldn’t narrow them to the birth countries of the directors of Palme d''Or winners.'
WHERE ID_ROW = 37139 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the available countries. I couldn’t narrow them to the birth countries of Directing Palme d''Or winners.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs ayant le plus de films dans la The Criterion Collection, avec le nombre de films pour chaque personne.'
WHERE ID_ROW = 37312 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Directing ayant le plus de films dans la The Criterion Collection, avec le nombre de films pour chaque personne.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les films dont Raoul Coutard est le directeur de la photographie.'
WHERE ID_ROW = 37354 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les films auxquels Raoul Coutard a contribué dans le département Camera.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs nés au Japon.'
WHERE ID_ROW = 37408 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Directing nés au Japon.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les directeurs de la photographie classés selon le nombre de films lauréats de l’Oscar du meilleur film auxquels ils ont travaillé.'
WHERE ID_ROW = 37462 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Camera classés selon le nombre de films lauréats de l’Oscar du meilleur film auxquels ils ont travaillé.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les 10 réalisateurs ayant participé au plus grand nombre de films de la The Criterion Collection.'
WHERE ID_ROW = 37533 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les 10 Directing ayant participé au plus grand nombre de films de la The Criterion Collection.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs ayant le plus de films dans la liste Sight & Sound 2022, classés par nombre de films.'
WHERE ID_ROW = 37546 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Directing ayant le plus de films dans la liste Sight & Sound 2022, classés par nombre de films.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs ayant le plus de films dans la The Criterion Collection, avec le nombre de films pour chacun.'
WHERE ID_ROW = 37558 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les personnes du département Directing ayant le plus de films dans la The Criterion Collection, avec le nombre de films pour chacune.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs nés en France, classés selon les revenus cumulés de leurs films.'
WHERE ID_ROW = 37568 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Directing nés en France, classés selon les revenus cumulés de leurs films.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les films dont Darius Khondji est le directeur de la photographie.'
WHERE ID_ROW = 37756 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les films auxquels Darius Khondji a participé au département Camera.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les directeurs de la photographie nés en France.'
WHERE ID_ROW = 37758 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les personnes du département Camera nées en France.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs nés au Japon.'
WHERE ID_ROW = 38424 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les personnes nées au Japon exerçant dans le domaine Directing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs ou scénaristes qui se sont suicidés.'
WHERE ID_ROW = 38483 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les personnes associées à Directing ou Writing qui se sont suicide.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs décédés en 2025.'
WHERE ID_ROW = 38504 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les personnes du cinéma spécialisées en Directing décédées en 2025.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs de films nés au XIXe siècle.'
WHERE ID_ROW = 38506 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Directing de films nés au XIXe siècle.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs nés avant le XXe siècle.'
WHERE ID_ROW = 38508 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Directing nés avant le XXe siècle.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les personnes connues comme réalisateurs.'
WHERE ID_ROW = 38599 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les personnes connues pour leur travail dans Directing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs de films nés dans les années 50.'
WHERE ID_ROW = 38717 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Directing de films nés dans les années 50.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs décédés en 2010.'
WHERE ID_ROW = 38755 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les personnes du domaine Directing décédées en 2010.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici le directeur de la photographie du film Taxi Driver avec Robert De Niro.'
WHERE ID_ROW = 38772 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les personnes du département Camera pour le film Taxi Driver avec Robert De Niro.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs qui ont travaillé sur plus de trois films avec Tom Hanks.'
WHERE ID_ROW = 38819 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les personnes du département Directing qui ont travaillé sur plus de trois films avec Tom Hanks.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les 20 réalisateurs ayant participé au plus grand nombre de longs métrages.'
WHERE ID_ROW = 38932 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les 20 personnes de Directing ayant participé au plus grand nombre de longs métrages.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici la répartition entre femmes et hommes des réalisateurs ayant travaillé sur les films de la liste Sight & Sound 2022.'
WHERE ID_ROW = 39274 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici la répartition entre femmes et hommes des Directing ayant travaillé sur les films de la liste Sight & Sound 2022.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les pays de naissance les plus fréquents parmi les réalisateurs lauréats de la Palme d''Or.'
WHERE ID_ROW = 39303 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les pays de naissance les plus fréquents parmi les Directing lauréats de la Palme d''Or.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les pays disponibles, mais je ne peux pas les limiter aux pays de naissance des réalisateurs lauréats de la Palme d''Or.'
WHERE ID_ROW = 39343 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les pays disponibles, mais je ne peux pas les limiter aux pays de naissance des Directing lauréats de la Palme d''Or.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here’s the gender breakdown of the directors credited on films in Sight & Sound 2022.'
WHERE ID_ROW = 39429 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here’s the gender breakdown of the Directing credited on films in Sight & Sound 2022.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the 1975 movies with a woman as director.'
WHERE ID_ROW = 39684 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the 1975 movies with a woman credited in Directing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs ou scénaristes morts par suicide.'
WHERE ID_ROW = 43332 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Directing ou Writing morts par suicide.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here are the cinematographers who worked on the most Academy Award for Best Picture winning films.'
WHERE ID_ROW = 43403 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here are the Camera who worked on the most Academy Award for Best Picture winning films.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les films de 1975 ayant une réalisatrice.'
WHERE ID_ROW = 43784 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les films de 1975 ayant une Directing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs qui ont remporté au moins deux fois la Palme d''Or.'
WHERE ID_ROW = 43932 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Directing qui ont remporté au moins deux fois la Palme d''Or.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les films remarquables réalisés par des réalisateurs qui n''ont signé qu''un seul film.'
WHERE ID_ROW = 43942 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les films remarquables réalisés par des Directing qui n''ont signé qu''un seul film.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les personnes qui ont travaillé avec Agnès Varda et Stanley Kubrick sur leurs films en tant que réalisateurs.'
WHERE ID_ROW = 44272 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les personnes qui ont travaillé avec Agnès Varda et Stanley Kubrick sur leurs films en tant que Directing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Here’s the actor and director who have worked together on the most notable feature films.'
WHERE ID_ROW = 44394 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Here’s the actor and Directing who have worked together on the most notable feature films.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici le groupe réunissant un acteur et un réalisateur ayant le plus collaboré au cinéma.'
WHERE ID_ROW = 44475 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici le groupe réunissant un acteur et un Directing ayant le plus collaboré au cinéma.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les acteurs qui ont joué dans tous les films notables d''un même réalisateur.'
WHERE ID_ROW = 44477 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les acteurs qui ont joué dans tous les films notables d''un même Directing.';
SET @done = @done + ROW_COUNT();
UPDATE T_WC_T2S_CACHE SET ANSWER = 'Voici les réalisateurs qui ont joué dans plusieurs de leurs propres films.'
WHERE ID_ROW = 44481 AND API_VERSION = '001.001.021' AND BINARY ANSWER = 'Voici les Directing qui ont joué dans plusieurs de leurs propres films.';
SET @done = @done + ROW_COUNT();
COMMIT;
SELECT @done AS CORRECTED_EXPECTED_68;
SELECT ID_ROW, UI_LANGUAGE, ANSWER FROM T_WC_T2S_CACHE WHERE ID_ROW IN (34849, 34923, 34953, 35115, 35133, 35154, 35156, 35209, 35265, 35267, 35336, 35338, 35351, 35363, 35373, 35545, 35561, 35563, 35635, 36223, 36281, 36304, 36306, 36308, 36405, 36520, 36558, 36576, 36731, 37071, 37099, 37139, 37312, 37354, 37408, 37462, 37533, 37546, 37558, 37568, 37756, 37758, 38424, 38483, 38504, 38506, 38508, 38599, 38717, 38755, 38772, 38819, 38932, 39274, 39303, 39343, 39429, 39684, 43332, 43403, 43784, 43932, 43942, 44272, 44394, 44475, 44477, 44481) ORDER BY ID_ROW;
SELECT COUNT(*) AS STILL_WRONG_EXPECTED_0 FROM T_WC_T2S_CACHE
WHERE COALESCE(DELETED, 0) = 0 AND API_VERSION = '001.001.021'
  AND ANSWER REGEXP BINARY '(^|[^A-Za-z])(Directing|Writing|Editing|Camera)([^A-Za-z]|$)';
