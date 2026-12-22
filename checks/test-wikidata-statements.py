#!/usr/bin/env python3
"""Offline checks for GET /wikidata/{qid} (wikidata_statements.py), with a fake cursor.

    uv run --no-project checks/test-wikidata-statements.py

No database: the cursor answers each query from fixtures, keyed on the table the query reads.
What is checked is what a visitor sees through the front that draws the block:
- identifiers validated, exclusion list parsed
- instance_of: the class and its label, the V1 item cache as last resort
- V2: grouping by consecutive property, empty values dropped but still dated, qualifiers
  attached, items resolved to a read-model page (person before movie before series) or to a
  Wikidata label, a quantity amount served as stored, units resolved
- V1 fallback when the entity has no V2 statement, and "none" when it has nothing
- a server without the statement tables: an empty block, any other database error raised
- the route in main.py validates the QID and runs off the event loop
"""
import datetime
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import wikidata_statements as ws  # noqa: E402

checks = 0


def ok(condition, label):
    global checks
    assert condition, label
    checks += 1


class FakeCursor:
    """Answers a query from the first fixture whose key is found in its text."""

    def __init__(self, fixtures):
        self.fixtures = fixtures
        self.rows = []
        self.log = []

    def execute(self, sql, params=()):
        flat = " ".join(sql.split())
        self.log.append((flat, tuple(params)))
        self.rows = []
        for key, answer in self.fixtures:
            if key in flat:
                self.rows = list(answer(flat, tuple(params)) if callable(answer) else answer)
                return

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


def by_qid(table):
    """A fixture answer that keeps the rows whose ID_WIKIDATA is among the parameters."""
    return lambda sql, params: [dict(row) for row in table if row["ID_WIKIDATA"] in params]


# ---------------------------------------------------------------- small helpers
ok(ws.is_qid("Q42") and not ws.is_qid("q42") and not ws.is_qid("Q42 OR 1=1") and not ws.is_qid(""), "is_qid")
ok(ws.parse_excluded_properties(" p915, P840 ,x, P840,") == ["P915", "P840"], "exclusion list")
ok(ws.parse_excluded_properties(None) == [], "no exclusion")
ok(ws._amount(Decimal("1895.000")) == "1895.000" and ws._amount(None) == "", "amount as stored")
ok(ws._stamp(datetime.datetime(2026, 11, 2, 3, 4, 5)) == "2026-11-02 03:04:05", "stamp format")

# ---------------------------------------------------------------- V2
T1 = datetime.datetime(2026, 10, 1, 8, 0, 0)
T2 = datetime.datetime(2026, 11, 20, 9, 30, 0)
T0 = datetime.datetime(2026, 9, 1, 0, 0, 0)


def stmt(sid, pid, label, kind, stamp=T1, **values):
    row = {"ID_STATEMENT": sid, "ID_PROPERTY": pid, "VALUE_TYPE": kind, "TIM_UPDATED": stamp,
           "PROPERTY_LABEL": label, "PROPERTY_FORMATTER_URL": None}
    for key in ("V_ITEM_ID", "V_STRING", "V_EXTERNAL_ID", "V_EXTERNAL_FORMATTER_URL", "V_MEDIA_FILE_NAME",
                "V_MEDIA_PAGE_URL", "V_TIME_RAW", "V_TIME_YEAR", "V_TIME_MONTH", "V_TIME_DAY",
                "V_TIME_PRECISION", "V_QUANTITY_AMOUNT", "V_QUANTITY_UNIT", "V_QUANTITY_DISPLAY"):
        row[key] = None
    row.update(values)
    return row


