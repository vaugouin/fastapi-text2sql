"""Wikidata statements of one entity, as data, for a front that draws the "Wikidata" block.

The web front used to read the raw Wikidata tables itself to print, under every entity page,
all the statements of the entity grouped by property, with their qualifiers. This module is
that read, moved behind the API so that a front holds no database account. It returns data
only: labels, typed values and the local entity a value points to; the wording, the links
and the date format stay in the front.

Two sources, as in the front it replaces:

- ``v2``: T_WC_WIKIDATA_STATEMENT with its six typed value tables and its qualifiers.
- ``v1``: the older item-to-item view V_WIKIDATA_ITEM_PROPERTY, used only when the entity
  has no V2 statement at all (movements and technical formats, for instance, are not
  imported by the V2 crawler). It carries item values only, and no qualifier.

Rules kept from the front, because a visitor sees them:

- A statement of rank ``deprecated`` is never served: Wikidata holds the value for false.
- Statements come in the order external identifiers last, then property label, then the
  order of the claims. The caller groups consecutive rows of one property.
- A value that points to a person, a movie or a series of the read model carries
  ``entity`` (type and id), tested in that order, so the front can link to its own page.
- ``updated_min`` / ``updated_max`` span every statement read, including those whose value
  turned out empty.

A server may hold the read model without the statement store, which is far larger: the public
demo copies the media resources only. A missing table (MariaDB error 1146) then reads as
nothing recorded, so the block is empty and the page stands. Any other database error is
raised, because an empty block would hide a real failure. (2026-12-22: about 17,000 errors 500
a day on that server before this rule.)

No LLM call, no cache, no write.
"""

import re
from decimal import Decimal

_QID = re.compile(r"^Q[0-9]+$")
_PID = re.compile(r"^P[0-9]+$")
_LANG = re.compile(r"^[a-z]{2,3}$")

# IN lists are cut at this size: an award ceremony or a long-running series reaches several
# thousand distinct item values, and one statement must stay well under max_allowed_packet.
_IN_CHUNK = 500

# Person first, then movie, then series: the order the front tested them in, kept so that a
# QID carried by two tables (a rare import leftover) resolves to the same page as before.
_T2S_ENTITIES = (
    ("person", "T_WC_T2S_PERSON", "ID_PERSON", "PERSON_NAME"),
    ("movie", "T_WC_T2S_MOVIE", "ID_MOVIE", "MOVIE_TITLE"),
    ("serie", "T_WC_T2S_SERIE", "ID_SERIE", "SERIE_TITLE"),
)

_V2_LABEL_TABLES = (
    "T_WC_WIKIDATA_MOVIE",
    "T_WC_WIKIDATA_SERIE",
    "T_WC_WIKIDATA_PERSON",
    "T_WC_WIKIDATA_ITEM",
)

# Label fallbacks of the V1 block for an item the V1 item cache does not know.
_V1_LABEL_FALLBACKS = (
    ("T_WC_WIKIDATA_PERSON_V1", "NAME"),
    ("T_WC_WIKIDATA_MOVIE_V1", "TITLE"),
    ("T_WC_WIKIDATA_SERIE_V1", "TITLE"),
)


def is_qid(value) -> bool:
    """True when ``value`` is a Wikidata item identifier (``Q42``)."""
    return bool(_QID.match(str(value or "")))


def parse_excluded_properties(value) -> list:
    """Turn ``"P915, p840"`` into ``["P915", "P840"]``, dropping anything that is not a P-id."""
    out = []
    for part in str(value or "").split(","):
        pid = part.strip().upper()
        if pid and _PID.match(pid) and pid not in out:
            out.append(pid)
    return out


def _text(value) -> str:
    """Trimmed string of a column value, ``""`` for NULL."""
    if value is None:
        return ""
    return str(value).strip()


def _amount(value) -> str:
    """A quantity amount as the database prints it, never as a float.

    The amount is a DECIMAL: left as a number it would be rounded on the way out, and
    1895.000 must reach the front as the digits Wikidata stored.
    """
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value).strip()


def _stamp(value) -> str:
    """A TIM_UPDATED as ``YYYY-MM-DD HH:MM:SS``, the form the front has always printed."""
    if value is None:
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value).strip()


_MISSING_TABLE_LOGGED = set()


