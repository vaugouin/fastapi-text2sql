"""The Wikipedia block of one entity, as data, for a front that draws it on its own pages.

The entity endpoints already serve ``wikipedia_content`` for a client outside this stack:
links rewritten as article URLs, English when the requested language has no article. A web
front that has a page for every movie, person and series needs the opposite: the Markdown as
the crawler wrote it, plus the map that says which link stays on the site, and the requested
language only, so that a French page never shows English prose under a French heading.

This module is that second reading, keyed on the Wikidata identifier like the block it
feeds. It returns data only; the Markdown renderer and the wording stay in the front.

Rules kept from the front it replaces, because a visitor sees them:

- The link map names a target title only when the front must not link it to Wikipedia: a
  person, movie or series of the read model (tested in that order) maps to its page, a date
  link or a red link maps to None (the words stay, the link goes). Any other title is absent
  from the map and links to its article.
- Mentions: ``forward`` is what the article links to, in the order of first appearance, 60
  per kind; ``backward`` is what links to the entity, most popular first, 40 per kind, read
  from at most 20,000 source pages (a country is linked from hundreds of thousands of pages).
  Each row carries the full count of its kind in TOTAL, so the front can say "and 12 more".
  The same rules live in main.py (_wikipedia_mention_collections): change both together.
- A page deleted from Wikipedia or unlinked from its Wikidata item (PAGE_EXISTS = 0) is never
  credited: the link would be dead.

No LLM call, no cache, no write.
"""

import re

_QID = re.compile(r"^Q[0-9]+$")
_IN_CHUNK = 500

FORWARD_LIMIT = 60
BACKWARD_LIMIT = 40
BACKWARD_SOURCE_CAP = 20000

# Person first, then movie, then series: the order the Wikidata block uses too, so one QID
# leads to the same page from both blocks.
_LINK_TARGETS = (
    ("person", "T_WC_T2S_PERSON", "ID_PERSON"),
    ("movie", "T_WC_T2S_MOVIE", "ID_MOVIE"),
    ("serie", "T_WC_T2S_SERIE", "ID_SERIE"),
)


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _stamp(value) -> str:
    """A TIM_UPDATED as ``YYYY-MM-DD HH:MM:SS``, the form the front has always printed."""
    if value is None:
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value).strip()


def fetch_sections(cursor, qid, lang):
    """Sections of the article in ``lang`` only: ``(sections, updated_at)``.

    A section the crawler has converted carries its Markdown (``format`` "md") and its
    footnotes; one it has not carries plain text (``format`` "text"), so a page can mix both.
    ``display_order`` is served because footnotes and mentions are keyed on it.
    ``updated_at`` is served per section because a front that hides some of them (the
    reference and "see also" sections) dates the block from the ones it shows.
    """
    cursor.execute(
        "SELECT TITLE, CONTENT, CONTENT_MD, DISPLAY_ORDER, TIM_UPDATED "
        "FROM T_WC_WIKIPEDIA_PAGE_LANG_SECTION "
        "WHERE ID_WIKIDATA = %s AND LANG = %s AND COALESCE(DELETED, 0) = 0 "
        "ORDER BY DISPLAY_ORDER ASC",
        (qid, lang),
    )
    rows = list(cursor.fetchall())
    updated_at = ""
    has_md = False
    for row in rows:
        stamp = _stamp(row["TIM_UPDATED"])
        if stamp > updated_at:
            updated_at = stamp
        if _text(row["CONTENT_MD"]):
            has_md = True
    references = {}
    if has_md:
        cursor.execute(
            "SELECT SECTION_DISPLAY_ORDER, LABEL, URL, TITLE, REFERENCE_TEXT "
            "FROM T_WC_WIKIPEDIA_PAGE_LANG_REFERENCE "
            "WHERE ID_WIKIDATA = %s AND LANG = %s "
            "ORDER BY SECTION_DISPLAY_ORDER ASC, DISPLAY_ORDER ASC",
            (qid, lang),
        )
        for ref in cursor.fetchall():
            references.setdefault(int(ref["SECTION_DISPLAY_ORDER"]), []).append({
                "label": ref["LABEL"], "url": ref["URL"], "title": ref["TITLE"], "text": ref["REFERENCE_TEXT"],
            })
    sections = []
    for row in rows:
        order = int(row["DISPLAY_ORDER"] or 0)
        md = _text(row["CONTENT_MD"])
        if md:
            sections.append({"title": _text(row["TITLE"]), "display_order": order, "format": "md",
                             "content": md, "references": references.get(order, []),
                             "updated_at": _stamp(row["TIM_UPDATED"])})
        else:
            sections.append({"title": _text(row["TITLE"]), "display_order": order, "format": "text",
                             "content": _text(row["CONTENT"]), "references": [],
                             "updated_at": _stamp(row["TIM_UPDATED"])})
    return sections, updated_at


