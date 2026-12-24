#!/usr/bin/env python3
"""Offline check: the two request options a web front needs to draw a whole record page.

    uv run --no-project checks/test-front-page-options.py

Extracts the functions from main.py by name and runs them alone, no database, no server.
- fr_columns=keep leaves the <COL>_FR keys beside the localized base; without it they go
- an HTTP caller may ask up to 5000 rows a page; the MCP helper stays at 200
"""
import contextvars
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
checks = 0


def ok(condition, label):
    global checks
    assert condition, label
    checks += 1


def block(start, end):
    return SRC[SRC.index(start):SRC.index(end, SRC.index(start))]


ns = {"contextvars": contextvars}
exec(block("_KEEP_FR_COLUMNS = ", "\ndef apply_localized_main_image"), ns)
exec(block("COLLECTION_ROWS_PER_PAGE_DEFAULT = ", "\ndef _paginate_collection"), ns)
row = lambda: {"DESCRIPTION": "dolby", "DESCRIPTION_FR": "dolby fr", "NAME": "a", "NAME_FR": ""}

ok(ns["localize_row"](row(), "en") == {"DESCRIPTION": "dolby", "NAME": "a"}, "en: FR keys removed")
ok(ns["localize_row"](row(), "fr") == {"DESCRIPTION": "dolby fr", "NAME": "a"}, "fr: collapsed, empty FR falls back")
ns["_KEEP_FR_COLUMNS"].set(True)
ok(ns["localize_row"](row(), "en") == row(), "keep, en: row untouched")
ok(ns["localize_row"](row(), "fr") == {"DESCRIPTION": "dolby fr", "DESCRIPTION_FR": "dolby fr", "NAME": "a", "NAME_FR": ""}, "keep, fr: base localized, FR kept")
ok('query.get("fr_columns", [""])[-1] == "keep"' in SRC, "option read from the query string on every request")

params = ns["_collection_page_params"]
ok(params(1, 5000)[1] == 5000, "5000 rows accepted")
ok(params(1, 999999)[1] == 5000, "clamped at 5000")
ok(params(3, 200) == (3, 200, 200, 400), "offset of page 3")
ok(params(0, 0)[:2] == (1, 50), "defaults")
ok("min(int(rows_per_page), COLLECTION_ROWS_PER_PAGE_MAX_MCP)" in SRC and ns["COLLECTION_ROWS_PER_PAGE_MAX_MCP"] == 200, "MCP stays at 200")

# --- row_detail=card, sort=popularity, generated card ---------------------------------------
exec(block("_CARD_SOURCES = ", "\nclass TextExpr"), ns)


class FakeCursor:
    """Answers each query from the table its FROM names; records what was asked."""

    def __init__(self, answers, fail=False):
        self.answers, self.fail, self.asked, self.rows = answers, fail, [], []

    def execute(self, sql, params=()):
        if self.fail:
            raise RuntimeError("no such table")
        self.asked.append(" ".join(sql.split()))
        self.rows = next((rows for marker, rows in self.answers if marker in self.asked[-1]), [])

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


cur = FakeCursor([
    ("FROM T_WC_T2S_MOVIE_LANG", [{"ID_MOVIE": 1, "OVERVIEW": "resume"}]),
    ("FROM T_WC_T2S_MOVIE_GENRE", [{"ID_MOVIE": 1, "GENRE_NAME": "Action"}, {"ID_MOVIE": 1, "GENRE_NAME": "Drama"}]),
    ("FROM T_WC_T2S_MOVIE WHERE", [{"ID_MOVIE": 1, "ORIGINAL_TITLE": "o1", "OVERVIEW": "summary"}, {"ID_MOVIE": 2, "ORIGINAL_TITLE": "o2", "OVERVIEW": None}]),
])
data = {"movies": [{"ID_MOVIE": 1}, {"ID_MOVIE": 2}], "persons": [{"ID_PERSON": 9}]}
ns["_attach_card_fields"](cur, data, {"movies": "movie", "persons": "person"}, None)
ok(cur.asked == [] and data["movies"][0] == {"ID_MOVIE": 1}, "without row_detail=card nothing is read or added")
ns["_attach_card_fields"](cur, data, {"movies": "movie", "persons": "person"}, "card")
ok(data["movies"][0] == {"ID_MOVIE": 1, "ORIGINAL_TITLE": "o1", "OVERVIEW": "summary", "OVERVIEW_FR": "resume", "GENRES": "|Action|Drama|"}, "card fields of a row")
ok(data["movies"][1] == {"ID_MOVIE": 2, "ORIGINAL_TITLE": "o2", "OVERVIEW": None, "OVERVIEW_FR": None, "GENRES": ""}, "no French overview, no genre")
ok(data["persons"] == [{"ID_PERSON": 9}] and len(cur.asked) == 3, "person rows untouched, three queries for the list")
ns["_KEEP_FR_COLUMNS"].set(False)
ok(ns["localize_row"](dict(data["movies"][0]), "fr")["OVERVIEW"] == "resume", "French overview collapses into OVERVIEW")