def _or_if_table_missing(read, default):
    """What ``read()`` returns, or ``default`` when a table it reads does not exist (error 1146).

    Any other error is raised. The absence is printed once per table, not once per request,
    and is not remembered: the block fills up by itself, with no restart, once the table is there.
    """
    try:
        return read()
    except Exception as exc:
        if not exc.args or exc.args[0] != 1146:
            raise
        message = str(exc.args[1]) if len(exc.args) > 1 else str(exc)
        if message not in _MISSING_TABLE_LOGGED:
            _MISSING_TABLE_LOGGED.add(message)
            print(f"/wikidata: {message}; served as nothing recorded")
        return default


def _chunks(values):
    values = list(values)
    for start in range(0, len(values), _IN_CHUNK):
        yield values[start:start + _IN_CHUNK]


def _fetch_t2s_entities(cursor, qids) -> dict:
    """Map each QID that is a person, movie or series of the read model to its page.

    Returns ``qid -> {"type", "id", "label"}``. The label is the read-model name and may be
    empty; the caller then looks for a Wikidata label but keeps the entity link.
    """
    found = {}
    pending = [q for q in dict.fromkeys(qids) if is_qid(q)]
    for kind, table, id_col, name_col in _T2S_ENTITIES:
        if not pending:
            break
        for chunk in _chunks(pending):
            marks = ",".join(["%s"] * len(chunk))
            cursor.execute(
                f"SELECT ID_WIKIDATA, {id_col} AS ID, {name_col} AS LABEL FROM {table} "
                f"WHERE ID_WIKIDATA IN ({marks}) ORDER BY {id_col} ASC",
                tuple(chunk),
            )
            for row in cursor.fetchall():
                qid = row["ID_WIKIDATA"]
                if qid in found or not row["ID"] or int(row["ID"]) <= 0:
                    continue
                found[qid] = {"type": kind, "id": int(row["ID"]), "label": _text(row["LABEL"])}
        pending = [q for q in pending if q not in found]
    return found


def _fetch_v2_labels(cursor, qids, lang) -> dict:
    """Label of each QID from the V2 entity tables: the interface language, else English."""
    labels = {}
    pending = [q for q in dict.fromkeys(qids) if is_qid(q)]
    use_lang = lang != "en" and bool(_LANG.match(lang))
    for table in _V2_LABEL_TABLES:
        if not pending:
            break
        for chunk in _chunks(pending):
            marks = ",".join(["%s"] * len(chunk))
            if use_lang:
                # JSON_EXTRACT renders a JSON null as the text 'null': it is not a label.
                select = "COALESCE(NULLIF(JSON_UNQUOTE(JSON_EXTRACT(LABELS_JSON, %s)), 'null'), LABEL_EN)"
                params = (f'$."{lang}"', *chunk)
            else:
                select = "LABEL_EN"
                params = tuple(chunk)
            cursor.execute(
                f"SELECT ID_WIKIDATA, {select} AS LBL FROM {table} "
                f"WHERE ID_WIKIDATA IN ({marks}) AND DELETED = 0",
                params,
            )
            for row in cursor.fetchall():
                label = _text(row["LBL"])
                if label and label != "null" and row["ID_WIKIDATA"] not in labels:
                    labels[row["ID_WIKIDATA"]] = label
        pending = [q for q in pending if q not in labels]
    return labels