STATEMENTS = [
    stmt(10, "P57", "director", "item", V_ITEM_ID="Q100"),
    stmt(11, "P57", "director", "item", V_ITEM_ID="Q101"),
    stmt(12, "P2047", "duration", "quantity", V_QUANTITY_AMOUNT=Decimal("117.000"), V_QUANTITY_UNIT="Q7727"),
    stmt(13, "P2047", "duration", "quantity", V_QUANTITY_AMOUNT=Decimal("1"), V_QUANTITY_UNIT="1"),
    stmt(14, "P577", "publication date", "time", stamp=T2, V_TIME_RAW="+1979-05-25T00:00:00Z", V_TIME_YEAR=1979,
         V_TIME_MONTH=5, V_TIME_DAY=25, V_TIME_PRECISION=11),
    stmt(15, "P1476", None, "string", V_STRING="Alien"),
    stmt(16, "P18", "image", "media", V_MEDIA_FILE_NAME="Alien poster.jpg", V_MEDIA_PAGE_URL=None),
    stmt(17, "P166", "award received", "item", stamp=T0, V_ITEM_ID=None),  # empty value: dropped, still dated
    stmt(18, "P345", "IMDb ID", "external_id", V_EXTERNAL_ID="tt0078748"),
    stmt(19, "P144", "based on", "item", V_ITEM_ID="Q300"),
]
STATEMENTS[8]["PROPERTY_FORMATTER_URL"] = "https://www.imdb.com/title/$1/"

QUALIFIERS = [
    {"ID_STATEMENT": 14, "ID_QUALIFIER_PROPERTY": "P291", "VALUE_TYPE": "item", "QUAL_PROPERTY_LABEL": "place of publication",
     "QV_ITEM_ID": "Q30"},
    {"ID_STATEMENT": 14, "ID_QUALIFIER_PROPERTY": "P999", "VALUE_TYPE": "string", "QUAL_PROPERTY_LABEL": None,
     "QV_STRING": ""},  # empty qualifier: dropped
    {"ID_STATEMENT": 10, "ID_QUALIFIER_PROPERTY": "P1545", "VALUE_TYPE": "string", "QUAL_PROPERTY_LABEL": None,
     "QV_STRING": "1"},
]

T2S_PERSON = [{"ID_WIKIDATA": "Q100", "ID": 578, "LABEL": "Ridley Scott"},
              {"ID_WIKIDATA": "Q300", "ID": 9, "LABEL": ""}]            # a page, but no name
T2S_MOVIE = [{"ID_WIKIDATA": "Q100", "ID": 1, "LABEL": "never reached: person wins"},
             {"ID_WIKIDATA": "Q101", "ID": 348, "LABEL": "Alien"}]
WD_ITEM = [{"ID_WIKIDATA": "Q30", "LBL": "États-Unis"}, {"ID_WIKIDATA": "Q7727", "LBL": "minute"},
           {"ID_WIKIDATA": "Q300", "LBL": "Le Vaisseau"}]

v2 = FakeCursor([
    ("st.ID_PROPERTY = 'P31'", [{"ID_ITEM": "Q11424"}]),
    ("FROM T_WC_WIKIDATA_ITEM WHERE ID_WIKIDATA = %s LIMIT 1", [{"LBL": None}]),
    ("FROM T_WC_WIKIDATA_ITEM_V1 WHERE ID_WIKIDATA = %s AND LANG = %s",
     lambda sql, params: [{"LABEL": "film"}] if params[1] == "fr" else []),
    ("SELECT 1 AS HAS_V2", [{"HAS_V2": 1}]),
    ("FROM T_WC_WIKIDATA_STATEMENT_QUALIFIER q", QUALIFIERS),
    ("FROM T_WC_WIKIDATA_STATEMENT s LEFT JOIN", STATEMENTS),
    ("FROM T_WC_T2S_PERSON", by_qid(T2S_PERSON)),
    ("FROM T_WC_T2S_MOVIE", by_qid(T2S_MOVIE)),
    ("FROM T_WC_T2S_SERIE", []),
    ("FROM T_WC_WIKIDATA_MOVIE", []),
    ("FROM T_WC_WIKIDATA_SERIE", []),
    ("FROM T_WC_WIKIDATA_PERSON", []),
    ("FROM T_WC_WIKIDATA_ITEM WHERE ID_WIKIDATA IN", by_qid(WD_ITEM)),
])
out = ws.fetch_statements(v2, "Q103569", "fr", ["P915"])