order = ns["_list_order"]
ok(order("popularity", "m", "ID_MOVIE", "x") == "m.POPULARITY DESC, m.ID_MOVIE ASC", "sort=popularity")
ok(order(None, "m", "ID_MOVIE", "x") == "x" and order("anything; DROP", "m", "ID_MOVIE", "x") == "x", "any other value keeps the endpoint's order")

card = ns["_synthetic_image_path"]
ok(card(FakeCursor([("T_WC_T2S_ENTITY_IMAGE", [{"IMAGE_PATH": " synthetic-images/genre/28.png "}])]), "genre", 28) == "synthetic-images/genre/28.png", "chosen card path")
ok(card(FakeCursor([]), "genre", 28) is None and card(FakeCursor([], fail=True), "genre", 28) is None, "no card, or no table: None")

# --- collection or list asked by its source record ------------------------------------------
lookup = ns["_source_record_id"]
found = FakeCursor([("FROM T_WC_T2S_COLLECTION WHERE COLLECTION_SOURCE", [{"ID_T2S_COLLECTION": 41}])])
ok(lookup(found, "T_WC_T2S_COLLECTION", "ID_T2S_COLLECTION", "COLLECTION_SOURCE", " Collection ", 10) == 41, "source id resolved to the read-model id")
ok(lookup(found, "T_WC_T2S_COLLECTION", "ID_T2S_COLLECTION", "COLLECTION_SOURCE", None, 10) == 10 and len(found.asked) == 1, "without record_source the id is unchanged, nothing read")
ok(lookup(FakeCursor([]), "T_WC_T2S_LIST", "ID_T2S_LIST", "LIST_SOURCE", "list", 10) == 0, "source record not copied: 0, which no row carries")
ok(SRC.index('@app.get("/characters/by-name"') > 0 and '"/receptions/{id}"' in SRC, "reception and character routes exist")

# --- page_details=1: the page blocks of a movie or a series ---------------------------------
import types


class MissingTable(Exception):
    pass


ns["pymysql"] = types.SimpleNamespace(err=types.SimpleNamespace(ProgrammingError=MissingTable))
ns["DEFAULT_UI_LANGUAGE"] = "en"
cur = FakeCursor([
    ("FROM T_WC_T2S_MOVIE_KEYWORD", [{"ID_KEYWORD": 5, "KEYWORD_NAME": "heist", "KEYWORD_NAME_FR": "braquage"}]),
    ("FROM T_WC_T2S_MOVIE_PRODUCTION_COUNTRY", [{"COUNTRY_CODE": "US", "COUNTRY_NAME": "United States", "COUNTRY_NAME_FR": "Etats-Unis"}]),
    ("FROM T_WC_T2S_MOVIE_SPOKEN_LANGUAGE", [{"SPOKEN_LANGUAGE": "en"}, {"SPOKEN_LANGUAGE": "xx"}]),
    ("FROM T_WC_T2S_LANGUAGE", [{"LANG": "en", "LANG_DISPLAY": "en", "LANGUAGE_NAME": "English"},
                                {"LANG": "en", "LANG_DISPLAY": "fr", "LANGUAGE_NAME": "Anglais"}]),
    ("FROM T_WC_T2S_MOVIE_WATCH_PROVIDER", [{"ID_PROVIDER": 8, "PROVIDER_NAME": "Netflix"}]),
    ("FROM T_WC_T2S_MOVIE_RECEPTION WHERE", [{"CINEMASCORE": "A"}]),
])
blocks = ns["_page_details"](cur, "movie", 603, {"ORIGINAL_LANGUAGE": "en"}, "fr", " fr ")
ok(blocks["ORIGINAL_LANGUAGE_NAME"] == "Anglais", "language name in the language of the page first")
ok(blocks["spoken_language_names"] == [{"LANG": "en", "LANGUAGE_NAME": "Anglais"}, {"LANG": "xx", "LANGUAGE_NAME": None}], "unknown language: no name, the code stays")
ok(blocks["watch_country"] == "FR" and blocks["watch_providers"][0]["PROVIDER_NAME"] == "Netflix", "providers of the watch country")
ok(any("COUNTRY_CODE = %s" in q and "WATCH_PROVIDER" in q for q in cur.asked), "providers filtered on the country")
ok(blocks["reception"]["CINEMASCORE"] == "A" and "release_dates" in blocks, "movie: release dates and reception")
ok(ns["localize_row"](dict(blocks["keywords"][0]), "fr")["KEYWORD_NAME"] == "braquage", "keyword name collapses to French")
none = ns["_page_details"](FakeCursor([]), "serie", 1, {}, "en", "France")
ok(none["watch_country"] is None and none["watch_providers"] == [] and "release_dates" not in none, "no valid country: no provider; a series has no release dates")