def fetch_instance_of(cursor, qid, lang) -> dict | None:
    """The main class (P31) of an entity, with its label, or None when it has none.

    Read on the statement table, which covers every entity whatever table holds its labels
    (a broadcast ceremony lives with the series, not with the items). ``preferred`` first,
    then the order of the claims. The class label is read on the item table only: widening
    it to the movie, series and person tables would print a film title as a class for the
    few entities whose QID designates a work.
    """
    cursor.execute(
        "SELECT iv.ID_ITEM FROM T_WC_WIKIDATA_STATEMENT st "
        "INNER JOIN T_WC_WIKIDATA_ITEM_VALUE iv ON iv.ID_STATEMENT = st.ID_STATEMENT "
        "WHERE st.ID_WIKIDATA = %s AND st.ID_PROPERTY = 'P31' "
        "AND (st.`RANK` IS NULL OR st.`RANK` <> 'deprecated') "
        "ORDER BY (st.`RANK` = 'preferred') DESC, st.ID_STATEMENT ASC LIMIT 1",
        (qid,),
    )
    row = cursor.fetchone()
    class_id = _text(row["ID_ITEM"]) if row else ""
    if not class_id:
        return None
    if not _LANG.match(lang):
        lang = "en"
    cursor.execute(
        "SELECT COALESCE(JSON_UNQUOTE(JSON_EXTRACT(LABELS_JSON, %s)), "
        "JSON_UNQUOTE(JSON_EXTRACT(LABELS_JSON, '$.en')), NULLIF(LABEL_EN, '')) AS LBL "
        "FROM T_WC_WIKIDATA_ITEM WHERE ID_WIKIDATA = %s LIMIT 1",
        (f"$.{lang}", class_id),
    )
    row = cursor.fetchone()
    label = _text(row["LBL"]) if row else ""
    if not label:
        # About a third of the French class labels still come from the V1 item cache, for
        # the classes the V2 crawler does not import.
        for candidate in dict.fromkeys((lang, "en")):
            cursor.execute(
                "SELECT LABEL FROM T_WC_WIKIDATA_ITEM_V1 WHERE ID_WIKIDATA = %s AND LANG = %s LIMIT 1",
                (class_id, candidate),
            )
            row = cursor.fetchone()
            label = _text(row["LABEL"]) if row else ""
            if label:
                break
    return {"id": class_id, "label": label}


def _typed_value(row, prefix, property_formatter="") -> dict | None:
    """One typed value from a statement or qualifier row, or None when it is empty.

    ``prefix`` is ``V_`` for a statement and ``QV_`` for a qualifier: both queries alias the
    six value tables the same way.
    """
    kind = _text(row.get("VALUE_TYPE"))
    if kind == "item":
        item = _text(row.get(prefix + "ITEM_ID"))
        return {"type": "item", "id": item} if item else None
    if kind == "string":
        text = _text(row.get(prefix + "STRING"))
        return {"type": "string", "text": text} if text else None
    if kind == "external_id":
        text = _text(row.get(prefix + "EXTERNAL_ID"))
        if not text:
            return None
        formatter = _text(row.get(prefix + "EXTERNAL_FORMATTER_URL")) or property_formatter
        return {"type": "external_id", "text": text, "formatter_url": formatter}
    if kind == "media":
        name = _text(row.get(prefix + "MEDIA_FILE_NAME"))
        if not name:
            return None
        return {"type": "media", "file_name": name, "page_url": _text(row.get(prefix + "MEDIA_PAGE_URL"))}
    if kind == "time":
        raw = _text(row.get(prefix + "TIME_RAW"))
        year = row.get(prefix + "TIME_YEAR")
        if not raw and not year:
            return None
        return {
            "type": "time",
            "raw": raw,
            "year": int(year or 0),
            "month": int(row.get(prefix + "TIME_MONTH") or 0),
            "day": int(row.get(prefix + "TIME_DAY") or 0),
            "precision": int(row.get(prefix + "TIME_PRECISION") or 0),
        }
    if kind == "quantity":
        display = _text(row.get(prefix + "QUANTITY_DISPLAY"))
        amount = _amount(row.get(prefix + "QUANTITY_AMOUNT"))
        if not display and not amount:
            return None
        return {
            "type": "quantity",
            "display": display,
            "amount": amount,
            "unit_id": _text(row.get(prefix + "QUANTITY_UNIT")),
            "unit_label": "",
        }
    return None


