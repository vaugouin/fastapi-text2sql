-- FASTAPI-TEXT2SQL-429: raw cache rows stored under a hash that is not the hash of their own
-- question. Before the fix, the API wrote a row under the question_hashed the client sent, so
-- question Y sent with the hash of question X sat under X's hash and was served to whoever
-- paginated X. Read-only.
--
-- Only raw rows count: an anonymized row (IS_ANONYMIZED = 1) carries the hash of the ORIGINAL
-- question on purpose, beside its anonymized text, so it never matches its own QUESTION.
-- SHA2 hashes the utf8mb4 bytes, the same bytes Python hashes (question.encode('utf-8')).

-- 1. How many, by API version, deleted or not.
SELECT API_VERSION,
       COALESCE(DELETED, 0) AS DELETED,
       COUNT(*) AS RAW_ROWS,
       SUM(QUESTION_HASHED <> SHA2(CONVERT(QUESTION USING utf8mb4), 256)) AS MISMATCHED
FROM T_WC_T2S_CACHE
WHERE (IS_ANONYMIZED = 0 OR IS_ANONYMIZED IS NULL)
  AND QUESTION IS NOT NULL
  AND QUESTION_HASHED IS NOT NULL
GROUP BY API_VERSION, COALESCE(DELETED, 0)
ORDER BY API_VERSION, 2;

-- 2. The mismatched rows that are still live, with the question their hash belongs to when
-- another raw row holds it (NULL: the hash matches no stored question).
SELECT c.ID_ROW, c.API_VERSION, c.UI_LANGUAGE, c.TIM_UPDATED,
       LEFT(c.QUESTION, 120) AS QUESTION,
       (SELECT LEFT(o.QUESTION, 120)
          FROM T_WC_T2S_CACHE o
         WHERE (o.IS_ANONYMIZED = 0 OR o.IS_ANONYMIZED IS NULL)
           AND o.QUESTION IS NOT NULL
           AND SHA2(CONVERT(o.QUESTION USING utf8mb4), 256) = c.QUESTION_HASHED
         LIMIT 1) AS HASH_BELONGS_TO
FROM T_WC_T2S_CACHE c
WHERE (c.IS_ANONYMIZED = 0 OR c.IS_ANONYMIZED IS NULL)
  AND (c.DELETED IS NULL OR c.DELETED = 0)
  AND c.QUESTION IS NOT NULL
  AND c.QUESTION_HASHED IS NOT NULL
  AND c.QUESTION_HASHED <> SHA2(CONVERT(c.QUESTION USING utf8mb4), 256)
ORDER BY c.TIM_UPDATED DESC
LIMIT 200;