class MissingCursor(FakeCursor):
    def execute(self, sql, params=()):
        raise MissingTable(1146, "Table doesn't exist")


ok(ns["_page_details"](MissingCursor([]), "movie", 1, {}, "en", "US")["keywords"] == [], "table not built yet: empty block")
seasons = [{"ID_SEASON": 1, "SEASON_TITLE": "Season 1", "OVERVIEW": "en"}, {"ID_SEASON": 2, "SEASON_TITLE": "Season 2", "OVERVIEW": "en2"}, None]
ns["_page_lang_titles"](FakeCursor([("FROM T_WC_T2S_SEASON_LANG", [{"ID_SEASON": 1, "SEASON_TITLE": "Saison 1", "OVERVIEW": ""}])]),
                        seasons, "T_WC_T2S_SEASON_LANG", "ID_SEASON", "SEASON_TITLE", "fr")
ok(seasons[0] == {"ID_SEASON": 1, "SEASON_TITLE": "Saison 1", "OVERVIEW": "en"} and seasons[1]["SEASON_TITLE"] == "Season 2", "translated title, empty overview keeps English")
quiet = FakeCursor([])
ns["_page_lang_titles"](quiet, seasons, "T_WC_T2S_SEASON_LANG", "ID_SEASON", "SEASON_TITLE", "en")
ok(quiet.asked == [], "English page: nothing read")
ok('@app.get("/countries"' in SRC and "page_details: int = 0, watch_country" in SRC, "countries route and page_details option exist")

cur = FakeCursor([("FROM T_WC_T2S_PERSON_MOVIE c", [{"ID_PERSON": 1, "CREDIT_TYPE": "cast", "CAST_CHARACTER": "Self"}])])
ok(ns["_page_credits"](cur, "movie", 603)[0]["CAST_CHARACTER"] == "Self" and "ORDER BY CASE c.CREDIT_TYPE" in cur.asked[-1], "page credits: every credit, cast first")
ok("T_WC_T2S_MOVIE_CREDIT_FULL" in cur.asked[0] and "1 AS IN_READ_MODEL" in cur.asked[-1], "full credits tried first, read-model credits when the full copy has none")
cur = FakeCursor([("FROM T_WC_T2S_SEASON_CREDIT_FULL c", [{"ID_PERSON": 9, "IN_READ_MODEL": 0, "TOTAL_EPISODE_COUNT": 3}])])
full = ns["_page_credits"](cur, "season", 7)
ok(full[0]["IN_READ_MODEL"] == 0 and len(cur.asked) == 1 and "c.TOTAL_EPISODE_COUNT" in cur.asked[0], "full credits answer alone, with the read-model flag")
ok(ns["_page_credits"](MissingCursor([]), "episode", 1) == [], "neither table built: no credit")
ok("_CREDIT_FULL" not in open(Path(__file__).resolve().parents[1] / "generated_sql_guard.py", encoding="utf-8").read(), "full credits stay out of the search tables")
cur = FakeCursor([("FROM T_WC_T2S_PERSON_ALSO_KNOWN_AS", [{"PERSON_NAME": "K. Reeves"}]), ("UNION ALL", [{"ENTITY_TYPE": "movie", "ID_ITEM": 603}])])
person_blocks = ns["_page_person_details"](cur, 6384)
ok(person_blocks["also_known_as"][0]["PERSON_NAME"] == "K. Reeves" and person_blocks["filmography_crew"][0]["ID_ITEM"] == 603, "person: other names and filmography")
ok('@app.get("/lookup/imdb/{imdb_id}"' in SRC and SRC.count("_attach_card_fields(cursor, data, kinds, row_detail)") >= 7, "IMDb lookup and card fields on movies and series")

# --- /lookup/tmdb: which TMDb ids of a TMDb search have a page -------------------------------
import asyncio
from typing import Optional


class LookupHTTPException(Exception):
    def __init__(self, status_code, detail):
        self.status_code, self.detail = status_code, detail


class LookupApp:
    def get(self, *args, **kwargs):
        return lambda f: f


class LookupConn:
    def __init__(self, cur):
        self.cur, self.closed = cur, False

    def cursor(self):
        cur = self.cur

        class Ctx:
            def __enter__(self):
                return cur

            def __exit__(self, *exc):
                return False
        return Ctx()

    def close(self):
        self.closed = True