def _fetch_v2(cursor, qid, lang, excluded):
    """Statements of the V2 store: ``(properties, updated_min, updated_max)``."""
    cursor.execute(
        """
        SELECT q.ID_STATEMENT, q.ID_QUALIFIER_PROPERTY, q.VALUE_TYPE,
               pmq.PROPERTY_LABEL AS QUAL_PROPERTY_LABEL,
               qiv.ID_ITEM AS QV_ITEM_ID,
               qsv.VALUE_STRING AS QV_STRING,
               qev.VALUE_EXTERNAL_ID AS QV_EXTERNAL_ID, qev.FORMATTER_URL AS QV_EXTERNAL_FORMATTER_URL,
               qmv.FILE_NAME AS QV_MEDIA_FILE_NAME, qmv.FILE_PAGE_URL AS QV_MEDIA_PAGE_URL,
               qtv.RAW_TIME_VALUE AS QV_TIME_RAW, qtv.YEAR_VALUE AS QV_TIME_YEAR, qtv.MONTH_VALUE AS QV_TIME_MONTH,
               qtv.DAY_VALUE AS QV_TIME_DAY, qtv.TIME_PRECISION AS QV_TIME_PRECISION,
               qqv.AMOUNT AS QV_QUANTITY_AMOUNT, qqv.UNIT_ID_WIKIDATA AS QV_QUANTITY_UNIT, qqv.DISPLAY_VALUE AS QV_QUANTITY_DISPLAY
        FROM T_WC_WIKIDATA_STATEMENT_QUALIFIER q
        INNER JOIN T_WC_WIKIDATA_STATEMENT s ON q.ID_STATEMENT = s.ID_STATEMENT
        LEFT JOIN T_WC_WIKIDATA_PROPERTY_METADATA pmq ON q.ID_QUALIFIER_PROPERTY = pmq.ID_PROPERTY
        LEFT JOIN T_WC_WIKIDATA_QUALIFIER_ITEM_VALUE qiv ON q.ID_STATEMENT_QUALIFIER = qiv.ID_STATEMENT_QUALIFIER
        LEFT JOIN T_WC_WIKIDATA_QUALIFIER_STRING_VALUE qsv ON q.ID_STATEMENT_QUALIFIER = qsv.ID_STATEMENT_QUALIFIER
        LEFT JOIN T_WC_WIKIDATA_QUALIFIER_EXTERNAL_ID_VALUE qev ON q.ID_STATEMENT_QUALIFIER = qev.ID_STATEMENT_QUALIFIER
        LEFT JOIN T_WC_WIKIDATA_QUALIFIER_MEDIA_VALUE qmv ON q.ID_STATEMENT_QUALIFIER = qmv.ID_STATEMENT_QUALIFIER
        LEFT JOIN T_WC_WIKIDATA_QUALIFIER_TIME_VALUE qtv ON q.ID_STATEMENT_QUALIFIER = qtv.ID_STATEMENT_QUALIFIER
        LEFT JOIN T_WC_WIKIDATA_QUALIFIER_QUANTITY_VALUE qqv ON q.ID_STATEMENT_QUALIFIER = qqv.ID_STATEMENT_QUALIFIER
        WHERE s.ID_WIKIDATA = %s
          AND s.DELETED = 0 AND q.DELETED = 0
          AND (s.`RANK` IS NULL OR s.`RANK` <> 'deprecated')
        ORDER BY q.ID_STATEMENT, q.DISPLAY_ORDER, q.ID_STATEMENT_QUALIFIER
        """,
        (qid,),
    )
    qualifiers = {}
    for row in cursor.fetchall():
        value = _typed_value(row, "QV_")
        if value is None:
            continue
        pid = _text(row["ID_QUALIFIER_PROPERTY"])
        # Not "label": an item qualifier already carries the label of its item under that key.
        value["property"] = pid
        value["property_label"] = _text(row["QUAL_PROPERTY_LABEL"]) or pid
        qualifiers.setdefault(int(row["ID_STATEMENT"]), []).append(value)

    sql = """
        SELECT s.ID_STATEMENT, s.ID_PROPERTY, s.VALUE_TYPE, s.TIM_UPDATED,
               pm.PROPERTY_LABEL, pm.FORMATTER_URL AS PROPERTY_FORMATTER_URL,
               iv.ID_ITEM AS V_ITEM_ID,
               sv.VALUE_STRING AS V_STRING,
               ev.VALUE_EXTERNAL_ID AS V_EXTERNAL_ID, ev.FORMATTER_URL AS V_EXTERNAL_FORMATTER_URL,
               mv.FILE_NAME AS V_MEDIA_FILE_NAME, mv.FILE_PAGE_URL AS V_MEDIA_PAGE_URL,
               tv.RAW_TIME_VALUE AS V_TIME_RAW, tv.YEAR_VALUE AS V_TIME_YEAR, tv.MONTH_VALUE AS V_TIME_MONTH,
               tv.DAY_VALUE AS V_TIME_DAY, tv.TIME_PRECISION AS V_TIME_PRECISION,
               qv.AMOUNT AS V_QUANTITY_AMOUNT, qv.UNIT_ID_WIKIDATA AS V_QUANTITY_UNIT, qv.DISPLAY_VALUE AS V_QUANTITY_DISPLAY
        FROM T_WC_WIKIDATA_STATEMENT s
        LEFT JOIN T_WC_WIKIDATA_PROPERTY_METADATA pm ON s.ID_PROPERTY = pm.ID_PROPERTY
        LEFT JOIN T_WC_WIKIDATA_ITEM_VALUE iv ON s.ID_STATEMENT = iv.ID_STATEMENT
        LEFT JOIN T_WC_WIKIDATA_STRING_VALUE sv ON s.ID_STATEMENT = sv.ID_STATEMENT
        LEFT JOIN T_WC_WIKIDATA_EXTERNAL_ID_VALUE ev ON s.ID_STATEMENT = ev.ID_STATEMENT
        LEFT JOIN T_WC_WIKIDATA_MEDIA_VALUE mv ON s.ID_STATEMENT = mv.ID_STATEMENT
        LEFT JOIN T_WC_WIKIDATA_TIME_VALUE tv ON s.ID_STATEMENT = tv.ID_STATEMENT
        LEFT JOIN T_WC_WIKIDATA_QUANTITY_VALUE qv ON s.ID_STATEMENT = qv.ID_STATEMENT
        WHERE s.ID_WIKIDATA = %s
          AND s.DELETED = 0
          AND (s.`RANK` IS NULL OR s.`RANK` <> 'deprecated')
    """
    params = [qid]
    if excluded:
        sql += " AND s.ID_PROPERTY NOT IN (" + ",".join(["%s"] * len(excluded)) + ")"
        params.extend(excluded)
    sql += (" ORDER BY CASE WHEN s.VALUE_TYPE = 'external_id' THEN 1 ELSE 0 END, "
            "COALESCE(pm.PROPERTY_LABEL, s.ID_PROPERTY), s.DISPLAY_ORDER, s.ID_STATEMENT")
    cursor.execute(sql, tuple(params))

    properties = []
    updated_min = ""
    updated_max = ""
    for row in cursor.fetchall():
        stamp = _stamp(row["TIM_UPDATED"])
        if not updated_min or stamp < updated_min:
            updated_min = stamp
        if not updated_max or stamp > updated_max:
            updated_max = stamp
        value = _typed_value(row, "V_", _text(row["PROPERTY_FORMATTER_URL"]))
        if value is None:
            continue
        value["qualifiers"] = qualifiers.get(int(row["ID_STATEMENT"]), [])
        pid = _text(row["ID_PROPERTY"])
        # Consecutive rows only: two properties that share a label interleave in this order,
        # and the block has always opened a new line at each change of property.
        if not properties or properties[-1]["id"] != pid:
            properties.append({"id": pid, "label": _text(row["PROPERTY_LABEL"]) or pid, "values": []})
        properties[-1]["values"].append(value)

    # One batch for every item named by a value, a qualifier or a unit, where the front ran
    # up to seven queries per value.
    qids = []
    for prop in properties:
        for value in prop["values"]:
            for part in (value, *value["qualifiers"]):
                if part["type"] == "item":
                    qids.append(part["id"])
            # A unit of "1" means "no unit". Qualifier quantities never showed their unit.
            if value["type"] == "quantity" and not value["display"] and value["unit_id"].upper() != "1":
                qids.append(value["unit_id"])
    entities = _fetch_t2s_entities(cursor, qids)
    labels = _fetch_v2_labels(cursor, [q for q in qids if not (entities.get(q) or {}).get("label")], lang)

    def _resolve(target):
        entity = entities.get(target)
        label = (entity or {}).get("label") or labels.get(target, "")
        return label, ({"type": entity["type"], "id": entity["id"]} if entity else None)

    for prop in properties:
        for value in prop["values"]:
            for part in (value, *value["qualifiers"]):
                if part["type"] == "item":
                    part["label"], part["entity"] = _resolve(part["id"])
            if value["type"] == "quantity" and value["unit_id"]:
                value["unit_label"] = _resolve(value["unit_id"])[0]
    return properties, updated_min, updated_max


