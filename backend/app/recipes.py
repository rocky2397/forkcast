"""Recipe queries: what can I cook with my inventory?

Staples (salt, water, oil, ...) are assumed present by default — nearly every
recipe needs them and requiring them in inventory would zero out results.
"""

import json
import sqlite3
from contextlib import closing

from . import lang

STAPLES = {
    "salt", "water", "black_pepper", "sugar", "oil", "vegetable_oil",
    "olive_oil", "butter", "flour", "all_purpose_flour",
}

# D70: fresh food that usually all goes into one dish. "I ate it" starts these
# ticked as run out; everything else starts as "some left". Recipes give no
# amounts (D59), so this is a guess shown where one tap changes it.
RUNS_OUT_FAMILIES = frozenset({"meat", "seafood", "cooking_green", "salad_green"})


def _in_german() -> tuple[str, tuple[str, ...]]:
    """D80: in German, only the recipes that have a German version."""
    if not lang.german():
        return "", ()
    return "AND ri.recipe_id IN (SELECT value FROM json_each(?))", (lang.recipe_ids_json(),)


def _kitchen(con: sqlite3.Connection) -> str:
    """Your ingredients, as the JSON list the searches below compare with."""
    return json.dumps([r[0] for r in con.execute("SELECT canonical FROM inventory")])


def _search(con: sqlite3.Connection, sql: str, params: tuple) -> list[sqlite3.Row]:
    """D81: search the recipes without keeping your own file locked meanwhile.

    The search reads every recipe, and SQLite locks each file a query could
    read until it's done: adding a tomato had to wait for the recipe list, and
    everything else for the tomato. So it runs on a connection that only has
    the recipes open (with everything in one file, there's only that one).
    """
    corpus = next((r[2] for r in con.execute("PRAGMA database_list") if r[1] == "corpus"), None)
    if corpus is None:
        return con.execute(sql, params).fetchall()
    with closing(sqlite3.connect(f"file:{corpus}?mode=ro", uri=True)) as only_recipes:
        only_recipes.row_factory = sqlite3.Row
        return only_recipes.execute(sql, params).fetchall()


def cookable(
    con: sqlite3.Connection,
    max_missing: int = 0,
    assume_staples: bool = True,
    min_matched_frac: float = 1.0,
    limit: int = 20,
    min_missing: int = 0,
):
    """Recipes ordered by fewest missing ingredients, then fewest total.

    min_missing > 0 leaves out recipes closer than that: the feed's "one away"
    tab asks for exactly one missing, not "cookable now" again on top.

    Only recipes whose ingredient list fully normalized (matched_frac >=
    min_matched_frac) are considered: an unmatched ingredient can never be
    in inventory, so partially-matched recipes would look permanently
    uncookable rather than almost-cookable.
    """
    staples = tuple(STAPLES) if assume_staples else ()
    placeholders = ",".join("?" * len(staples)) or "''"
    only, ids = _in_german()
    rows = _search(
        con,
        f"""
        WITH kitchen AS MATERIALIZED (SELECT value FROM json_each(?)),
        need AS (
            SELECT ri.recipe_id,
                   COUNT(*) AS needed,
                   SUM(CASE WHEN ri.canonical IN kitchen THEN 0 ELSE 1 END) AS missing,
                   GROUP_CONCAT(CASE WHEN ri.canonical IN kitchen THEN NULL ELSE ri.canonical END) AS missing_names
            FROM recipe_ingredients ri
            WHERE ri.canonical IS NOT NULL
              AND ri.canonical NOT IN ({placeholders})
              {only}
            GROUP BY ri.recipe_id
        )
        SELECT r.id, r.name, r.minutes, r.calories, r.protein_g, r.carbs_g, r.fat_g,
               need.needed, need.missing, need.missing_names
        FROM need
        JOIN recipes r ON r.id = need.recipe_id
        WHERE need.missing <= ?
          AND need.missing >= ?
          AND r.matched_frac >= ?
        ORDER BY need.missing ASC, need.needed DESC
        LIMIT ?
        """,
        (_kitchen(con), *staples, *ids, max_missing, min_missing, min_matched_frac, limit),
    )
    return _rows_to_dicts(rows)


def missing_sets(
    con: sqlite3.Connection,
    max_missing: int = 3,
    assume_staples: bool = True,
    min_matched_frac: float = 1.0,
    limit: int = 4000,
):
    """(recipe id, name, its missing ingredient set) for recipes 1-N away (D21).

    The raw material for shopping suggestions: which purchases would complete
    which recipes. Already-cookable recipes are excluded — they need nothing.
    """
    staples = tuple(STAPLES) if assume_staples else ()
    placeholders = ",".join("?" * len(staples)) or "''"
    only, ids = _in_german()
    rows = _search(
        con,
        f"""
        WITH kitchen AS MATERIALIZED (SELECT value FROM json_each(?)),
        need AS (
            SELECT ri.recipe_id,
                   SUM(CASE WHEN ri.canonical IN kitchen THEN 0 ELSE 1 END) AS missing,
                   GROUP_CONCAT(CASE WHEN ri.canonical IN kitchen THEN NULL ELSE ri.canonical END) AS missing_names
            FROM recipe_ingredients ri
            WHERE ri.canonical IS NOT NULL
              AND ri.canonical NOT IN ({placeholders})
              {only}
            GROUP BY ri.recipe_id
        )
        SELECT r.id, r.name, need.missing, need.missing_names
        FROM need
        JOIN recipes r ON r.id = need.recipe_id
        WHERE need.missing BETWEEN 1 AND ?
          AND r.matched_frac >= ?
        ORDER BY need.missing ASC
        LIMIT ?
        """,
        (_kitchen(con), *staples, *ids, max_missing, min_matched_frac, limit),
    )
    return [
        {
            "id": row["id"],
            "name": lang.recipe_name(row["id"], row["name"]),
            "missing": frozenset(row["missing_names"].split(",")),
        }
        for row in rows
        if row["missing_names"]
    ]


def _rows_to_dicts(rows):
    return [
        {
            "id": row["id"],
            "name": lang.recipe_name(row["id"], row["name"]),
            "minutes": row["minutes"],
            "calories": round(row["calories"], 1) if row["calories"] is not None else None,
            "protein_g": round(row["protein_g"], 1) if row["protein_g"] is not None else None,
            "carbs_g": round(row["carbs_g"], 1) if row["carbs_g"] is not None else None,
            "fat_g": round(row["fat_g"], 1) if row["fat_g"] is not None else None,
            "ingredients_needed": row["needed"],
            "ingredients_missing": row["missing"],
            "missing": sorted(set(row["missing_names"].split(","))) if row["missing_names"] else [],
        }
        for row in rows
    ]