lookup_cur = FakeCursor([("FROM T_WC_T2S_MOVIE", [{"ID": 603, "ID_IMDB": "tt0133093", "IMDB_RATING": 8.7, "IMDB_VOTES": 2100000}]), ("FROM T_WC_T2S_PERSON", []), ("FROM T_WC_T2S_COLLECTION", [{"ID_RECORD": 2344, "ID": 17}])])
lookup_conn = LookupConn(lookup_cur)
import re as _re_lookup
lookup_ns = {"re": _re_lookup, "Request": object, "COLLECTION_ROWS_PER_PAGE_DEFAULT": ns["COLLECTION_ROWS_PER_PAGE_DEFAULT"], "Optional": Optional, "HTTPException": LookupHTTPException, "app": LookupApp(), "Depends": lambda f: None, "get_api_key": None, "RoundedJSONResponse": None, "get_db_connection": lambda: lookup_conn}
exec(block("_LOOKUP_TMDB_MAX_IDS = ", '\n@app.get("/countries"'), lookup_ns)
parse = lookup_ns["_lookup_tmdb_ids"]
ok(parse(" 603, 604,603,,", "movies") == [603, 604] and parse(None, "movies") == [], "ids parsed, duplicates and blanks dropped")
for bad in ("603,abc", "0", "-1", ",".join(str(i) for i in range(1, 102))):
    try:
        parse(bad, "movies")
        ok(False, f"{bad[:20]} refused")
    except LookupHTTPException as exc:
        ok(exc.status_code == 400, f"{bad[:20]} refused with 400")
answer = asyncio.run(lookup_ns["lookup_tmdb"](movies="604,603", persons="1", collections="2344,999", api_key=None))
ok(answer == {"movies": {"603": {"ID_IMDB": "tt0133093", "IMDB_RATING": 8.7, "IMDB_VOTES": 2100000}}, "series": {}, "persons": {}, "collections": {"2344": 17}, "lists": {}}, "known ids only, with their IMDb fields; collections mapped to their page id")
ok(len(lookup_cur.asked) == 3 and "COLLECTION_SOURCE = %s" in lookup_cur.asked[2] and lookup_conn.closed, "one query per asked kind, connection closed")

# --- /providers/{id}: the provider page, read from the watch providers of the read-model -----
prov_cur = FakeCursor([
    ("FROM T_WC_T2S_MOVIE_WATCH_PROVIDER WHERE ID_PROVIDER", [{"ID_PROVIDER": 8, "PROVIDER_NAME": "Netflix", "LOGO_PATH": "/n.jpg", "TIM_PROVIDER_UPDATED": None}]),
    ("FROM T_WC_T2S_WATCH_PROVIDER_COUNTRY r", [{"CONTENT_TYPE": "movie", "COUNTRY_CODE": "US", "WORKS": 2, "COUNTRY_NAME": "United States", "COUNTRY_NAME_FR": "États-Unis"}, {"CONTENT_TYPE": "serie", "COUNTRY_CODE": "ZZ", "WORKS": 1, "COUNTRY_NAME": None, "COUNTRY_NAME_FR": None}, {"CONTENT_TYPE": "movie", "COUNTRY_CODE": "FR", "WORKS": 1, "COUNTRY_NAME": "France", "COUNTRY_NAME_FR": "France"}]),
    ("TOTAL FROM T_WC_T2S_WATCH_PROVIDER_WORK", [{"TOTAL": 3}]),
    ("JOIN T_WC_T2S_MOVIE p ON p.ID_MOVIE = w.ID_WORK", [{"ID_WORK": 603, "WORK_TITLE": "The Matrix", "WORK_TITLE_FR": "Matrix", "MONETIZATION_TYPES": "flatrate"}]),
])
prov_conn = LookupConn(prov_cur)
prov_ns = {"re": _re_lookup, "Request": object, "COLLECTION_ROWS_PER_PAGE_DEFAULT": ns["COLLECTION_ROWS_PER_PAGE_DEFAULT"], "Optional": Optional, "HTTPException": LookupHTTPException, "app": LookupApp(), "Depends": lambda f: None, "get_api_key": None, "RoundedJSONResponse": None, "get_db_connection": lambda: prov_conn,
           "_page_rows": ns["_page_rows"], "_page_country_code": ns["_page_country_code"], "_page_country_name_sql": ns["_page_country_name_sql"], "localize_row": ns["localize_row"], "_synthetic_image_path": lambda cur, cls, i: "synthetic-images/p.png" if (cls, i) == ("provider", 8) else None, "normalize_ui_language": lambda v: v if v in ("en", "fr") else "en"}