def _fetch_v1(cursor, qid, lang, excluded):
    """Item-to-item statements of the V1 view: ``(properties, updated_min, updated_max)``."""
    if not _LANG.match(lang):
        lang = "en"
    sql = """
        SELECT v.ID_PROPERTY, p.LABEL AS PROPERTY_LABEL, v.ID_ITEM,
               COALESCE(NULLIF(il.LABEL, ''), ie.LABEL) AS ITEM_LABEL, v.TIM_UPDATED
        FROM V_WIKIDATA_ITEM_PROPERTY v
        LEFT JOIN T_WC_WIKIDATA_ITEM_V1 il ON v.ID_ITEM = il.ID_WIKIDATA AND il.LANG = %s
        LEFT JOIN T_WC_WIKIDATA_ITEM_V1 ie ON v.ID_ITEM = ie.ID_WIKIDATA AND ie.LANG = 'en'
        LEFT JOIN T_WC_WIKIDATA_PROPERTY p ON v.ID_PROPERTY = p.ID_PROPERTY
        WHERE v.ID_WIKIDATA = %s
    """
    params = [lang, qid]
    if excluded:
        sql += " AND v.ID_PROPERTY NOT IN (" + ",".join(["%s"] * len(excluded)) + ")"
        params.extend(excluded)
    sql += " ORDER BY PROPERTY_LABEL, v.DISPLAY_ORDER"
    cursor.execute(sql, tuple(params))
    rows = list(cursor.fetchall())

    properties = []
    updated_min = ""
    updated_max = ""
    for row in rows:
        stamp = _stamp(row["TIM_UPDATED"])
        if not updated_min or stamp < updated_min:
            updated_min = stamp
        if not updated_max or stamp > updated_max:
            updated_max = stamp
        pid = _text(row["ID_PROPERTY"])
        if not properties or properties[-1]["id"] != pid:
            # No fallback to the P-id here: the V1 block has always printed an empty label.
            properties.append({"id": pid, "label": _text(row["PROPERTY_LABEL"]), "values": []})
        properties[-1]["values"].append({
            "type": "item", "id": _text(row["ID_ITEM"]), "label": _text(row["ITEM_LABEL"]),
            "entity": None, "qualifiers": [],
        })

    values = [value for prop in properties for value in prop["values"]]
    entities = _fetch_t2s_entities(cursor, [value["id"] for value in values])
    for value in values:
        entity = entities.get(value["id"])
        if entity:
            value["entity"] = {"type": entity["type"], "id": entity["id"]}
            if entity["label"]:
                value["label"] = entity["label"]
    for table, column in _V1_LABEL_FALLBACKS:
        missing = list(dict.fromkeys(value["id"] for value in values if not value["label"] and is_qid(value["id"])))
        if not missing:
            break
        found = {}
        for chunk in _chunks(missing):
            marks = ",".join(["%s"] * len(chunk))
            cursor.execute(
                f"SELECT ID_WIKIDATA, {column} AS LBL FROM {table} WHERE ID_WIKIDATA IN ({marks})",
                tuple(chunk),
            )
            for row in cursor.fetchall():
                label = _text(row["LBL"])
                if label and row["ID_WIKIDATA"] not in found:
                    found[row["ID_WIKIDATA"]] = label
        for value in values:
            if not value["label"] and value["id"] in found:
                value["label"] = found[value["id"]]
    return properties, updated_min, updated_max


