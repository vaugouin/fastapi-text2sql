-- Column comments without ticket identifiers
--
-- Twelve column comments of three T2S tables cite a ticket identifier. The structure export
-- (T2S-tables.sql) is copied into every repository, including a public one where ticket
-- identifiers must not appear, and an export is never edited by hand. The comments are
-- therefore rewritten in the database: same meaning, identifier removed.
--
-- Each MODIFY repeats the full definition of its column (type, default, generated expression):
-- only the comment changes, so no data is rewritten. To run by the database owner (DDL), then
-- re-export the structure.

SELECT TABLE_NAME, COLUMN_NAME, COLUMN_COMMENT
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE()
  AND COLUMN_COMMENT REGEXP '[A-Z0-9]+-[A-Z0-9]*-?[0-9]{3}'
ORDER BY TABLE_NAME, ORDINAL_POSITION;

ALTER TABLE `T_WC_T2S_EVALUATION`
  MODIFY `ASSERTIONS_RESULT_SHAPE` mediumtext DEFAULT NULL COMMENT 'Assertion sur l indice de rendu (result_kind / representation / unit), hors score, lue par check-result-shape.py',
  MODIFY `INPUT_KIND` varchar(10) DEFAULT NULL COMMENT 'image = la question part de INPUT_IMAGE_PATH ; NULL = question texte',
  MODIFY `INPUT_IMAGE_PATH` varchar(255) DEFAULT NULL COMMENT 'Chemin de l image relatif a la racine des fixtures de l evaluateur (vision/<fichier>), jamais un image_ref de l API',
  MODIFY `ASSERTIONS_VISION_IDENTIFICATION` mediumtext DEFAULT NULL COMMENT 'Identification attendue (JSON type, id, title, original_title, year), notee hors ASSERTIONS_TOTAL_SCORE';

ALTER TABLE `T_WC_T2S_EVALUATION_EXECUTION`
  MODIFY `VISION_MODEL` varchar(50) DEFAULT NULL COMMENT 'Modele de vision du passage. NULL = evaluation texte ou ligne anterieure a la colonne.',
  MODIFY `CACHE_PASS` tinyint(1) DEFAULT NULL COMMENT '1 = reponse servie par le cache apres un appel de chauffe (--cache-pass). NULL ou 0 = passage normal.',
  MODIFY `FLEX_PROCESSING` tinyint(1) DEFAULT NULL COMMENT 'Campagne lancee en OpenAI Flex processing. 1 = Flex ; NULL ou 0 = tarif standard.',
  MODIFY `FLEX_FALLBACK_COUNT` smallint(6) DEFAULT NULL COMMENT 'Appels LLM de la requete passes au tarif standard apres echec des essais Flex. NULL = pas de Flex.',
  MODIFY `VISION_IDENTIFICATION_PROCESSING_TIME` double DEFAULT NULL COMMENT 'Temps de la tache de vision, en secondes',
  MODIFY `ASSERTIONS_VISION_IDENTIFICATION_SCORE` double DEFAULT NULL COMMENT '1/0 sur ASSERTIONS_VISION_IDENTIFICATION, hors ASSERTIONS_TOTAL_SCORE. NULL = pas d assertion de vision.';

ALTER TABLE `T_WC_T2S_FEEDBACK`
  MODIFY `QUESTION_HTML` varchar(2000) GENERATED ALWAYS AS (replace(replace(replace(replace(replace(replace(left(`QUESTION`,300),'&','&amp;'),'#','&#035;'),'{','&#123;'),'<','&lt;'),'>','&gt;'),'"','&quot;')) VIRTUAL COMMENT 'Escaped start of QUESTION for the back-office list',
  MODIFY `COMMENT_HTML` varchar(2000) GENERATED ALWAYS AS (replace(replace(replace(replace(replace(replace(left(`COMMENT`,300),'&','&amp;'),'#','&#035;'),'{','&#123;'),'<','&lt;'),'>','&gt;'),'"','&quot;')) VIRTUAL COMMENT 'Escaped start of COMMENT for the back-office list';

-- Expected after the migration: no row.
SELECT TABLE_NAME, COLUMN_NAME, COLUMN_COMMENT
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE()
  AND COLUMN_COMMENT REGEXP '[A-Z0-9]+-[A-Z0-9]*-?[0-9]{3}'
ORDER BY TABLE_NAME, ORDINAL_POSITION;
