-- Strip ticket labels (-234, -296) from six column comments of
-- T_WC_T2S_EVALUATION_EXECUTION, so T2S-tables.sql can enter the public
-- t2s-front repository, which carries no ticket identifier.
-- Metadata only: type, default and nullability are copied from the 2026-12-06 dump.
-- ALGORITHM=INSTANT makes MariaDB refuse rather than copy the table; if it
-- answers "not supported", use ALGORITHM=NOCOPY, never drop the clause.
ALTER TABLE T_WC_T2S_EVALUATION_EXECUTION
  MODIFY COLUMN `RESULT_ENTITY_MODEL` varchar(50) DEFAULT NULL COMMENT 'Modele de la tache result_entity pour ce passage. NULL = ligne ecrite avant que la colonne existe, pas gpt-4o.',
  MODIFY COLUMN `ANSWER_SINGLE_VALUE_MODEL` varchar(50) DEFAULT NULL COMMENT 'Modele de la tache answer_single_value pour ce passage. NULL = ligne ecrite avant que la colonne existe, pas gpt-4o.',
  MODIFY COLUMN `LLM_PROMPT_TOKENS` int(11) DEFAULT NULL COMMENT 'Jetons d entree de la requete, toutes taches, cache compris. NULL = non mesure.',
  MODIFY COLUMN `LLM_CACHED_TOKENS` int(11) DEFAULT NULL COMMENT 'Part de LLM_PROMPT_TOKENS lue en cache. NULL = non mesure.',
  MODIFY COLUMN `LLM_COMPLETION_TOKENS` int(11) DEFAULT NULL COMMENT 'Jetons de sortie de la requete, toutes taches, raisonnement compris. NULL = non mesure.',
  MODIFY COLUMN `LLM_REASONING_TOKENS` int(11) DEFAULT NULL COMMENT 'Part de LLM_COMPLETION_TOKENS consacree au raisonnement, facturee au prix de sortie. NULL = non mesure.',
  ALGORITHM=INSTANT;

-- Check: must return 0
SELECT COUNT(*) AS T2S_COMMENTS_WITH_TICKET_LABEL
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME LIKE 'T\_WC\_T2S\_%'
  AND COLUMN_COMMENT REGEXP '[(]-[0-9]{3}[)]';