def fetch_link_map(cursor, qid, lang) -> dict:
    """Where the internal links of the article must not go to Wikipedia.

    ``target title -> {"type", "id"}`` for a record of the read model, ``-> None`` for a date
    or a red link. A title absent from the map links to its Wikipedia article.
    """
    cursor.execute(
        "SELECT DISTINCT TARGET_TITLE, IS_DATE, IS_REDLINK, TARGET_ID_WIKIDATA "
        "FROM T_WC_WIKIPEDIA_PAGE_LANG_LINK WHERE ID_WIKIDATA = %s AND LANG = %s",
        (qid, lang),
    )
    links = {}
    titles_by_qid = {}
    for row in cursor.fetchall():
        title = "" if row["TARGET_TITLE"] is None else str(row["TARGET_TITLE"])
        if int(row["IS_DATE"] or 0) or int(row["IS_REDLINK"] or 0):
            links[title] = None
        elif _QID.match(_text(row["TARGET_ID_WIKIDATA"])):
            titles_by_qid.setdefault(row["TARGET_ID_WIKIDATA"], []).append(title)
    for kind, table, id_col in _LINK_TARGETS:
        pending = list(titles_by_qid)
        if not pending:
            break
        for start in range(0, len(pending), _IN_CHUNK):
            chunk = pending[start:start + _IN_CHUNK]
            marks = ",".join(["%s"] * len(chunk))
            cursor.execute(
                f"SELECT ID_WIKIDATA, {id_col} AS ID FROM {table} WHERE ID_WIKIDATA IN ({marks}) ORDER BY {id_col} ASC",
                tuple(chunk),
            )
            for row in cursor.fetchall():
                target = row["ID_WIKIDATA"]
                if target not in titles_by_qid or not row["ID"] or int(row["ID"]) <= 0:
                    continue
                for title in titles_by_qid.pop(target):
                    # A title already marked as a date or a red link keeps that mark.
                    if title not in links:
                        links[title] = {"type": kind, "id": int(row["ID"])}
    return links


def fetch_page(cursor, qid, lang) -> dict | None:
    """Title and URL of the article in ``lang``, or None when there is none to credit."""
    cursor.execute(
        "SELECT WIKIPEDIA_PAGE_TITLE, WIKIPEDIA_PAGE_URL FROM T_WC_WIKIPEDIA_PAGE_LANG "
        "WHERE ID_WIKIDATA = %s AND LANG = %s AND PAGE_EXISTS = 1",
        (qid, lang),
    )
    row = cursor.fetchone()
    if not row:
        return None
    title = _text(row["WIKIPEDIA_PAGE_TITLE"])
    url = _text(row["WIKIPEDIA_PAGE_URL"])
    if not title and not url:
        return None
    return {"lang": lang, "title": title, "url": url}