ok(out["source"] == "v2" and out["id_wikidata"] == "Q103569" and out["ui_language"] == "fr", "v2 envelope")
ok(out["instance_of"] == {"id": "Q11424", "label": "film"}, "class label from the V1 item cache")
ok([p["id"] for p in out["properties"]] == ["P57", "P2047", "P577", "P1476", "P18", "P345", "P144"], "property order, empty one gone")
ok(out["updated_min"] == "2026-09-01 00:00:00" and out["updated_max"] == "2026-11-20 09:30:00", "dates span the dropped statement")

props = {p["id"]: p for p in out["properties"]}
directors = props["P57"]["values"]
ok(directors[0]["label"] == "Ridley Scott" and directors[0]["entity"] == {"type": "person", "id": 578}, "person before movie")
ok(directors[1]["label"] == "Alien" and directors[1]["entity"] == {"type": "movie", "id": 348}, "movie page")
ok(directors[0]["qualifiers"] == [{"type": "string", "text": "1", "property": "P1545", "property_label": "P1545"}], "qualifier label falls back to its id")
durations = props["P2047"]["values"]
ok(durations[0]["amount"] == "117.000" and durations[0]["unit_label"] == "minute", "amount as stored, unit resolved")
ok(durations[1]["unit_id"] == "1" and durations[1]["unit_label"] == "", "unit 1 is no unit")
date = props["P577"]["values"][0]
ok((date["year"], date["month"], date["day"], date["precision"]) == (1979, 5, 25, 11), "time parts")
ok(len(date["qualifiers"]) == 1 and date["qualifiers"][0]["property_label"] == "place of publication"
   and date["qualifiers"][0]["id"] == "Q30" and date["qualifiers"][0]["entity"] is None
   and date["qualifiers"][0]["label"] == "États-Unis", "item qualifier kept with both labels, empty one dropped")
ok(props["P577"]["values"][0]["qualifiers"][0].get("property") == "P291", "qualifier property id")
ok(props["P1476"]["label"] == "P1476" and props["P1476"]["values"][0]["text"] == "Alien", "property label falls back to its id")
ok(props["P18"]["values"][0] == {"type": "media", "file_name": "Alien poster.jpg", "page_url": "", "qualifiers": []}, "media")
ok(props["P345"]["values"][0]["formatter_url"] == "https://www.imdb.com/title/$1/", "formatter from the property")
based = props["P144"]["values"][0]
ok(based["entity"] == {"type": "person", "id": 9} and based["label"] == "Le Vaisseau", "nameless page keeps its link, label from Wikidata")

main_query = next(sql for sql, _ in v2.log if "FROM T_WC_WIKIDATA_STATEMENT s LEFT JOIN" in sql)
ok("s.ID_PROPERTY NOT IN (%s)" in main_query and "<> 'deprecated'" in main_query, "exclusion and rank in the statement query")
label_query = next((sql, params) for sql, params in v2.log if "FROM T_WC_WIKIDATA_ITEM WHERE ID_WIKIDATA IN" in sql)
ok(label_query[1][0] == '$."fr"' and "Q100" not in label_query[1] and "Q300" in label_query[1], "labels asked only for what the read model did not name")
ok(not any("V_WIKIDATA_ITEM_PROPERTY" in sql for sql, _ in v2.log), "no V1 read for a V2 entity")

# English: the scalar label column, no JSON path
en = FakeCursor(list(v2.fixtures))
ws.fetch_statements(en, "Q103569", "en")
label_query = next((sql, params) for sql, params in en.log if "FROM T_WC_WIKIDATA_ITEM WHERE ID_WIKIDATA IN" in sql)
ok("JSON_EXTRACT" not in label_query[0] and all(p.startswith("Q") for p in label_query[1]), "English reads LABEL_EN")

