-- Read-only check for GET /wikidata/{qid}: which entities reach the V1 fallback, and why
-- six technical formats return an empty block.
-- The endpoint reads the statement store (T_WC_WIKIDATA_STATEMENT) first; an item absent
-- from it falls back to the V1 view V_WIKIDATA_ITEM_PROPERTY; absent from both, the block
-- is empty. Nothing is written.

-- 1. The six technical formats that returned source "none": rows in each store.
SELECT t.ID_TECHNICAL, t.ID_WIKIDATA, t.TECHNICAL_NAME,
       (SELECT COUNT(*) FROM T_WC_WIKIDATA_STATEMENT s WHERE s.ID_WIKIDATA = t.ID_WIKIDATA) AS V2_ROWS,
       (SELECT COUNT(*) FROM T_WC_WIKIDATA_STATEMENT s WHERE s.ID_WIKIDATA = t.ID_WIKIDATA AND s.DELETED = 0) AS V2_LIVE,
       (SELECT COUNT(*) FROM V_WIKIDATA_ITEM_PROPERTY v WHERE v.ID_WIKIDATA = t.ID_WIKIDATA) AS V1_ROWS
FROM T_WC_T2S_TECHNICAL t
WHERE t.ID_TECHNICAL IN (2, 7, 8, 9, 11, 13)
ORDER BY t.ID_TECHNICAL;

-- 2. Technical formats and movements by store: how many pages use each path.
SELECT 'technical' AS KIND,
       SUM(x.V2_LIVE > 0) AS IN_V2, SUM(x.V2_LIVE = 0 AND x.V1_ROWS > 0) AS V1_ONLY,
       SUM(x.V2_LIVE = 0 AND x.V1_ROWS = 0) AS NEITHER, COUNT(*) AS TOTAL
FROM (SELECT t.ID_WIKIDATA,
             (SELECT COUNT(*) FROM T_WC_WIKIDATA_STATEMENT s WHERE s.ID_WIKIDATA = t.ID_WIKIDATA AND s.DELETED = 0) AS V2_LIVE,
             (SELECT COUNT(*) FROM V_WIKIDATA_ITEM_PROPERTY v WHERE v.ID_WIKIDATA = t.ID_WIKIDATA) AS V1_ROWS
      FROM T_WC_T2S_TECHNICAL t WHERE t.ID_WIKIDATA LIKE 'Q%') x
UNION ALL
SELECT 'movement',
       SUM(x.V2_LIVE > 0), SUM(x.V2_LIVE = 0 AND x.V1_ROWS > 0),
       SUM(x.V2_LIVE = 0 AND x.V1_ROWS = 0), COUNT(*)
FROM (SELECT m.ID_WIKIDATA,
             (SELECT COUNT(*) FROM T_WC_WIKIDATA_STATEMENT s WHERE s.ID_WIKIDATA = m.ID_WIKIDATA AND s.DELETED = 0) AS V2_LIVE,
             (SELECT COUNT(*) FROM V_WIKIDATA_ITEM_PROPERTY v WHERE v.ID_WIKIDATA = m.ID_WIKIDATA) AS V1_ROWS
      FROM T_WC_T2S_MOVEMENT m WHERE m.ID_WIKIDATA LIKE 'Q%') x;

-- 3. Ten items that only the V1 view knows, to call the endpoint on its fallback path.
SELECT v.ID_WIKIDATA, COUNT(*) AS V1_ROWS
FROM V_WIKIDATA_ITEM_PROPERTY v
WHERE NOT EXISTS (SELECT 1 FROM T_WC_WIKIDATA_STATEMENT s WHERE s.ID_WIKIDATA = v.ID_WIKIDATA AND s.DELETED = 0)
GROUP BY v.ID_WIKIDATA
ORDER BY V1_ROWS DESC
LIMIT 10;
