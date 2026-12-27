-- Retire 8 older cached answers (2026-12-21) to five of the 100 judge questions: most seasons for an
-- American series, biggest budget, John Wayne's last film, Dwayne Johnson's first film, longest series
-- outside soaps. The rows written on 2026-12-26 for the same questions gave wrong answers and were
-- retired; these would be served in their place, with the same approach in their SQL.
-- WRITES: DELETED = 1 on 8 rows of T_WC_T2S_CACHE. Undo: set DELETED = 0 on the same ids.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
UPDATE T_WC_T2S_CACHE
SET DELETED = 1
WHERE ID_ROW IN (43416, 43429, 43442, 43443, 43444, 43445, 46004, 46005)
  AND DAT_CREAT = '2026-12-21' AND COALESCE(DELETED, 0) = 0;
SELECT ROW_COUNT() AS RETIRED_EXPECTED_8;
SELECT ID_ROW, DELETED, TIM_UPDATED, LEFT(QUESTION, 90) AS QUESTION
FROM T_WC_T2S_CACHE
WHERE ID_ROW IN (43416, 43429, 43442, 43443, 43444, 43445, 46004, 46005)
ORDER BY ID_ROW;
