"""D80: Forkcast in German."""

import ast
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import demo, embeddings, foods, goals, lang, main, nutrition, substitutions
from app.normalize import Normalizer, _clean

DE = {lang.HEADER: "de"}
VOCAB = ["chicken", "rice", "onion", "carrot", "egg", "yeast", "milk", "salt", "bell_pepper", "paprika"]


@pytest.fixture
def in_german():
    token = lang.current.set("de")
    yield
    lang.current.reset(token)


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(embeddings, "vocabulary", lambda: VOCAB)
    monkeypatch.setattr(lang, "_recipes", lambda: {
        1: {"name": "Hähnchen mit Reis", "steps": ["Koche den Reis."]},
        3: {"name": "Burgerbrötchen", "steps": ["Knete den Teig."]},
    })
    lang.recipe_ids_json.cache_clear()
    substitutions._index.cache_clear()
    main.normalizer = Normalizer(VOCAB)
    yield TestClient(main.app)
    substitutions._index.cache_clear()
    lang.recipe_ids_json.cache_clear()


# --- the translations themselves ------------------------------------------------


def _messages() -> set[str]:
    """Every text the server passes to tr()."""
    out = {demo.SCAN_OFF, demo.SCAN_LIMIT_DAY, demo.SCAN_LIMIT_VISITOR, nutrition.MISREADINGS,
           "{food} has no canned form.", "{food} has no cooked form.", *nutrition.KCAL_PER_G,
           *foods.VARIANT_NAMES.values(), *(name for name, _, _ in foods._DISHES)}
    for path in Path(lang.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "tr":
                if node.args and isinstance(node.args[0], ast.Constant):
                    out.add(node.args[0].value)
    return out


def test_every_message_has_a_german_one():
    already_german = {"Käsebrot", "Butterbrot", "Apfelschorle", "Currywurst", "Schnitzel", "Döner"}
    assert {m for m in _messages() if m not in lang.DE} <= already_german


def test_the_german_has_the_same_holes():
    for en, de in lang.DE.items():
        assert set(re.findall(r"\{(\w+)\}", en)) == set(re.findall(r"\{(\w+)\}", de)), en


def test_every_food_has_its_own_german_name():
    names = lang.names()
    assert set(foods.table()) <= set(names)
    assert len({_clean(n) for n in names.values()}) == len(names)  # each can be typed back


def test_the_german_recipes_are_whole_and_metric():
    recipes = {int(k): v for k, v in lang._file("german_recipes.json").items()}
    assert len(recipes) > 900
    assert len({r["name"] for r in recipes.values()}) == len(recipes)
    for rid, r in recipes.items():
        assert r["steps"] and all(s.strip() for s in r["steps"]), rid
        text = " ".join(r["steps"])
        assert not re.search(r"°F|\bZoll\b|\bUnzen?\b|\b(the|until|minutes|cups?)\b", text), rid
    # What the demo's kitchen has cooked already, so a German visitor's week reads in German.
    assert {c["recipe_id"] for c in demo.seed()["cooked_earlier"]} <= set(recipes)


@pytest.mark.embeddings
def test_names_the_app_shows_can_be_typed_back(in_german):
    vocab = embeddings.vocabulary()
    normalizer = Normalizer(vocab)
    assert set(vocab) <= set(lang.names())
    for canonical in vocab:
        assert foods.kitchen_match(normalizer, lang.names()[canonical]) == canonical
    # And what Germans type, as before (D47): singular, and without the app's exact words.
    for typed, want in [("Zwiebel", "onion"), ("Hähnchenbrust", "chicken"), ("rote Paprika", "bell_pepper"),
                        ("tomatoes", "tomato"), ("Linsen", "lentil"), ("Skyr", "yogurt")]:
        assert foods.kitchen_match(normalizer, typed) == want


# --- the app in German ----------------------------------------------------------


def test_english_is_the_default(client):
    assert client.get("/api/recipes/1").json()["name"] == "chicken and rice"
    assert client.get("/api/recipes/1", headers={lang.HEADER: "fr"}).json()["name"] == "chicken and rice"


def test_the_german_feed_has_only_german_recipes(client):
    got = client.get("/api/recipes/cookable?max_missing=3", headers=DE).json()["recipes"]
    assert {r["id"]: r["name"] for r in got} == {1: "Hähnchen mit Reis", 3: "Burgerbrötchen"}
    assert len(client.get("/api/recipes/cookable?max_missing=3").json()["recipes"]) > 2


def test_shopping_suggests_for_german_recipes(client):
    items = client.get("/api/shopping", headers=DE).json()["items"]
    assert [(i["canonical"], i["examples"]) for i in items] == [("yeast", ["Burgerbrötchen"])]


def test_a_recipe_in_german(client):
    r = client.get("/api/recipes/1", headers=DE).json()
    assert r["name"] == "Hähnchen mit Reis" and r["steps"] == ["Koche den Reis."] and r["description"] is None
    assert [i["raw"] for i in r["ingredients"]] == ["Hähnchen", "Reis", "Zwiebel"]
    # One without a German version stays English throughout.
    r = client.get("/api/recipes/2", headers=DE).json()
    assert r["name"] == "salted rice" and [i["raw"] for i in r["ingredients"]] == ["rice", "salt"]


def test_the_day_names_cooked_recipes_in_german(client):
    client.post("/api/recipes/1/cooked")
    assert client.get("/api/day?tz=0", headers=DE).json()["meals"][0]["name"] == "Hähnchen mit Reis"
    assert client.get("/api/day?tz=0").json()["meals"][0]["name"] == "chicken and rice"


def test_the_kitchen_in_german(client):
    items = client.get("/api/inventory", headers=DE).json()["items"]
    assert [i["name"] for i in items] == ["Eier", "Hähnchen", "Karotten", "Reis", "Zwiebeln"]


def test_paprika_is_the_vegetable_in_german(client):
    assert client.post("/api/inventory", json={"items": ["Paprika"]}, headers=DE).json()["added"] == ["bell_pepper"]
    assert client.post("/api/inventory", json={"items": ["Paprika"]}).json()["added"] == ["paprika"]


def test_an_ingredient_the_app_sends_is_never_reread(client):
    """"Have it" on a recipe with the spice adds the spice, in German too."""
    got = client.post("/api/inventory", json={"keys": ["paprika", "no such thing"]}, headers=DE).json()
    assert got["added"] == ["paprika"] and got["added_names"] == ["Paprikapulver"]
    assert got["unknown"] == ["no such thing"]
    got = client.post("/api/list", json={"items": ["paprika"], "reason": "missing"}, headers=DE).json()
    assert got["added"] == ["Paprikapulver"]
    got = client.post("/api/list", json={"items": ["paprika"], "reason": "typed"}, headers=DE).json()
    assert got["added"] == ["Paprika"]


def test_errors_in_german(client):
    r = client.post("/api/meals", headers=DE, json={"name": "x", "ingredients": [{"canonical": "egg", "grams": 5000}]})
    assert r.status_code == 422 and r.json()["detail"].startswith("Das sind über 5.000 kcal")


def test_the_names_are_open_and_belong_to_no_kitchen(client, monkeypatch):
    """Asked for before the app has a kitchen id: it mustn't make one, or be counted."""
    monkeypatch.setenv("FORKCAST_DEMO", "1")
    monkeypatch.setattr(demo, "kitchen", lambda *_: pytest.fail("made a kitchen"))
    r = client.get("/api/names")
    assert r.status_code == 200 and r.json()["egg"] == "Eier" and demo.HEADER not in r.headers


def test_numbers_and_lists_in_german(in_german):
    assert lang.num(64.5) == "64,5"
    assert lang.listed(["Fett", "Eiweiß"]) == "Fett und Eiweiß"
    body = {"sex": "f", "age": 30, "height_cm": 170, "weight_kg": 60, "goal_weight_kg": 45.5}
    assert goals.goal_problem(body).startswith("45,5 kg liegen unter einem gesunden Gewicht für 170 cm")
    assert "Eiweiß und Fett" in nutrition.label_check(100, None, 20, None)


@pytest.mark.parametrize("said, shown", [
    ("1 carton", "1 Karton"), ("2 bottles", "2 Flaschen"), ("5", "5"), ("a few", "ein paar"),
    ("about 6", "ca. 6"), ("500 g", "500 g"), ("2 loaves", "2 Laibe"), ("3 widgets", "3"), ("plenty", None), (None, None),
])
def test_photo_amounts_in_german(in_german, said, shown):
    assert lang.quantity(said) == shown


def test_what_a_photo_showed_in_german(in_german):
    assert lang.seen("egg", "egg") == "Eier"
    assert lang.seen("whole chicken", "chicken") == "ganzes Hähnchen"
    assert lang.seen("eggplants", "eggplant") == "Auberginen"
    assert lang.seen("mystery tub", "chicken") == "Hähnchen"  # nothing said wrongly
    assert lang.seen("mystery tub", None) == "mystery tub"


def test_a_photo_in_english_is_left_alone():
    assert lang.seen("whole chicken", "chicken") == "whole chicken" and lang.quantity("1 carton") == "1 carton"
