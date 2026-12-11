"""Offline check of the four Wikipedia fact dictionaries (WIKIPEDIA-CRAWLER-032 to -035).

Loads closed_vocab with the dictionary rows of 2026-12-10 (text2sql-eval
check-wikipedia-facts-tables-for-api-20261210.txt) instead of the database, then
resolves the wordings of evaluations 2971 to 2995 and a few French ones. Each must
land on the id the evaluation's SQL assertion names.

    uv run --no-project --with rapidfuzz --with tzdata python checks/verif-wikipedia-facts.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import closed_vocab  # noqa: E402

ROWS = {
    "Casting_status": [(1, "offered", "Offered the role", "Rôle proposé"), (2, "declined", "Turned the role down", "A refusé le rôle"),
                       (3, "auditioned", "Auditioned for the role", "A auditionné pour le rôle"), (4, "considered", "Considered for the role", "Envisagé pour le rôle"),
                       (5, "replaced", "Cast, then replaced", "Choisi, puis remplacé")],
    "Production_label": [(1, "reshoots", "Reshoots", "Scènes retournées"), (2, "director_replaced", "Director replaced", "Réalisateur remplacé"),
                         (3, "uncredited_director", "Uncredited director", "Réalisateur non crédité"), (4, "troubled_production", "Troubled production", "Tournage chaotique"),
                         (5, "development_hell", "Development hell", "Développement interminable"), (6, "production_halted", "Production halted", "Tournage interrompu"),
                         (7, "accident_on_set", "Accident on set", "Accident de tournage"), (8, "death_on_set", "Death during production", "Mort pendant le tournage"),
                         (9, "over_budget", "Over budget or schedule", "Dépassement de budget ou de délais"), (10, "improvised_dialogue", "Improvised dialogue", "Dialogues improvisés"),
                         (11, "shot_in_sequence", "Shot in sequence", "Tourné dans l'ordre chronologique"), (12, "practical_effects", "Practical effects", "Effets réels, sans images de synthèse")],
    "Influence_relation": [(1, "influenced_by", "Influenced by", "Influencé par"), (2, "influenced", "Influenced", "A influencé"), (3, "homage_to", "Homage to", "Hommage à"),
                           (4, "parody_of", "Parody of", "Parodie de"), (5, "references", "References", "Fait référence à")],
    "Version_type": [(1, "theatrical", "Theatrical cut", "Version cinéma"), (2, "directors_cut", "Director's cut", "Version du réalisateur"), (3, "extended", "Extended cut", "Version longue"),
                     (4, "unrated", "Unrated cut", "Version non censurée"), (5, "censored", "Censored cut", "Version censurée"), (6, "restored", "Restoration", "Version restaurée"),
                     (7, "alternate_ending", "Alternate ending", "Fin alternative"), (8, "television", "Television version", "Version télévisée"),
                     (9, "colorized", "Colorized version", "Version colorisée"), (10, "re_edited", "Re-edited version", "Version remontée")],
}

CASES = [
    ("Casting_status", "turn down", 2), ("Casting_status", "turned down", 2), ("Casting_status", "refusés", 2), ("Casting_status", "considered", 4),
    ("Casting_status", "envisagés", 4), ("Casting_status", "first cast", 5), ("Casting_status", "auditioned", 3), ("Casting_status", "ont auditionné", 3),
    ("Casting_status", "offered", 1),
    ("Production_label", "a death during production", 8), ("Production_label", "director replaced", 2), ("Production_label", "reshoots", 1),
    ("Production_label", "troubled production", 4), ("Production_label", "development hell", 5), ("Production_label", "stuck in development hell", 5),
    ("Production_label", "practical effects instead of CGI", 12), ("Production_label", "shot in chronological order", 11),
    ("Production_label", "largely improvised dialogue", 10), ("Production_label", "mort pendant le tournage", 8), ("Production_label", "effets réels", 12), ("Production_label", "restés bloqués des années en développement", 5), ("Production_label", "effets réels aux images de synthèse", 12), ("Production_label", "dialogues en grande partie improvisés", 10), ("Production_label", "changé de réalisateur en cours de production", 2), ("Production_label", "des effets réels plutôt que du numérique", 12),
    ("Influence_relation", "pay homage", 3), ("Influence_relation", "parodies", 4), ("Influence_relation", "reference", 5), ("Influence_relation", "rendent hommage", 3),
    ("Version_type", "director's cut", 2), ("Version_type", "colorized", 9), ("Version_type", "alternate ending", 7), ("Version_type", "restored in 4K", 6),
    ("Version_type", "version longue", 3), ("Version_type", "fin alternative", 7), ("Version_type", "colorisés", 9),
]


def main() -> int:
    for entity, rows in ROWS.items():
        canon = {}
        for rid, code, en, fr in rows:
            for name in (en, fr, code.replace("_", " ")):
                canon[closed_vocab._normalize(name)] = rid
        closed_vocab._CANONICAL[entity] = canon
    failures = 0
    for entity, word, expected in CASES:
        got = closed_vocab.resolve_wikipedia_fact(entity, word)
        ok = got == expected
        failures += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {entity:18} {word!r:42} -> {got} (expected {expected})")
    print(f"{len(CASES) - failures}/{len(CASES)} resolved as the evaluations expect")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
