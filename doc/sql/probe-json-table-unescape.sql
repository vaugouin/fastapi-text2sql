-- Does JSON_TABLE decode JSON string escapes on this server, and which alternative does?
-- Read-only probe for tools/feedback-collector.sh (2026-12-19: on pv7, MariaDB 11.2.3, a comment
-- holding "Result" reached the hub as \"Result\"). The JSON is built from hex so no backslash
-- sequence sits in this file's SQL text.
SET @j = CONVERT(UNHEX('5b7b2263223a2261205c22526573756c745c2220625c6e6c696e6532205c5c20656e64205c753030653920f09f918e222c226e223a6e756c6c2c2269223a377d5d') USING utf8mb4);
SELECT VERSION() AS version, @j AS json_text;
SELECT HEX(t.c_plain) AS plain, HEX(JSON_UNQUOTE(t.c_raw)) AS unquote_of_format_json, t.c_raw AS format_json_raw,
       t.n_raw AS null_as_format_json, t.n_raw IS NULL AS null_is_sql_null, t.i,
       HEX(JSON_VALUE(@j, '$[0].c')) AS json_value, HEX(JSON_UNQUOTE(JSON_EXTRACT(@j, '$[0].c'))) AS unquote_extract
FROM JSON_TABLE(@j, '$[*]' COLUMNS (
  c_plain MEDIUMTEXT PATH '$.c',
  c_raw   MEDIUMTEXT FORMAT JSON PATH '$.c',
  n_raw   MEDIUMTEXT FORMAT JSON PATH '$.n',
  i INT PATH '$.i')) t;
