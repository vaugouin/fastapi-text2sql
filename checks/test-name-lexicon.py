#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline battery for FASTAPI-TEXT2SQL-360, second wave: the title lexicon used for plain names
(companies, networks, collections).

    uv run checks/test-name-lexicon.py      # exit 0 when every case passes

No API, no database, no model. Pins what the bench (checks/bench-lexical-360-names.py) chose:
ranking by credits so an obscure exact homonym loses ("paramount" is Paramount Pictures, not
Paramount+), descriptors stripped on both sides ("collection James Bond" meets "James Bond
Collection"), the full form winning when the mention carried a descriptor ("Collection Batman"),
and the SQL that builds the lexicon from the three strategies of data/entity_resolution.json
(credits as a sum, no POPULARITY column for networks), and the retirement of the companies and
networks ChromaDB collections (2026-11-07). Ids and credits are those of the live
tables on 2026-11-05.
"""
import json
import os
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)

import title_lexicon as tl  # noqa: E402

with open(os.path.join(RACINE, "data", "entity_resolution.json"), encoding="utf-8") as f:
    CFG = {e["placeholder_prefix"]: e["search_list"] for e in json.load(f)}
LEX = {k: next(s for s in v if s.get("search_mode") == "lexicon")
       for k, v in CFG.items() if k in ("Company_name", "Network_name", "Collection_name")}

FAILED = 0


def check(label, got, want):
    global FAILED
    ok = got == want
    FAILED += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'}  {label}: got {got!r}" + ("" if ok else f", want {want!r}"))


def build(typ, rows):
    """rows: (id, credits, popularity, name[, name_fr]) -> the lexicon the API would build."""
    cfg = LEX[typ]
    cols = list(dict.fromkeys(cfg["languages"].values()))
    data = [(r[0], None, r[1], r[2]) + tuple(r[3:]) + ("",) * (len(cols) - len(r[3:])) for r in rows]
    return tl.TitleLexicon(data, cols, strip_words=cfg.get("lexicon_strip_words"),
                           strip_mode=cfg.get("lexicon_strip_mode") or "tail",
                           word_stage=bool(cfg.get("lexicon_word_stage"))), cfg


def pick(lex, cfg, mention):
    res = lex.lookup(mention, None, float(cfg["min_fuzz_ratio"]), cfg.get("lexicon_stages"),
                     int(cfg.get("lexicon_fuzzy_min_chars") or 0), cfg.get("lexicon_brands"))
    return res["matches"][0][0] if res["matches"] else None


# 1. Companies: credits beat an exact homonym, legal tails fold.
comp, ccfg = build("Company_name", [
    (4, 2899, 2.4, "Paramount Pictures"), (314668, 3, 0.2, "Paramount+"),
    (5, 2980, 2.0, "Columbia Pictures"), (102846, 3, 0.8, "Columbia"),
    (33, 2683, 2.8, "Universal Pictures"), (139677, 1, 1.0, "Universal"), (204507, 1, 0.1, "Universal+"),
    (174, 3104, 3.5, "Warner Bros. Pictures"), (261822, 2, 0.1, "Warner Bros. China"),
    (1314, 219, 1.0, "Hammer Film Productions"), (99999, 1, 0.1, "Good Hammer"),
    (9, 665, 1.0, "Gaumont"), (206133, 13, 0.1, "Gaumont"),
    (882, 2079, 1.0, "TOHO"), (49301, 40, 0.1, "Toho Pictures"),
    (260758, 2, 0.1, "Kinflix"),
])
check("company gate is 85", ccfg["min_fuzz_ratio"], 85)
check("paramount -> Paramount Pictures, not Paramount+", pick(comp, ccfg, "Paramount"), 4)
check("columbia -> Columbia Pictures, not the 3-credit Columbia", pick(comp, ccfg, "Columbia"), 5)
check("universal -> Universal Pictures", pick(comp, ccfg, "Universal"), 33)
check("Warner Bros -> Warner Bros. Pictures, not China", pick(comp, ccfg, "Warner Bros"), 174)
check("Warner Bros. (with the dot) too", pick(comp, ccfg, "Warner Bros."), 174)
check("Hammer -> Hammer Film Productions", pick(comp, ccfg, "Hammer"), 1314)
check("Gaumont -> the Gaumont with credits", pick(comp, ccfg, "Gaumont"), 9)
check("Toho -> TOHO (case)", pick(comp, ccfg, "Toho"), 882)
check("Toho Pictures stays itself", pick(comp, ccfg, "Toho Pictures"), 49301)
check("typo Paramout Pictures -> 4", pick(comp, ccfg, "Paramout Pictures"), 4)
check("Wikiflix stays a miss at 85", pick(comp, ccfg, "Wikiflix"), None)

# 2. Networks: same-name entities ranked by series, no popularity column.
net, ncfg = build("Network_name", [(1590, 6, 0, "HBO"), (49, 362, 0, "HBO"), (8102, 5, 0, "HBO"),
                                   (951, 37, 0, "Canal+"), (285, 275, 0, "Canal+")])
check("HBO -> 49 (362 series)", pick(net, ncfg, "HBO"), 49)
check("Canal+ -> 285", pick(net, ncfg, "Canal+"), 285)

# 3. Collections: franchise words on both sides, EN and FR names, full form when asked.
col, kcfg = build("Collection_name", [
    (84, 30, 5.0, "James Bond Collection", "James Bond - Saga"),
    (646, 4, 1.0, "Batman Collection", "Batman - Saga"), (4852, 9, 1.0, "Batman", "Batman"),
    (1831, 50, 1.0, "Tora-san Series", "Tora-san - Saga"),
    (72, 3, 9.0, "Back to the Future Collection", "Retour vers le futur - Saga"),
])
check("collection James Bond -> 84", pick(col, kcfg, "collection James Bond"), 84)
check("Collection Tora San -> 1831", pick(col, kcfg, "Collection Tora San"), 1831)
check("Batman Collection asked in full -> 646", pick(col, kcfg, "Batman Collection"), 646)
check("collection Retour vers le futur (FR name) -> 72", pick(col, kcfg, "collection Retour vers le futur"), 72)
res = col.lookup("collection Retour vers le futur", None, 73.5)
check("the FR hit reports its column", res["matches"][0][1], "COLLECTION_NAME_FR")

# 3b. FASTAPI-TEXT2SQL-446: a one-word mention names the collection that holds it as one of two
# words, when it leads every other holder of the word; a four-letter mention skips the fuzzy
# stage, where "Bond" reached "Boon Collection" at 75 (2026-12-13). Credits of the live table.
col2, kcfg2 = build("Collection_name", [
    (84, 27, 5.0, "James Bond Collection", "James Bond - Saga"), (3457, 2, 0.5, "Boon Collection", ""),
    (1241, 8, 9.0, "Harry Potter Collection", "Harry Potter - Saga"),
    (9485, 12, 6.0, "The Fast and the Furious Collection", "Fast and Furious - Saga"),
    (55001, 2, 0.1, "Fast Getaway Collection", ""), (55002, 3, 0.1, "Feast Collection", ""),
    (4246, 14, 2.0, "The Land Before Time Collection", ""), (55003, 2, 0.1, "Hard Time Collection", ""),
])
check("the collection lexicon has the word stage", kcfg2.get("lexicon_word_stage"), True)
check("Bond -> James Bond Collection, not Boon", pick(col2, kcfg2, "Bond"), 84)
check("Bond films -> James Bond Collection", pick(col2, kcfg2, "Bond films"), 84)
check("films de Bond is not a single word: no word stage, and no fuzzy Boon",
      pick(col2, kcfg2, "films de Bond") in (84, None), True)
check("Potter -> Harry Potter Collection", pick(col2, kcfg2, "Potter"), 1241)
check("Boon stays Boon Collection (exact)", pick(col2, kcfg2, "Boon"), 3457)
check("Fast: the leader is a three-word name, nothing taken (no Feast)", pick(col2, kcfg2, "Fast"), None)
check("Time: The Land Before Time leads, Hard Time is not taken", pick(col2, kcfg2, "Time"), None)
check("Pottr: five letters, fuzzy allowed but under the floor, a miss", pick(col2, kcfg2, "Pottr"), None)
check("Harry Poter still reaches Harry Potter by the fuzzy stage", pick(col2, kcfg2, "Harry Poter"), 1241)
col3, _ = build("Collection_name", [(1, 0, 0.5, "Bond Girls Collection"), (2, 0, 0.4, "Agent Bond Collection"),
                                     (3, 50, 1.0, "Batman Collection"), (4, 3, 1.0, "Spider Collection")])
check("two collections at 0 credits: ambiguous, popularity alone does not pick", pick(col3, kcfg2, "Bond"), None)
check("a franchise word alone is not answered by the word stage",
      col3.lookup("collection", None, 73.5, None, 5)["stage"] != "word", True)

# 4. The build SQL of each strategy.
class Cur:
    def __init__(self):
        self.sql = None

    def execute(self, sql, args=None):
        self.sql = sql

    def __iter__(self):
        return iter(())

    def close(self):
        pass


class Conn:
    def __init__(self):
        self.cur = Cur()

    def cursor(self, *_):
        return self.cur


for typ, want_votes, want_pop in (("Company_name", "COALESCE(m.`MOVIE_COUNT`, 0) + COALESCE(m.`SERIE_COUNT`, 0)", "COALESCE(m.`POPULARITY`, 0)"),
                                  ("Network_name", "COALESCE(m.`SERIE_COUNT`, 0)", None),
                                  ("Collection_name", "COALESCE(m.`MOVIE_COUNT`, 0) + COALESCE(m.`SERIE_COUNT`, 0)", "COALESCE(m.`POPULARITY`, 0)")):
    c = Conn()
    tl.build_from_db(c, LEX[typ])
    check(f"{typ} build sums its credits", want_votes in c.cur.sql, True)
    check(f"{typ} build reads popularity only where it exists", ("POPULARITY" in c.cur.sql), want_pop is not None)

# 4b. FASTAPI-TEXT2SQL-450: a brand name alone names the studio people mean by it, over the
#     stripped-exact match ("Disney Television Animation" folds to "disney") and over a company
#     literally named after the word ("Fox", 5 credits); a full name still searches as usual.
brand, bcfg = build("Company_name", [
    (2, 357, 6.4, "Walt Disney Pictures"), (3166, 1042, 1.5, "Walt Disney Productions"),
    (3475, 261, 3.1, "Disney Television Animation"), (240533, 79, 3.4, "Disney Channel"),
    (25, 1621, 2.0, "20th Century Fox"), (5488, 1041, 1.0, "Fox Film Corporation"), (5924, 5, 0.1, "Fox"),
    (1957, 657, 2.0, "Warner Bros. Television"), (174, 3104, 3.0, "Warner Bros. Pictures"),
    (21, 2859, 2.0, "Metro-Goldwyn-Mayer"), (2230, 203, 1.0, "MGM Television"), (236503, 1, 0.1, "MGM"),
])
for mention, want in (("Disney", 2), ("the Disney", 2), ("Walt Disney", 2), ("Fox", 25), ("MGM", 21),
                      ("Warner", 174), ("Disney Channel", 240533), ("MGM Television", 2230),
                      ("Fox Film Corporation", 5488)):
    check(f"brand '{mention}'", pick(brand, bcfg, mention), want)
check("brand ids exist in the brand list", sorted(set(bcfg.get("lexicon_brands", {}).values())), [2, 21, 25, 174])

# 5. Titles are untouched: no strip words, lookup is search.
mv = next(s for s in CFG["Movie_title"] if s.get("search_mode") == "lexicon")
check("movie lexicon declares no strip words", mv.get("lexicon_strip_words"), None)

# 6. Companies and networks left ChromaDB on 2026-11-07: the lexicon is their only strategy, and
#    main.py must not reopen the collections (get_or_create would recreate them empty).
for typ in ("Company_name", "Network_name"):
    check(f"{typ} has the lexicon as only strategy", [s.get("search_mode") for s in CFG[typ]], ["lexicon"])
with open(os.path.join(RACINE, "main.py"), encoding="utf-8") as f:
    _main = f.read()
_names = _main[_main.index("_collection_names = ["):_main.index("]", _main.index("_collection_names = ["))]
_listed = [ln.strip().strip('",') for ln in _names.splitlines() if ln.strip().startswith('"')]
check("main.py no longer opens companies or networks", sorted({"companies", "networks"} & set(_listed)), [])

print(f"\n{'OK' if not FAILED else f'{FAILED} FAILED'}")
sys.exit(1 if FAILED else 0)