# ---------------------------------------------------------------- V1 fallback
V1_ROWS = [
    {"ID_PROPERTY": "P136", "PROPERTY_LABEL": "genre", "ID_ITEM": "Q200", "ITEM_LABEL": "film noir", "TIM_UPDATED": T1},
    {"ID_PROPERTY": "P136", "PROPERTY_LABEL": "genre", "ID_ITEM": "Q201", "ITEM_LABEL": None, "TIM_UPDATED": T2},
    {"ID_PROPERTY": "P495", "PROPERTY_LABEL": None, "ID_ITEM": "Q101", "ITEM_LABEL": "old label", "TIM_UPDATED": T1},
]
v1 = FakeCursor([
    ("st.ID_PROPERTY = 'P31'", []),
    ("SELECT 1 AS HAS_V2", []),
    ("FROM V_WIKIDATA_ITEM_PROPERTY", V1_ROWS),
    ("FROM T_WC_T2S_PERSON", []),
    ("FROM T_WC_T2S_MOVIE", by_qid(T2S_MOVIE)),
    ("FROM T_WC_T2S_SERIE", []),
    ("FROM T_WC_WIKIDATA_PERSON_V1", []),
    ("FROM T_WC_WIKIDATA_MOVIE_V1", by_qid([{"ID_WIKIDATA": "Q201", "LBL": "Some Film"}])),
])
out = ws.fetch_statements(v1, "Q5", "en")
ok(out["source"] == "v1" and out["instance_of"] is None, "v1 envelope")
ok([p["id"] for p in out["properties"]] == ["P136", "P495"] and out["properties"][1]["label"] == "", "v1 keeps an empty property label")
genre = out["properties"][0]["values"]
ok(genre[0] == {"type": "item", "id": "Q200", "label": "film noir", "entity": None, "qualifiers": []}, "v1 item value")
ok(genre[1]["label"] == "Some Film", "v1 label fallback on the V1 movie table")
ok(out["properties"][1]["values"][0]["label"] == "Alien"
   and out["properties"][1]["values"][0]["entity"] == {"type": "movie", "id": 348}, "v1 read-model name wins")
ok(out["updated_min"] == "2026-10-01 08:00:00" and out["updated_max"] == "2026-11-20 09:30:00", "v1 dates")
ok(not any("T_WC_WIKIDATA_SERIE_V1" in sql for sql, _ in v1.log), "v1 fallbacks stop once every label is found")

none = FakeCursor([("st.ID_PROPERTY = 'P31'", []), ("SELECT 1 AS HAS_V2", []), ("FROM V_WIKIDATA_ITEM_PROPERTY", [])])
out = ws.fetch_statements(none, "Q6", "en")
ok(out["source"] == "none" and out["properties"] == [] and out["updated_min"] == "", "nothing known")

# ---------------------------------------------------------------- the route
SRC = (ROOT / "main.py").read_text(encoding="utf-8")
ok("import wikidata_statements" in SRC, "module imported")
route = SRC[SRC.index('@app.get("/wikidata/{qid}"'):]
route = route[:route.index("\n\n\n")]
ok("wikidata_statements.is_qid(qid)" in route and "status_code=400" in route, "route validates the QID")
ok("asyncio.to_thread(_wikidata_statements_response" in route, "route runs off the event loop")
ok("Depends(get_api_key)" in route, "route asks for the API key")