exec(block("_PROVIDER_WORKS = {", '\n@app.get("/countries"'), prov_ns)
answer = asyncio.run(prov_ns["get_provider"](8, watch_country="us", ui_language="fr", movie_page=9, serie_page=1, rows_per_page=2, api_key=None))
ok(answer["provider"]["SYNTHETIC_IMAGE_PATH"] == "synthetic-images/p.png" and answer["provider"]["PROVIDER_NAME"] == "Netflix" and answer["watch_country"] == "US", "provider identity from its titles, country upper case")
ok([(r["CONTENT_TYPE"], r["COUNTRY_CODE"], r["COUNTRY_NAME"]) for r in answer["regions"]] == [("movie", "FR", "France"), ("movie", "US", "États-Unis"), ("serie", "ZZ", "ZZ")], "regions: movies first, sorted by name as /countries does, code when no name")
ok(answer["movies"]["page"] == 2 and answer["movies"]["total_pages"] == 2 and answer["movies"]["rows"][0]["WORK_TITLE"] == "Matrix", "page brought back to the last one, title in the page language")
ok(answer["series"]["total_rows"] == 3 and answer["series"]["rows"] == [], "series counted from the same table, its page query answers nothing here")
ok(any("LIMIT %s OFFSET %s" in q for q in prov_cur.asked) and not any("FROM T_WC_T2S_SERIE_WATCH_PROVIDER WHERE ID_PROVIDER" in q for q in prov_cur.asked) and prov_conn.closed, "paged query, series identity not asked once the movies answer, connection closed")
no_country = asyncio.run(prov_ns["get_provider"](8, api_key=None))
ok("movies" not in no_country and no_country["watch_country"] is None, "no country: no title list")
empty_ns = dict(prov_ns, get_db_connection=lambda: LookupConn(FakeCursor([])))
exec(block("_PROVIDER_WORKS = {", '\n@app.get("/countries"'), empty_ns)
try:
    asyncio.run(empty_ns["get_provider"](9, api_key=None))
    ok(False, "unknown provider answers 404")
except LookupHTTPException as exc:
    ok(exc.status_code == 404, "unknown provider answers 404")

# --- /lists: the list index and the list search ------------------------------------------------
lists_cur = FakeCursor([("FROM T_WC_T2S_LIST", [
    {"ID_T2S_LIST": 53, "LIST_NAME": "IMDb Top 250 movies", "LIST_NAME_FR": "", "OVERVIEW": "", "LIST_SOURCE": "custom"},
    {"ID_T2S_LIST": 51, "LIST_NAME": "1001 Movies", "LIST_NAME_FR": "Les 1001 films", "OVERVIEW": "", "LIST_SOURCE": "custom"},
    {"ID_T2S_LIST": 64, "LIST_NAME": "National Film Registry", "LIST_NAME_FR": None, "OVERVIEW": "Library", "LIST_SOURCE": "custom"},
])])
lists_ns = dict(prov_ns, get_db_connection=lambda: LookupConn(lists_cur))
exec(block('@app.get("/lists"', '\n@app.get("/countries"'), lists_ns)
answer = asyncio.run(lists_ns["get_lists"](ui_language="fr", search=None, api_key=None))
ok([r["LIST_NAME"] for r in answer["lists"]] == ["IMDb Top 250 movies", "Les 1001 films", "National Film Registry"] and answer["search"] is None, "lists sorted by their name in the page language, English where no French name")
ok("LIKE" not in lists_cur.asked[-1] and "DELETED" in lists_cur.asked[-1], "no search: every list not deleted")
answer = asyncio.run(lists_ns["get_lists"](ui_language="en", search=" 50%_off ", api_key=None))
ok(answer["search"] == "50%_off" and lists_cur.asked[-1].count("LIKE %s") == 3, "search on both names and the overview, trimmed")

# --- /index/{kind}: genres, companies, networks and keywords -------------------------------------
idx_cur = FakeCursor([
    ("COUNT(*) AS TOTAL FROM T_WC_T2S_KEYWORD", [{"TOTAL": 5}]),
    ("FROM T_WC_T2S_KEYWORD k", [{"ID": 12, "NAME": "vampire", "NAME_FR": "vampire", "NAME_EN": "vampire"}, {"ID": 13, "NAME": "dog", "NAME_FR": "chien", "NAME_EN": "dog"}]),
])
idx_ns = dict(prov_ns, get_db_connection=lambda: LookupConn(idx_cur))
exec(block("_INDEX_KINDS = {", '\n@app.get("/lists"'), idx_ns)
answer = asyncio.run(idx_ns["get_index"]("keyword", ui_language="fr", search=" vamp_ ", page=9, rows_per_page=2, api_key=None))
ok(answer["total_pages"] == 3 and answer["page"] == 3 and answer["rows"][1]["NAME"] == "chien" and answer["rows"][1]["NAME_EN"] == "dog", "keyword page brought back to the last one, name in the page language")
ok(idx_cur.asked[-1].count("LIKE %s") == 2 and "ORDER BY COALESCE(NULLIF(k.KEYWORD_NAME_FR" in idx_cur.asked[-1], "search on both names, French page sorted by the French name")
asyncio.run(idx_ns["get_index"]("company", ui_language="fr", search="", api_key=None))
ok("LIKE" not in idx_cur.asked[-1] and "COUNT(*)" in idx_cur.asked[-1], "no search, no title counted: the page query is not run")
try:
    asyncio.run(idx_ns["get_index"]("person", api_key=None))
    ok(False, "unknown index answers 404")
except LookupHTTPException as exc:
    ok(exc.status_code == 404, "unknown index answers 404")

