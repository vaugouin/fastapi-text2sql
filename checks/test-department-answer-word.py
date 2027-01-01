#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline battery for FASTAPI-TEXT2SQL-464: the sentence says "directors", the SQL says 'Directing'.

    uv run checks/test-department-answer-word.py      # exit 0 when every case passes

No API, no database, no model. A department placeholder is resolved to the stored value, which
names a field of work ("Directing"). Substituted in the sentence too, it gave "Here are the
Directing who starred in more than one of their own movies". The SQL must keep the stored value
and the sentence must take the user's word. Status and series type keep the stored label.
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import closed_vocab  # noqa: E402
import entity  # noqa: E402

closed_vocab._CANONICAL.update({
    "Department_name": {closed_vocab._normalize(v): v for v in ("Directing", "Writing", "Camera")},
    "Status_name": {closed_vocab._normalize(v): v for v in ("Ended", "Returning Series")},
})


class Message:
    def __init__(self, position, text):
        self.position, self.text = position, text


class Connection:
    def cursor(self, *args, **kwargs):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def close(self):
        pass


FAILED = 0


def check(label, got, want):
    global FAILED
    ok = got == want
    FAILED += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'}  {label}: got {got!r}" + ("" if ok else f", want {want!r}"))


def resolve(key, value, answer, column="KNOWN_FOR_DEPARTMENT"):
    mark = "{{" + key + "}}"
    return entity.resolve_entities(
        connection=Connection(), entity_extraction={"question": mark, key: value},
        sql_query=f"SELECT 1 FROM T WHERE {column} = '{mark}'", justification=f"Filters on {mark}.",
        answer=answer.replace("@", mark), position_counter=1, text_message_cls=Message, messages=[],
        chromadb_collections_by_name={})


for word, answer, want in (
    ("directors", "Here are the @ who have won twice.", "Here are the directors who have won twice."),
    ("director", "Here’s the actor and @ pair.", "Here’s the actor and director pair."),
    ("réalisateurs", "Voici les @ primés deux fois.", "Voici les réalisateurs primés deux fois."),
    ("screenwriters", "Here are the @.", "Here are the screenwriters."),
):
    got = resolve("Department_name1", word, answer)
    stored = "Writing" if word == "screenwriters" else "Directing"
    check(f"{word}: sentence", got["answer"], want)
    check(f"{word}: SQL", got["sql_query"], f"SELECT 1 FROM T WHERE KNOWN_FOR_DEPARTMENT = '{stored}'")
    check(f"{word}: justification", got["justification"], f"Filters on {word}.")

got = resolve("Status_name1", "ended", "Series with status @.", "STATUS")
check("status keeps the stored label", got["answer"], "Series with status Ended.")

print("FAILED" if FAILED else "All cases pass", FAILED or "")
sys.exit(1 if FAILED else 0)