# --- media resources --------------------------------------------------------------------------
media = FakeCursor([("FROM T_WC_WIKIDATA_MEDIA_RESOURCE mr", [
    {"ID_MEDIA_RESOURCE": 7, "ID_PROPERTY": "P1651", "SOURCE_PLATFORM": "youtube", "SOURCE_IDENTIFIER": "abc", "RESOURCE_KIND": "video",
     "RESOURCE_TITLE": None, "FILE_EXTENSION_PRIMARY": None, "PROPERTY_LABEL": "YouTube video ID", "URL_TYPE": "embed", "URL": "https://e/abc"},
    {"ID_MEDIA_RESOURCE": 7, "ID_PROPERTY": "P1651", "SOURCE_PLATFORM": "youtube", "SOURCE_IDENTIFIER": "abc", "RESOURCE_KIND": "video",
     "RESOURCE_TITLE": None, "FILE_EXTENSION_PRIMARY": None, "PROPERTY_LABEL": "YouTube video ID", "URL_TYPE": "embed", "URL": "https://e/second"},
    {"ID_MEDIA_RESOURCE": 9, "ID_PROPERTY": "P154", "SOURCE_PLATFORM": "commons", "SOURCE_IDENTIFIER": "Logo.SVG", "RESOURCE_KIND": "image",
     "RESOURCE_TITLE": "Logo", "FILE_EXTENSION_PRIMARY": "SVG", "PROPERTY_LABEL": "logo image", "URL_TYPE": None, "URL": None},
])])
out = ws.fetch_media_resources(media, "Q1")
ok([r["id"] for r in out] == [7, 9], "one element per resource, in the order read")
ok(out[0]["urls"] == {"embed": "https://e/abc"} and out[0]["title"] == "", "first URL of a type kept, NULL title empty")
ok(out[1] == {"id": 9, "platform": "commons", "kind": "image", "identifier": "Logo.SVG", "title": "Logo", "extension": "svg",
              "property": "P154", "property_label": "logo image", "urls": {}}, "resource without URL, extension in lower case")


class NoTable(FakeCursor):
    def execute(self, sql, params=()):
        raise RuntimeError("no such table")


ok(ws.fetch_media_resources(NoTable([]), "Q1") == [] and ws.fetch_media_resources(FakeCursor([]), "Q1") == [], "no table, or no resource: empty list")
ok('result["media_resources"] = wikidata_statements.fetch_media_resources(cursor, qid)' in SRC, "the route adds the media resources")

# --- a server that does not hold the statement tables ----------------------------------------
class Missing(FakeCursor):
    """Raises, like pymysql, when a query reads one of the absent tables."""

    def __init__(self, absent, fixtures=(), code=1146):
        super().__init__(list(fixtures))
        self.absent, self.code = absent, code

    def execute(self, sql, params=()):
        for table in self.absent:
            if table in sql:
                raise RuntimeError(self.code, f"Table 'db.{table}' doesn't exist")
        super().execute(sql, params)


DEMO = ("T_WC_WIKIDATA_STATEMENT", "T_WC_WIKIDATA_ITEM", "V_WIKIDATA_ITEM_PROPERTY", "T_WC_WIKIDATA_PROPERTY")
out = ws.fetch_statements(Missing(DEMO), "Q42", "fr")
ok(out == {"id_wikidata": "Q42", "ui_language": "fr", "source": "none", "instance_of": None, "properties": [],
           "updated_min": "", "updated_max": ""}, "no statement table: an empty block")
v1only = Missing(("T_WC_WIKIDATA_STATEMENT",), v1.fixtures)
out = ws.fetch_statements(v1only, "Q5", "en")
ok(out["source"] == "v1" and out["properties"], "no statement store, but the V1 view: the V1 block")
for code in (1142, 1064, 2013):
    try:
        ws.fetch_statements(Missing(DEMO, code=code), "Q42", "en")
        raised = False
    except RuntimeError:
        raised = True
    ok(raised, f"error {code} is raised, not hidden")
nolabel = Missing(DEMO, [("FROM T_WC_WIKIDATA_MEDIA_RESOURCE mr", [
    {"ID_MEDIA_RESOURCE": 7, "ID_PROPERTY": "P1651", "SOURCE_PLATFORM": "youtube", "SOURCE_IDENTIFIER": "abc", "RESOURCE_KIND": "video",
     "RESOURCE_TITLE": None, "FILE_EXTENSION_PRIMARY": None, "PROPERTY_LABEL": None, "URL_TYPE": "embed", "URL": "https://e/abc"}])])
out = ws.fetch_media_resources(nolabel, "Q1")
ok(len(out) == 1 and out[0]["property_label"] == "" and out[0]["property"] == "P1651" and out[0]["urls"], "media served without the property labels")
ok(ws.fetch_media_resources(Missing(("T_WC_WIKIDATA_MEDIA_RESOURCE",)), "Q1") == [], "no media table: empty list")
ok(len(ws._MISSING_TABLE_LOGGED) <= 5, "one line per missing table")

print(f"OK: {checks} checks")