# --- /keywords/{id}, /languages/{code}, /jobs/{job}: the pages of a keyword, a language, a job ---
page_cur = FakeCursor([
    ("COUNT(*) AS TOTAL FROM T_WC_T2S_MOVIE WHERE ORIGINAL_LANGUAGE", [{"TOTAL": 120}]),
    ("FROM T_WC_T2S_KEYWORD WHERE", []),
    ("FROM T_WC_T2S_JOB WHERE", []),
])
page_ns = dict(prov_ns, get_db_connection=lambda: LookupConn(page_cur), _collection_page_params=ns["_collection_page_params"],
               Request=object, DEFAULT_UI_LANGUAGE="en", _localize_search_rows=lambda *a: None)
exec(block("_WORK_LIST_COLUMNS = {", "\n# Index pages of a web front"), page_ns)
rows, meta = page_ns["_ordered_page"]("SELECT COUNT(*) AS TOTAL FROM T_WC_T2S_MOVIE WHERE ORIGINAL_LANGUAGE = %s",
    "SELECT ID_MOVIE AS ID, POPULARITY FROM T_WC_T2S_MOVIE WHERE ORIGINAL_LANGUAGE = %s ORDER BY POPULARITY DESC, ID_MOVIE DESC LIMIT %s OFFSET %s", ("en",), "movie")(page_cur, 3, 50)
ok(meta["total"] == 120 and meta["page"] == 3 and "JOIN T_WC_T2S_MOVIE m ON m.ID_MOVIE = k.ID" in page_cur.asked[-1], "language page: counted apart, the page's ids joined to the titles")
rows, meta = page_ns["_ordered_page"]("SELECT COUNT(*) AS TOTAL FROM T_WC_T2S_MOVIE WHERE ORIGINAL_LANGUAGE = %s", "SELECT 1", ("en",), "movie")(page_cur, 9, 50)
ok(rows == [] and "COUNT" in page_cur.asked[-1], "a page past the end reads no title")
for call, label in ((lambda: page_ns["get_language"]("english", api_key=None), "a language code longer than two letters answers 400"),
                    (lambda: page_ns["get_keyword"](999999, api_key=None), "an unknown keyword answers 404"),
                    (lambda: page_ns["get_job"]("Nobody", api_key=None), "an unknown job answers 404")):
    try:
        asyncio.run(call())
        ok(False, label)
    except LookupHTTPException as exc:
        ok(exc.status_code == (400 if "400" in label else 404), label)

# --- /occupations/{id}: an occupation and the persons who hold it --------------------------------
occ_cur = FakeCursor([
    ("FROM T_WC_T2S_OCCUPATION WHERE", [{"ID_OCCUPATION": 4, "ID_WIKIDATA": None, "OCCUPATION_NAME": "screenwriter", "OCCUPATION_NAME_FR": "scénariste", "PERSON_COUNT": 120}]),
    ("FROM T_WC_T2S_PERSON_OCCUPATION po", [{"ID_PERSON": 9}]),
])
occ_ns = dict(page_ns, get_db_connection=lambda: LookupConn(occ_cur), RECORD_SOURCE_WIKIDATA="wikidata",
              normalize_ui_language=lambda l: l if l in ("en", "fr") else "en",
              logs=type("L", (), {"log_usage": staticmethod(lambda *a: None)}), strapiversion="test",
              localize_row=ns["localize_row"],
              _wikipedia_mention_collections=lambda *a: {}, _fetch_wikipedia_images=lambda *a: [], _fetch_wikipedia_content=lambda *a: [],
              _fetch_wikipedia_page=lambda *a: None, _build_data_freshness=lambda *a: {}, _attach_wikipedia_page=lambda *a: None,
              _attach_wikipedia_mentions=lambda *a: None, _localized_image_groups=lambda *a: [], apply_localized_related_images=lambda *a: None,
              _targeted_collection_response=lambda conn, ids, name, data, pagination, kinds, lang: {**ids, name: data[name], "pagination": pagination})
exec(block("def _run_collections(", "\n_AWARD_WIN_TABLES"), occ_ns)
exec(block("def localize_response(", "\n# -----"), occ_ns)
exec(block('@app.get("/occupations/{id}"', '\n@app.get("/awards/{id}"'), occ_ns)
answer = asyncio.run(occ_ns["get_occupation"](4, ui_language="fr", api_key=None))
ok(answer["OCCUPATION_NAME"] == "scénariste" and answer["persons"] == [{"ID_PERSON": 9}] and answer["pagination"]["persons"]["total"] == 120, "occupation: French name, persons, total from PERSON_COUNT")
ok("LIMIT %s OFFSET %s" in occ_cur.asked[-1] and not any("COUNT(" in q for q in occ_cur.asked), "occupation: one page of ids, the holders are never counted")
answer = asyncio.run(occ_ns["get_occupation"](4, collection="persons", page=3, api_key=None))
ok(answer["pagination"]["persons"]["page"] == 3 and "OCCUPATION_NAME" not in answer, "occupation: a targeted page carries the list alone")
occ_cur.asked.clear()
answer = asyncio.run(occ_ns["get_occupation"](4, collection="persons", page=4, api_key=None))
ok(answer["persons"] == [] and len(occ_cur.asked) == 1, "occupation: a page past the end reads no person")
occ_cur.answers = []
try:
    asyncio.run(occ_ns["get_occupation"](999999, api_key=None))
    ok(False, "an unknown occupation answers 404")
