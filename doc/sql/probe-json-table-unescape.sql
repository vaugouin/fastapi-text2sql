-- Does JSON_TABLE decode JSON string escapes on this server, and which alternative does?
-- Read-only probe for tools/feedback-collector.sh (2026-12-19: on pv7, MariaDB 11.2.3, a comment
-- holding "Result" reached the hub with its JSON escapes kept). FORMAT JSON columns are refused
-- by 11.2 (error 1064). The JSON is built from hex so no backslash sequence sits in the SQL text.
-- Expected hex of the decoded string: 61 20 22 52 65 73 75 6C 74 22 20 62 0A 6C 69 6E 65 32 20 5C 20 65 6E 64 20 C3 A9 20 F0 9F 91 8E
SET @j = CONVERT(UNHEX('5b7b2263223a2261205c22526573756c745c2220625c6e6c696e6532205c5c20656e64205c753030653920f09f918e222c226e223a6e756c6c2c2273223a226e756c6c222c2269223a377d5d') USING utf8mb4);
SELECT VERSION() AS version, @j AS json_text;
SELECT t.k,
       HEX(t.c_plain) AS json_table_plain,
       HEX(JSON_VALUE(@j, CONCAT('$[', t.k - 1, '].c'))) AS json_value,
       HEX(JSON_UNQUOTE(JSON_EXTRACT(@j, CONCAT('$[', t.k - 1, '].c')))) AS unquote_extract,
       JSON_VALUE(@j, CONCAT('$[', t.k - 1, '].n')) IS NULL AS json_null_value_is_null,
       JSON_EXTRACT(@j, CONCAT('$[', t.k - 1, '].n')) AS json_null_extract,
       JSON_VALUE(@j, CONCAT('$[', t.k - 1, '].s')) AS string_null_value,
       t.i
FROM JSON_TABLE(@j, '$[*]' COLUMNS (k FOR ORDINALITY, c_plain MEDIUMTEXT PATH '$.c', i INT PATH '$.i')) t;