def fetch_statements(cursor, qid, ui_language="en", excluded_properties=None) -> dict:
    """Everything the "Wikidata" block of an entity page shows, for one QID.

    Args:
        cursor: A dictionary cursor on the application database.
        qid: The Wikidata item identifier (``Q...``), already validated with ``is_qid``.
        ui_language: ``en`` or ``fr``; labels fall back to English.
        excluded_properties: P-ids to leave out (a page that already shows a property
            elsewhere passes it here, so it is not printed twice).

    Returns:
        ``id_wikidata``, ``ui_language``, ``source`` (``v2``, ``v1`` or ``none``),
        ``instance_of`` (``{"id", "label"}`` or None), ``properties`` (each with ``id``,
        ``label`` and its ``values``), ``updated_min`` and ``updated_max``.
    """
    lang = str(ui_language or "en")
    excluded = list(excluded_properties or [])
    result = {
        "id_wikidata": qid,
        "ui_language": lang,
        "source": "none",
        "instance_of": _or_if_table_missing(lambda: fetch_instance_of(cursor, qid, lang), None),
        "properties": [],
        "updated_min": "",
        "updated_max": "",
    }

    def _read_v2():
        # The probe ignores the exclusion list on purpose: an entity whose only V2 statements are
        # excluded is still a V2 entity, and must not fall back to the V1 view.
        cursor.execute(
            "SELECT 1 AS HAS_V2 FROM T_WC_WIKIDATA_STATEMENT WHERE ID_WIKIDATA = %s AND DELETED = 0 LIMIT 1",
            (qid,),
        )
        return _fetch_v2(cursor, qid, lang, excluded) if cursor.fetchone() else None

    # The two sources degrade apart: a server without the statement store may hold the V1 view.
    v2 = _or_if_table_missing(_read_v2, None)
    if v2 is not None:
        result["source"] = "v2"
        result["properties"], result["updated_min"], result["updated_max"] = v2
    else:
        properties, updated_min, updated_max = _or_if_table_missing(
            lambda: _fetch_v1(cursor, qid, lang, excluded), ([], "", ""))
        if properties:
            result["source"] = "v1"
            result["properties"], result["updated_min"], result["updated_max"] = properties, updated_min, updated_max
    return result