except LookupHTTPException as exc:
    ok(exc.status_code == 404, "an unknown occupation answers 404")

# --- /images/..., /videos/...: the image and video galleries ------------------------------------
import re as _re
media_cur = FakeCursor([
    ("FROM T_WC_T2S_COLLECTION WHERE", [{"ID": 2344, "NAME": "The Matrix Collection", "NAME_FR": "Matrix - La Collection"}]),
    ("FROM T_WC_T2S_COLLECTION_IMAGE", [{"TYPE_IMAGE": "poster", "IMAGE_PATH": "/a.jpg", "WIDTH": 1000, "HEIGHT": 1500}]),
    ("FROM T_WC_T2S_MOVIE_VIDEO WHERE VIDEO_KEY", []),
    ("FROM T_WC_T2S_SERIE_VIDEO WHERE VIDEO_KEY", [{"ID": 1399, "VIDEO_NAME": "Trailer", "VIDEO_TYPE": "Trailer"}]),
    ("FROM T_WC_T2S_SERIE WHERE", [{"ID": 1399, "NAME": "Game of Thrones"}]),
    ("FROM T_WC_T2S_SEASON WHERE", []),
])
page_ns.update(re=_re, logs=type("L", (), {"log_usage": staticmethod(lambda *a: None)}), strapiversion="test",
               normalize_ui_language=lambda l: l if l in ("en", "fr") else "en", get_db_connection=lambda: LookupConn(media_cur))
answer = asyncio.run(page_ns["get_images"]("collection", 17, ui_language="fr", image_type="poster", lang="FR", api_key=None))
ok(answer["NAME"] == "Matrix - La Collection" and answer["total"] == 1 and answer["lang"] == "fr", "collection gallery: French name, one poster")
ok("ID_COLLECTION = %s" in media_cur.asked[-1] and "TYPE_IMAGE = %s" in media_cur.asked[-1] and "LANG = %s OR LANG IS NULL" in media_cur.asked[-1], "collection images read by the TMDb id, type and language filtered")
answer = asyncio.run(page_ns["get_youtube_video"]("abcdefghijk", api_key=None))
ok(answer["CONTENT_TYPE"] == "serie" and answer["ID"] == 1399 and answer["NAME"] == "Game of Thrones", "a YouTube key found on a series after the movies")
for call, label in ((lambda: page_ns["get_images"]("planet", 1, api_key=None), "an unknown image kind answers 400"),
                    (lambda: page_ns["get_images"]("movie", 1, image_type="huge", api_key=None), "an unknown image type answers 400"),
                    (lambda: page_ns["get_youtube_video"]("short", api_key=None), "a malformed YouTube key answers 400"),
                    (lambda: page_ns["get_season_images"](1399, 99, api_key=None), "an unknown season answers 404")):
    try:
        asyncio.run(call())
        ok(False, label)
    except LookupHTTPException as exc:
        ok(exc.status_code == (400 if "400" in label else 404), label)

# --- /lookup/cards: display fields of the records a search result names by id -------------------
class FakeQuery:
    def __init__(self, **kw):
        self.query_params = kw