def fetch_mentions(cursor, qid, lang, direction) -> list:
    """Persons, movies and series linked with the entity through its article.

    Rows carry KIND, ID, LABEL, YEAR1, YEAR2 and TOTAL (the full count of the kind), the
    exact columns the front's mention renderer reads.
    """
    forward = direction == "forward"
    limit = FORWARD_LIMIT if forward else BACKWARD_LIMIT
    if forward:
        source = ("SELECT TARGET_ID_WIKIDATA AS QID, MIN(SECTION_DISPLAY_ORDER*100000+DISPLAY_ORDER) AS SORTKEY "
                  "FROM T_WC_WIKIPEDIA_PAGE_LANG_LINK "
                  "WHERE ID_WIKIDATA = %s AND LANG = %s AND TARGET_ID_WIKIDATA IS NOT NULL "
                  "AND TARGET_ID_WIKIDATA <> %s AND IS_DATE = 0 GROUP BY TARGET_ID_WIKIDATA")
    else:
        source = ("SELECT DISTINCT ID_WIKIDATA AS QID, 0 AS SORTKEY FROM T_WC_WIKIPEDIA_PAGE_LANG_LINK "
                  f"WHERE TARGET_ID_WIKIDATA = %s AND LANG = %s AND ID_WIKIDATA <> %s LIMIT {BACKWARD_SOURCE_CAP}")
    french = lang == "fr"
    kinds = (
        ("person", "p", "T_WC_T2S_PERSON", "ID_PERSON", "p.PERSON_NAME", "p.BIRTH_YEAR", "p.DEATH_YEAR"),
        ("movie", "m", "T_WC_T2S_MOVIE", "ID_MOVIE",
         "COALESCE(NULLIF(m.MOVIE_TITLE_FR,''),m.MOVIE_TITLE)" if french else "m.MOVIE_TITLE", "m.RELEASE_YEAR", "NULL"),
        ("serie", "se", "T_WC_T2S_SERIE", "ID_SERIE",
         "COALESCE(NULLIF(se.SERIE_TITLE_FR,''),se.SERIE_TITLE)" if french else "se.SERIE_TITLE", "se.FIRST_AIR_YEAR", "NULL"),
    )
    parts = []
    params = []
    for kind, alias, table, id_col, label, year1, year2 in kinds:
        order = "x.SORTKEY" if forward else f"{alias}.POPULARITY DESC"
        parts.append(
            f"(SELECT '{kind}' AS KIND, {alias}.{id_col} AS ID, {label} AS LABEL, {year1} AS YEAR1, {year2} AS YEAR2, "
            f"COUNT(*) OVER () AS TOTAL FROM ({source}) x INNER JOIN {table} {alias} ON {alias}.ID_WIKIDATA = x.QID "
            f"WHERE COALESCE({alias}.DELETED,0) = 0 AND COALESCE({alias}.ADULT,0) = 0 "
            f"ORDER BY {order}, {alias}.{id_col} LIMIT {int(limit)})"
        )
        params.extend((qid, lang, qid))
    cursor.execute(" UNION ALL ".join(parts), tuple(params))
    rows = []
    for row in cursor.fetchall():
        rows.append({
            "KIND": row["KIND"], "ID": int(row["ID"]), "LABEL": _text(row["LABEL"]),
            "YEAR1": None if row["YEAR1"] is None else int(row["YEAR1"]),
            "YEAR2": None if row["YEAR2"] is None else int(row["YEAR2"]),
            "TOTAL": int(row["TOTAL"] or 0),
        })
    return rows


def fetch_block(cursor, qid, ui_language="en") -> dict:
    """Everything the "Wikipedia" block of an entity page shows, for one QID.

    Args:
        cursor: A dictionary cursor on the application database.
        qid: The Wikidata item identifier (``Q...``), already validated.
        ui_language: ``en`` or ``fr``. No fallback to another language.

    Returns:
        ``id_wikidata``, ``ui_language``, ``sections``, ``updated_at`` (the latest section
        update, "" without section), ``links`` (empty unless a section is Markdown),
        ``page`` (or None) and ``mentions`` (``forward`` and ``backward`` row lists).
    """
    lang = "fr" if str(ui_language or "").lower().startswith("fr") else "en"
    sections, updated_at = fetch_sections(cursor, qid, lang)
    has_md = any(section["format"] == "md" for section in sections)
    return {
        "id_wikidata": qid,
        "ui_language": lang,
        "sections": sections,
        "updated_at": updated_at,
        # The map only serves the Markdown renderer: a page of plain-text sections skips it.
        "links": fetch_link_map(cursor, qid, lang) if has_md else {},
        "page": fetch_page(cursor, qid, lang),
        "mentions": {
            "forward": fetch_mentions(cursor, qid, lang, "forward"),
            "backward": fetch_mentions(cursor, qid, lang, "backward"),
        },
    }