def fetch_media_resources(cursor, qid) -> list:
    """Media resources resolved for one Wikidata item: videos, audio, images and documents.

    One element per active resource, with ``id``, ``platform`` (youtube, commons or
    internet_archive), ``kind`` (video, audio, image, document), ``identifier`` (the id on the
    platform), ``title``, ``extension`` (lower case), ``property`` and ``property_label`` (the
    Wikidata property the resource comes from) and ``urls``, a map from the type of an active
    URL to the URL (the first of each type in display order). Videos first, then audio, images
    and documents, YouTube before Commons before the Internet Archive.

    A missing table (the resources are loaded by another project) is an empty list, never an
    error of the block. The property metadata only gives a label: where that table alone is
    missing (the public demo), the resources are served with an empty ``property_label``.
    """
    def _read(label_column, label_join):
        cursor.execute(f"""
            SELECT mr.ID_MEDIA_RESOURCE, mr.ID_PROPERTY, mr.SOURCE_PLATFORM, mr.SOURCE_IDENTIFIER,
                   mr.RESOURCE_KIND, mr.RESOURCE_TITLE, mr.FILE_EXTENSION_PRIMARY,
                   {label_column} AS PROPERTY_LABEL, u.URL_TYPE, u.URL
            FROM T_WC_WIKIDATA_MEDIA_RESOURCE mr
            LEFT JOIN T_WC_WIKIDATA_MEDIA_RESOURCE_URL u ON u.ID_MEDIA_RESOURCE = mr.ID_MEDIA_RESOURCE AND u.DELETED = 0 AND u.IS_ACTIVE = 1
            {label_join}
            WHERE mr.ID_WIKIDATA = %s AND mr.DELETED = 0 AND mr.IS_ACTIVE = 1
            ORDER BY FIELD(mr.SOURCE_PLATFORM, 'youtube', 'commons', 'internet_archive'),
                     FIELD(mr.RESOURCE_KIND, 'video', 'audio', 'image', 'document'),
                     mr.ID_MEDIA_RESOURCE, u.DISPLAY_ORDER
        """, (qid,))
        return cursor.fetchall()

    try:
        rows = _or_if_table_missing(
            lambda: _read("pm.PROPERTY_LABEL", "LEFT JOIN T_WC_WIKIDATA_PROPERTY_METADATA pm ON pm.ID_PROPERTY = mr.ID_PROPERTY"), None)
        if rows is None:
            rows = _read("NULL", "")
    except Exception:
        return []
    resources = {}
    for row in rows:
        key = row.get("ID_MEDIA_RESOURCE")
        if not key:
            continue
        resource = resources.setdefault(key, {
            "id": key,
            "platform": _text(row.get("SOURCE_PLATFORM")).strip(),
            "kind": _text(row.get("RESOURCE_KIND")).strip(),
            "identifier": _text(row.get("SOURCE_IDENTIFIER")).strip(),
            "title": _text(row.get("RESOURCE_TITLE")).strip(),
            "extension": _text(row.get("FILE_EXTENSION_PRIMARY")).strip().lower(),
            "property": _text(row.get("ID_PROPERTY")).strip(),
            "property_label": _text(row.get("PROPERTY_LABEL")).strip(),
            "urls": {},
        })
        url_type, url = _text(row.get("URL_TYPE")).strip(), _text(row.get("URL")).strip()
        if url_type and url and url_type not in resource["urls"]:
            resource["urls"][url_type] = url
    return list(resources.values())