localized = []
page_ns["_localize_search_rows"] = lambda cur, rows_by_id, lang, *a: localized.append((sorted(rows_by_id), lang, a[-1]))
cards_cur = FakeCursor([
    ("FROM T_WC_T2S_MOVIE WHERE", [{"ID_KEY": 603, "MOVIE_TITLE": "The Matrix", "MOVIE_TITLE_FR": "Matrix", "POSTER_PATH": "/m.jpg", "RELEASE_YEAR": 1999}]),
    ("FROM T_WC_T2S_GENRE g", [{"ID_KEY": 28, "GENRE_NAME": "Action", "GENRE_NAME_FR": None}]),
    ("FROM T_WC_WIKIDATA_ITEM_V1", [{"ID_KEY": "Q42", "LABEL": "Douglas Adams", "WIKIPEDIA_IMAGE_PATH": "a.jpg", "LANG": "fr"}, {"ID_KEY": "Q42", "LABEL": "Douglas Adams (en)", "WIKIPEDIA_IMAGE_PATH": "", "LANG": "en"}]),
])
page_ns["get_db_connection"] = lambda: LookupConn(cards_cur)
answer = asyncio.run(page_ns["get_lookup"](FakeQuery(movie="603,604,603", genre="28", wikidata="Q42", ui_language="fr"), ui_language="fr", api_key=None))
ok(answer["movie"] == {"603": {"MOVIE_TITLE": "Matrix", "POSTER_PATH": "/m.jpg", "RELEASE_YEAR": 1999}}, "cards: movie title in the page language, unknown id absent")
ok(answer["genre"] == {"28": {"GENRE_NAME": "Action"}} and answer["wikidata"] == {"Q42": {"LABEL": "Douglas Adams", "WIKIPEDIA_IMAGE_PATH": "a.jpg"}}, "cards: English kept without a French twin; one Wikidata row, page language first")
ok(localized == [([603], "fr", "MOVIE_TITLE_FR")] and "DELETED" not in cards_cur.asked[1] and "(LANG = %s) DESC" in cards_cur.asked[2], "cards: movie poster localized as on /search; genre has no DELETED column")
for query, label in ((FakeQuery(planet="1"), "an unknown kind answers 400"), (FakeQuery(movie="12a"), "a non-numeric id answers 400"),
                     (FakeQuery(wikidata="Q1;DROP"), "a malformed Wikidata id answers 400"), (FakeQuery(person=",".join(str(i) for i in range(1, 202))), "more than 200 ids answers 400")):
    try:
        asyncio.run(page_ns["get_lookup"](query, api_key=None))
        ok(False, label)
    except LookupHTTPException as exc:
        ok(exc.status_code == 400, label)

# --- /samples for a web front: passing runs only, empty categories kept on demand --------------
class SamplesCursor(FakeCursor):
    """Category 1 has child 5 (no sample) and child 6 (one sample); deeper levels are empty."""
    def execute(self, sql, params=()):
        self.asked.append(" ".join(sql.split()))
        q = self.asked[-1]
        if "FROM T_WC_T2S_EVALUATION_CATEGORY" in q:
            self.rows = [{"ID_T2S_EVALUATION_CATEGORY": 5, "DESCRIPTION": "Empty", "DESCRIPTION_FR": None},
                         {"ID_T2S_EVALUATION_CATEGORY": 6, "DESCRIPTION": "Movies", "DESCRIPTION_FR": "Films"}] if params == (1,) else []
        else:
            self.rows = [{"ID_T2S_EVALUATION": 9, "QUESTION": "Q &amp; A", "QUESTION_FR": None, "IS_SHOWCASE": 0,
                          "ASSERTIONS_QUERY_RESULT": None, "INPUT_KIND": None, "INPUT_IMAGE_PATH": None}] if params[0] == 6 else []
        self.params = params
samples_ns = {"app": LookupApp(), "Optional": Optional, "Depends": lambda f: None, "get_api_key": None, "html": __import__("html"),
              "normalize_ui_language": lambda v: v if v in ("en", "fr") else "en", "SAMPLES_ROOT_PARENT_ID": 1, "SAMPLE_IMAGE_CATEGORIES": {},
              "sa": type("SA", (), {"parse_assertion": staticmethod(lambda raw: None), "summarize": staticmethod(lambda p, r: None)}),
              "_attach_sample_simulation": lambda *a: simulated.append(a), "_hydrate_sample_rows": lambda *a: None,
              "logs": type("L", (), {"log_usage": staticmethod(lambda *a: None)}), "strapiversion": "1.1.21", "strapiversionformatted": "001.001.021",
              "localize_response": lambda r, l: None, "entity": type("E", (), {"strentityextractionmodeldefault": "ee-model"}),
              "t2s": type("T", (), {"strtext2sqlmodeldefault": "t2s-model"})}
exec(block('@app.get("/samples"', "\n# -----"), samples_ns)
simulated = []
samples_cur = SamplesCursor([])
samples_ns["get_db_connection"] = lambda: LookupConn(samples_cur)
answer = asyncio.run(samples_ns["get_samples"](ui_language="fr", passing=True, simulate=False, api_key=None))
ok([c["ID_T2S_EVALUATION_CATEGORY"] for c in answer["categories"]] == [6] and answer["categories"][0]["samples"][0]["QUESTION"] == "Q & A" and not simulated, "samples: empty category pruned, entities decoded, no simulation asked")
asked = [q for q in samples_cur.asked if "FROM T_WC_T2S_EVALUATION e" in q]
ok(all("x.API_VERSION = %s" in q and "INPUT_IMAGE_PATH" in q for q in asked) and samples_cur.params[1:] == ("001.001.021", "ee-model", "t2s-model"), "samples: passing runs of this version and the default models")
samples_cur.asked.clear()
answer = asyncio.run(samples_ns["get_samples"](prune=False, api_key=None))
ok([c["ID_T2S_EVALUATION_CATEGORY"] for c in answer["categories"]] == [5, 6] and not any("API_VERSION" in q for q in samples_cur.asked) and len(simulated) == 1, "samples: whole tree kept on demand, no run filter by default, simulation by default")

print(f"OK: {checks} checks")
