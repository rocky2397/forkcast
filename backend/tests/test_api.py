"""HTTP surface via TestClient.

The client is built without the lifespan context on purpose: starting it would
construct the Normalizer, which downloads the Epicure vocabulary. Routes that
need the normalizer get a stub instead, so these tests stay offline.
"""

import pytest
from fastapi.testclient import TestClient

from app import embeddings, foods, main, substitutions
from app.recipes import STAPLES
from app.normalize import Normalizer

VOCAB = ["chicken", "rice", "onion", "carrot", "egg", "yeast", "milk", "salt"]


@pytest.fixture
def client(db, monkeypatch):
    # Stub the vocabulary rather than downloading 300-dimensional vectors to
    # answer "is this a known ingredient": /health reports its size, and
    # substitutions consult it before anything else. Nothing here reaches the
    # rank arrays, which would need the real weights (see test_substitutions).
    monkeypatch.setattr(embeddings, "vocabulary", lambda: VOCAB)
    substitutions._index.cache_clear()
    main.normalizer = Normalizer(VOCAB)
    yield TestClient(main.app)
    substitutions._index.cache_clear()


def test_health_needs_no_session(client):
    assert client.get("/health").status_code == 200


def test_cookable_feed_lists_stocked_recipes(client):
    body = client.get("/api/recipes/cookable?max_missing=0").json()
    assert {r["id"] for r in body["recipes"]} == {1, 2}
    assert body["personalized"] is False  # nothing logged yet


def test_cookable_feed_carries_an_ingredient_signature(client):
    """The feed's ingredient dots: main ingredients, staples left out."""
    body = client.get("/api/recipes/cookable?max_missing=0").json()
    for r in body["recipes"]:
        names = [i["canonical"] for i in r["signature"]]
        assert "salt" not in names                     # a staple, assumed present
        assert len(names) == len(set(names))           # each ingredient once
        assert all(i["have"] for i in r["signature"])  # cookable now: all in stock
    rice = next(r for r in body["recipes"] if r["id"] == 2)["signature"]
    assert {"canonical": "rice", "family": "grain", "have": True} in rice


def test_min_missing_leaves_out_closer_recipes(client):
    """The feed's "one away" tab: exactly one missing, not cookable-now again."""
    body = client.get("/api/recipes/cookable?max_missing=1&min_missing=1").json()
    assert body["recipes"], "the fixture has recipes one ingredient away"
    assert all(r["ingredients_missing"] == 1 for r in body["recipes"])
    everything = client.get("/api/recipes/cookable?max_missing=1").json()["recipes"]
    assert {r["ingredients_missing"] for r in everything} == {0, 1}


def test_inventory_items_carry_their_food_class(client):
    items = {i["canonical"]: i for i in client.get("/api/inventory").json()["items"]}
    assert items["chicken"]["family"] == "meat"
    assert items["onion"]["family"] == "allium"


def test_recipe_detail_flags_inventory_and_staples(client):
    ings = {i["canonical"]: i for i in client.get("/api/recipes/2").json()["ingredients"]}
    assert ings["rice"]["in_inventory"] is True and ings["rice"]["staple"] is False
    # Staples are assumed present, so salt is flagged rather than "missing".
    assert ings["salt"]["staple"] is True


def test_fresh_meat_fish_and_greens_are_flagged_as_running_out(client):
    """D70: "I ate it" starts these ticked as run out; the rest as some left."""
    ings = {i["canonical"]: i for i in client.get("/api/recipes/1").json()["ingredients"]}
    assert ings["chicken"]["runs_out"] is True
    assert ings["onion"]["runs_out"] is False
    assert all(i["sub_runs_out"] is False for i in ings.values() if not i["sub"])


def test_fixing_the_kitchen_on_a_recipe_is_counted(client, monkeypatch):
    """D70: Have it / Don't have it on a recipe use the kitchen routes, tagged."""
    seen = []
    monkeypatch.setattr(main.stats, "event", lambda name, *a, **k: seen.append(name))
    assert client.delete("/api/inventory/onion?source=recipe").status_code == 200
    assert client.post("/api/inventory?source=recipe", json={"items": ["onion"]}).json()["added"] == ["onion"]
    client.post("/api/inventory", json={"items": ["leek"]})  # from the kitchen: not counted as a fix
    assert seen.count("kitchen_fixed_on_recipe") == 2
    assert client.post("/api/inventory?source=elsewhere", json={"items": ["x"]}).status_code == 422


def test_logging_a_cook_without_a_body_keeps_the_inventory(client, db):
    assert client.post("/api/recipes/1/cooked").json()["removed"] == []
    assert db.execute("SELECT COUNT(*) c FROM inventory").fetchone()["c"] == 5


def test_logging_a_cook_depletes_what_ran_out(client, db):
    body = client.post("/api/recipes/1/cooked", json={"used_up": ["chicken", "onion"]}).json()
    assert sorted(body["removed"]) == ["chicken", "onion"]
    left = {r["canonical"] for r in db.execute("SELECT canonical FROM inventory")}
    assert left == {"rice", "carrot", "egg"}
    assert db.execute("SELECT COUNT(*) c FROM meal_log").fetchone()["c"] == 1


def test_depleting_something_absent_is_ignored_not_an_error(client, db):
    """A stale checklist from another device must not fail the log."""
    body = client.post("/api/recipes/1/cooked", json={"used_up": ["chicken", "unicorn"]}).json()
    assert body["removed"] == ["chicken"]
    assert body["logged"] is True


def test_duplicate_used_up_entries_are_collapsed(client):
    body = client.post("/api/recipes/1/cooked", json={"used_up": ["egg", "egg"]}).json()
    assert body["removed"] == ["egg"]


def test_cooking_an_unknown_recipe_is_404_and_changes_nothing(client, db):
    assert client.post("/api/recipes/9999/cooked", json={"used_up": ["egg"]}).status_code == 404
    assert db.execute("SELECT COUNT(*) c FROM inventory").fetchone()["c"] == 5


def test_macro_steering_is_off_without_a_profile(client):
    body = client.get("/api/recipes/cookable?max_missing=0").json()
    assert body["macro_focus"] is None
    assert all("macro_fit" not in r for r in body["recipes"])


def test_macro_steering_reports_the_focus_with_a_profile(client, profile):
    body = client.get("/api/recipes/cookable?max_missing=0").json()
    assert body["macro_focus"]["macro"] == "protein_g"
    assert any("macro_fit" in r for r in body["recipes"])


def test_macro_steering_switches_off_once_the_day_is_eaten(client, profile):
    profile.execute(
        """INSERT INTO meal_log (name, calories, protein_g, carbs_g, fat_g)
           VALUES ('big day', 2300, 180, 260, 70)"""
    )
    profile.commit()
    body = client.get("/api/recipes/cookable?max_missing=0").json()
    assert body["macro_focus"] is None
    assert all("macro_fit" not in r for r in body["recipes"])


def test_shopping_endpoint_returns_an_ordered_basket(client):
    body = client.get("/api/shopping").json()
    assert [i["canonical"] for i in body["items"]][:2] == ["yeast", "milk"]
    assert body["unlocks_total"] == sum(i["unlocks"] for i in body["items"])
    assert body["partial_scan"] is False


def test_day_summary_totals_what_was_logged(client, profile):
    client.post("/api/meals", json={"name": "eggs", "calories": 200,
                                    "protein_g": 18, "carbs_g": 2, "fat_g": 14})
    body = client.get("/api/day").json()
    assert body["totals"]["calories"] == 200
    assert body["targets"]["protein_g"] == 144  # 1.8 g/kg x 80 kg


def test_password_gate_blocks_api_but_not_the_login_screen(client, monkeypatch):
    monkeypatch.setenv("FORKCAST_PASSWORD", "hunter2")
    assert client.get("/api/recipes/cookable").status_code == 401
    assert client.get("/health").status_code == 200
    assert client.post("/api/login", json={"password": "wrong"}).status_code == 401


def test_logging_in_opens_the_api_and_logging_out_closes_it(client, monkeypatch):
    monkeypatch.setenv("FORKCAST_PASSWORD", "hunter2")
    # Without this the Secure cookie is dropped over the test client's plain
    # HTTP — the same switch DEPLOY.md documents for a LAN run.
    monkeypatch.setenv("FORKCAST_INSECURE_COOKIE", "1")

    assert client.post("/api/login", json={"password": "hunter2"}).status_code == 200
    assert client.get("/api/recipes/cookable").status_code == 200
    assert client.get("/api/session").json() == {"demo": False, "saved": False, "scans": False, "moved_here": False, "stats": False, "required": True, "authenticated": True}

    client.post("/api/logout")
    assert client.get("/api/recipes/cookable").status_code == 401


def test_session_cookie_is_secure_and_httponly_by_default(client, monkeypatch):
    """A cookie that leaks over plain HTTP or to JS would be a real regression."""
    monkeypatch.setenv("FORKCAST_PASSWORD", "hunter2")
    monkeypatch.delenv("FORKCAST_INSECURE_COOKIE", raising=False)
    header = client.post("/api/login", json={"password": "hunter2"}).headers["set-cookie"]
    assert "Secure" in header and "HttpOnly" in header


def test_a_scanned_juice_carton_is_fruit_juice_not_the_fruit(client, monkeypatch):
    """D35: the scan endpoint matches what it reads as a product."""
    from app import vision
    from app.normalize import Normalizer

    monkeypatch.setattr(main, "normalizer", Normalizer(["orange", "fruit_juice", "yogurt"]))
    seen = vision.ScanResult(items=[
        vision.SeenItem(name="orange juice", confidence=0.9),
        vision.SeenItem(name="oranges", confidence=0.9),
        vision.SeenItem(name="natural yoghurt", confidence=0.8),
    ])
    monkeypatch.setattr(vision, "extract_items", lambda raw, media_type: seen)
    r = client.post("/api/vision/scan", files={"photo": ("p.jpg", b"\xff\xd8\xff", "image/jpeg")})
    assert r.status_code == 200
    assert [p["canonical"] for p in r.json()["proposals"]] == ["fruit_juice", "orange", "yogurt"]


@pytest.mark.parametrize("read, warns", [
    ((539, 6.3, 57.5, 30.9), False),   # Nutella read right: 9*30.9 + 4*63.8 = 533
    ((1345, 8.3, 60.0, 1.5), True),    # kJ taken for kcal
    ((163, 3.0, 25.0, 1.8), False),    # soy drink, kJ and "2,5" read as 25: they happen to add up (blind spot)
    ((443, 16.0, 70.0, 7.4), False),   # Mars rows swapped: adds up anyway (a known blind spot)
    ((109, 26.0, 0.0, 0.5), False),    # tuna
    ((14, 0.5, 0.0, None), True),      # a value missing
    ((50, None, 69.0, None), True),    # a tester's scan: 69 g carbs alone is ~276 kcal, more than 50
    ((50, None, 6.9, None), True),     # the same with the comma read: still warns, values are missing
    ((15, 0.5, 0.0, 1.1), False),      # tiny values: under the 40 kcal floor
])
def test_label_sum_check(read, warns):
    """D36: the calorie sum check on values read off a label."""
    from app import nutrition

    assert (nutrition.label_check(*read) is not None) is warns


def test_missing_values_are_named_and_the_rest_still_checked():
    """D48: a value missing no longer hides a reading that can't be right."""
    from app import nutrition

    impossible = nutrition.label_check(50, None, 69.0, None)
    assert impossible.startswith("Protein and fat couldn't be read")
    assert "50 kcal is less than the carbs alone would give (about 276 kcal)" in impossible
    plausible = nutrition.label_check(50, None, 6.9, None)
    assert plausible.startswith("Protein and fat couldn't be read") and "less than" not in plausible
    assert nutrition.label_check(None, 1, 2, 3).startswith("The calories couldn't be read")


def _scan(client, monkeypatch, scan, off=None, barcode=None):
    """POST a photo with the label reader and Open Food Facts stubbed."""
    from app import nutrition, vision

    monkeypatch.setattr(vision, "extract_product", lambda raw, media_type: scan)

    def fake_off(code):
        if isinstance(off, Exception):
            raise off
        return off

    monkeypatch.setattr(nutrition, "fetch_off", fake_off)
    data = {"barcode": barcode} if barcode else None
    return client.post("/api/nutrition/scan", files={"photo": ("p.jpg", b"\xff\xd8\xff", "image/jpeg")}, data=data)


def test_a_barcode_that_isnt_on_open_food_facts_says_so(client, monkeypatch):
    """D48: the tester's bag. The barcode was read; the product just isn't listed."""
    from app import vision

    r = _scan(client, monkeypatch, vision.ProductScan(barcode="4306188068372"))
    assert r.status_code == 404
    detail = r.json()["detail"]
    assert detail["barcode"] == "4306188068372"
    assert "isn't on Open Food Facts yet" in detail["message"] and "nutrition table" in detail["message"]


def test_scan_errors_say_what_was_found(client, monkeypatch):
    from app import nutrition, vision

    down = _scan(client, monkeypatch, vision.ProductScan(barcode="4306188068372"), off=nutrition.OffUnavailable("timeout"))
    assert "couldn't be reached" in down.json()["detail"]["message"]
    nothing = _scan(client, monkeypatch, vision.ProductScan())
    assert nothing.json()["detail"] == {
        "message": "Couldn't find a barcode or a nutrition table in the photo. Try a closer, sharper photo of either one.",
        "barcode": None,
    }


def test_a_label_photo_is_returned_under_the_barcode_from_the_earlier_photo(client, monkeypatch):
    """D48: the table is often on another side of the pack than the barcode."""
    from app import vision

    label = vision.NutritionPer100g(calories=350, protein_g=10, carbs_g=61, fat_g=2.6)
    r = _scan(client, monkeypatch, vision.ProductScan(per_100g=label), barcode="4306188068372")
    product = r.json()["product"]
    assert product["barcode"] == "4306188068372" and product["source"] == "label" and product["check"] is None
    # a barcode on the label photo itself wins over the one carried over
    r = _scan(client, monkeypatch, vision.ProductScan(barcode="4000000000017", per_100g=label), barcode="4306188068372")
    assert r.json()["product"]["barcode"] == "4000000000017"


def test_a_saved_label_reading_fills_in_from_the_barcode_and_can_be_forgotten(client, monkeypatch):
    from app import nutrition

    monkeypatch.setattr(nutrition, "fetch_off", lambda code: None)
    body = {"barcode": "4306188068372", "name": "Tortilla chips", "calories_100g": 490,
            "protein_g_100g": 6.5, "carbs_g_100g": 61, "fat_g_100g": 24}
    assert client.get("/api/nutrition/barcode/4306188068372").status_code == 404
    assert client.post("/api/nutrition/products", json=body).status_code == 200
    product = client.get("/api/nutrition/barcode/4306188068372").json()["product"]
    assert product["source"] == "saved" and product["calories_100g"] == 490 and product["name"] == "Tortilla chips"
    assert client.delete("/api/nutrition/products/4306188068372").status_code == 200
    assert client.get("/api/nutrition/barcode/4306188068372").status_code == 404


def test_saving_never_overwrites_open_food_facts_values(client, monkeypatch):
    from app import nutrition

    listed = {"barcode": "4000000000017", "name": "Listed", "brand": None, "calories_100g": 100,
              "protein_g_100g": 1, "carbs_g_100g": 20, "fat_g_100g": 1, "source": "openfoodfacts"}
    monkeypatch.setattr(nutrition, "fetch_off", lambda code: listed)
    assert client.get("/api/nutrition/barcode/4000000000017").status_code == 200
    body = {"barcode": "4000000000017", "calories_100g": 1, "protein_g_100g": 0, "carbs_g_100g": 0, "fat_g_100g": 0}
    assert client.post("/api/nutrition/products", json=body).status_code == 409
    assert client.delete("/api/nutrition/products/4000000000017").status_code == 200
    assert client.get("/api/nutrition/barcode/4000000000017").json()["product"]["calories_100g"] == 100


def test_listed_without_values_can_be_filled_from_a_label(client, monkeypatch):
    from app import nutrition

    empty = {"barcode": "4000000000024", "name": "Listed, no values", "brand": None, "calories_100g": None,
             "protein_g_100g": None, "carbs_g_100g": None, "fat_g_100g": None, "source": "openfoodfacts"}
    monkeypatch.setattr(nutrition, "fetch_off", lambda code: empty)
    client.get("/api/nutrition/barcode/4000000000024")
    body = {"barcode": "4000000000024", "calories_100g": 52, "protein_g_100g": 0.3, "carbs_g_100g": 12, "fat_g_100g": 0.2}
    assert client.post("/api/nutrition/products", json=body).status_code == 200
    assert client.get("/api/nutrition/barcode/4000000000024").json()["product"]["source"] == "saved"


@pytest.mark.parametrize("bad", [
    {"barcode": "abc", "calories_100g": 1, "protein_g_100g": 0, "carbs_g_100g": 0, "fat_g_100g": 0},
    {"barcode": "4306188068372", "calories_100g": 1, "protein_g_100g": 0, "carbs_g_100g": 0},
    {"barcode": "4306188068372", "calories_100g": 1, "protein_g_100g": 0, "carbs_g_100g": 150, "fat_g_100g": 0},
])
def test_saving_needs_a_barcode_and_all_four_values(client, bad):
    assert client.post("/api/nutrition/products", json=bad).status_code == 422


def test_a_label_reading_that_doesnt_add_up_comes_with_a_warning(client, monkeypatch):
    from app import vision

    scan = vision.ProductScan(per_100g=vision.NutritionPer100g(calories=1345, protein_g=8.3, carbs_g=60.0, fat_g=1.5))
    monkeypatch.setattr(vision, "extract_product", lambda raw, media_type: scan)
    r = client.post("/api/nutrition/scan", files={"photo": ("p.jpg", b"\xff\xd8\xff", "image/jpeg")})
    assert r.status_code == 200
    product = r.json()["product"]
    assert product["source"] == "label"
    assert "don't add up" in product["check"]


def test_a_label_reading_that_adds_up_has_no_warning(client, monkeypatch):
    from app import vision

    scan = vision.ProductScan(per_100g=vision.NutritionPer100g(calories=350, protein_g=10, carbs_g=61, fat_g=2.6))
    monkeypatch.setattr(vision, "extract_product", lambda raw, media_type: scan)
    r = client.post("/api/nutrition/scan", files={"photo": ("p.jpg", b"\xff\xd8\xff", "image/jpeg")})
    assert r.json()["product"]["check"] is None


def test_the_label_reader_writes_out_the_table_first():
    """D37: the table comes before per_100g in the schema, so it is generated first."""
    from app import vision

    fields = list(vision.ProductScan.model_fields)
    assert fields.index("table") < fields.index("per_100g")
    assert "kcal" in vision.PRODUCT_PROMPT and "1,2 g" in vision.PRODUCT_PROMPT


def test_a_label_scan_with_a_written_out_table_still_returns_per_100g(client, monkeypatch):
    from app import vision

    scan = vision.ProductScan(
        table=[vision.TableRow(name="Energie", per_100g="1463 kJ / 350 kcal"),
               vision.TableRow(name="Fett", per_100g="2,6 g")],
        per_100g=vision.NutritionPer100g(calories=350, protein_g=10, carbs_g=61, fat_g=2.6),
    )
    monkeypatch.setattr(vision, "extract_product", lambda raw, media_type: scan)
    product = client.post("/api/nutrition/scan", files={"photo": ("p.jpg", b"\xff\xd8\xff", "image/jpeg")}).json()["product"]
    assert product["calories_100g"] == 350 and product["check"] is None


def test_a_goal_weight_is_saved_and_planned(client):
    body = {"sex": "m", "age": 30, "height_cm": 180, "weight_kg": 80, "activity": "moderate",
            "goal": "maintain", "goal_weight_kg": 72, "pace": "steady"}
    r = client.put("/api/profile", json=body)
    assert r.status_code == 200
    assert r.json()["plan"]["calories"] == 2099  # 0.75% of 80 kg a week (D44)
    assert r.json()["profile"]["goal"] == "cut"  # the goal weight decides the direction
    got = client.get("/api/profile").json()
    assert got["profile"]["goal_weight_kg"] == 72 and got["plan"]["weeks"] == 14
    assert client.get("/api/day").json()["plan"]["calories"] == 2099


def test_an_unhealthy_goal_weight_is_refused_with_a_reason(client):
    body = {"sex": "m", "age": 30, "height_cm": 180, "weight_kg": 80, "activity": "moderate",
            "goal": "maintain", "goal_weight_kg": 55}
    r = client.put("/api/profile", json=body)
    assert r.status_code == 422 and "below a healthy weight" in r.json()["detail"]


def test_an_old_database_gains_the_goal_columns(tmp_path):
    import sqlite3

    from app import db as dbmod

    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE profile (id INTEGER PRIMARY KEY, sex TEXT NOT NULL, age INTEGER NOT NULL,
        height_cm REAL NOT NULL, weight_kg REAL NOT NULL, activity TEXT NOT NULL, goal TEXT NOT NULL,
        updated_at TEXT NOT NULL DEFAULT (datetime('now')))""")
    con.execute("INSERT INTO profile (id, sex, age, height_cm, weight_kg, activity, goal) VALUES (1,'f',40,165,70,'light','cut')")
    con.commit()
    con.close()
    con = dbmod.connect(path, attach_corpus=False)
    row = con.execute("SELECT * FROM profile").fetchone()
    assert row["goal_weight_kg"] is None and row["pace"] is None


def test_progress_needs_a_profile_then_reports(client):
    assert client.get("/api/progress").json()["progress"] is None
    client.put("/api/profile", json={"sex": "m", "age": 30, "height_cm": 180, "weight_kg": 80,
                                     "activity": "moderate", "goal": "maintain"})
    p = client.get("/api/progress?tz=60").json()["progress"]
    assert p["burn"] == 2759 and len(p["strip"]) == 14 and "recap" in p


def test_the_day_follows_the_clients_time_zone(client):
    r = client.get("/api/day?tz=-300")
    assert r.status_code == 200 and "date" in r.json()


def test_the_day_check_endpoint(client):
    assert client.put("/api/days/2026-11-14/check", json={"complete": True}).status_code == 200
    assert client.put("/api/days/yesterday/check", json={"complete": True}).status_code == 422



def test_the_weight_endpoints(client):
    client.put("/api/profile", json={"sex": "m", "age": 30, "height_cm": 180, "weight_kg": 82,
                                     "activity": "moderate", "goal": "maintain", "goal_weight_kg": 75})
    assert client.get("/api/weight").json()["entries"] == []
    s = client.post("/api/weight?tz=60", json={"weight_kg": 81.4}).json()
    assert s["trend_kg"] == 81.4 and s["status"] == "not_enough_data"
    assert client.get("/api/profile").json()["profile"]["weight_kg"] == 81.4
    assert client.post("/api/weight", json={"weight_kg": 20}).status_code == 422
    s = client.delete(f"/api/weight/{s['entries'][0]['id']}").json()
    assert s["entries"] == []



def test_health_says_what_is_running_when_the_image_says(client, monkeypatch):
    # The demo's image sets these (deploy/huggingface/Dockerfile); ops/check_live.py reads them.
    assert "commit" not in client.get("/health").json()
    monkeypatch.setenv("FORKCAST_COMMIT", "abc123")
    monkeypatch.setenv("FORKCAST_CORPUS_URL",
                       "https://github.com/rocky2397/forkcast-corpus/releases/download/corpus-20261115-d35/corpus.db")
    got = client.get("/health").json()
    assert got["commit"] == "abc123" and got["corpus"] == "corpus-20261115-d35"


def test_a_change_waits_for_a_slow_read(db):
    # D81
    from app import db as database

    assert database.connect().execute("PRAGMA busy_timeout").fetchone()[0] == database.BUSY_SECONDS * 1000 == 30_000


def test_the_recipe_search_does_not_lock_your_kitchen(tmp_path, monkeypatch):
    # D81: adding a tomato must not wait until the recipe list has been found.
    import sqlite3

    from app import db as database
    from app import recipes

    corpus, mine = tmp_path / "corpus.db", tmp_path / "mine.db"
    with sqlite3.connect(corpus) as con:
        con.executescript(database.CORPUS_SCHEMA)
        con.execute("INSERT INTO recipes (id, name, matched_frac) VALUES (1, 'salad', 1.0)")
        con.executemany("INSERT INTO recipe_ingredients VALUES (1, ?, ?)", [("a", "tomato"), ("b", "onion")])
    monkeypatch.setattr(database, "CORPUS_PATH", corpus)
    con = database.connect(mine)
    con.execute("INSERT INTO inventory (canonical) VALUES ('tomato')")
    con.commit()
    other = sqlite3.connect(mine, timeout=0, isolation_level=None)
    tried = []

    def change_something():  # called while the search is running
        other.execute("BEGIN EXCLUSIVE")
        other.execute("ROLLBACK")
        tried.append(1)

    class Watched(sqlite3.Connection):
        def execute(self, sql, *args):
            if "recipe_ingredients" in sql:
                self.set_progress_handler(change_something, 1)
            return super().execute(sql, *args)

    plain = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: plain(*a, factory=Watched, **kw))
    con = database.connect(mine)
    for found in (recipes.cookable(con, max_missing=1), recipes.missing_sets(con)):
        assert [r["id"] for r in found] == [1]
        assert list(found[0]["missing"]) == ["onion"]
    assert tried


def test_other_websites_can_neither_read_nor_change_anything(client):
    # D81
    other = {"origin": "https://example.com", "sec-fetch-site": "cross-site"}
    assert "access-control-allow-origin" not in client.get("/api/inventory", headers=other).headers
    ask = {**other, "access-control-request-method": "POST"}
    assert "access-control-allow-origin" not in client.options("/api/inventory", headers=ask).headers
    assert client.post("/api/inventory", json={"items": ["onion"]}, headers=other).status_code == 403
    assert client.delete("/api/inventory/onion", headers=other).status_code == 403
    # A link from another website still opens the app, and Forkcast's own pages work.
    assert client.get("/api/session", headers=other).status_code == 200
    own = {"origin": "http://testserver", "sec-fetch-site": "same-origin"}
    assert client.post("/api/inventory", json={"items": ["onion"]}, headers=own).status_code == 200


def test_unrecognised_ingredients_get_did_you_mean_suggestions(client, db):
    # D46: a close spelling is offered, never added on its own; a brand gets nothing.
    r = client.post("/api/inventory", json={"items": ["chiken", "Arla", "onion"]}).json()
    assert r["added"] + r["already"] == ["onion"] and r["unknown"] == ["chiken", "Arla"]
    assert r["suggestions"] == {"chiken": ["chicken"]}
    kitchen = {row["canonical"] for row in db.execute("SELECT canonical FROM inventory")}
    assert "chiken" not in kitchen and "Arla" not in kitchen


def test_the_kitchen_adds_each_food_once_and_says_what_was_there(client, db):
    # D66: "Tomaten, tomatoes" said "Added tomato, tomato" though tomato was there.
    db.execute("DELETE FROM inventory WHERE canonical IN ('onion', 'yeast')")
    db.commit()
    client.post("/api/inventory", json={"items": ["onion"]})
    r = client.post("/api/inventory", json={"items": ["Zwiebeln", "onions", "yeast", "Hefe"]}).json()
    assert r["added"] == ["yeast"] and r["already"] == ["onion"]
    assert client.post("/api/inventory", json={"items": ["x" * 101]}).status_code == 422
    assert client.post("/api/inventory", json={"items": ["rice"] * 51}).status_code == 422


def test_german_names_can_be_added_to_the_kitchen(client, db):
    r = client.post("/api/inventory", json={"items": ["Zwiebeln", "Hähnchenbrust"]}).json()
    assert r["added"] + r["already"] == ["onion", "chicken"] and r["unknown"] == []


def test_the_kitchen_knows_the_logging_words_and_says_oats(client, monkeypatch):
    # D60: "Leinsamen" found nothing in the kitchen, though Log a meal knew it;
    # and the kitchen listed "Oat". English "paprika" stays the spice there.
    vocab = VOCAB + ["flaxseed", "oat", "paprika", "bell_pepper"]
    main.normalizer = Normalizer(vocab)
    r = client.post("/api/inventory", json={"items": ["Leinsamen", "oat", "paprika"]}).json()
    assert r["added"] == ["flaxseed", "oat", "paprika"] and r["unknown"] == []
    assert r["added_names"] == ["flaxseeds", "oats", "paprika"]
    names = {i["canonical"]: i["name"] for i in client.get("/api/inventory").json()["items"]}
    assert names["oat"] == "oats" and names["flaxseed"] == "flaxseeds"


# D49: meals built from ingredients and grams, with USDA values per ingredient.

FOOD_VOCAB = VOCAB + ["banana", "garam_masala", "oat", "chickpea"]
KCAL = {c: r["kcal"] for c, r in foods.table().items()}


REAL_TEACHES_TASTE = foods.teaches_taste
REAL_TASTE_INGREDIENTS = foods.taste_ingredients


@pytest.fixture
def foods_client(client, monkeypatch):
    main.normalizer = Normalizer(FOOD_VOCAB)
    # Whether a meal can be rated needs the Epicure weights; test_taste checks
    # the real rule. Here: two or more non-staples, so these tests stay offline.
    monkeypatch.setattr(foods, "teaches_taste", lambda cs: len(set(cs) - STAPLES) >= 2)
    monkeypatch.setattr(foods, "taste_ingredients", lambda cs: [c for c in dict.fromkeys(cs) if c and c not in STAPLES])
    return client


def test_a_food_comes_with_its_values_and_portions(foods_client):
    body = foods_client.get("/api/foods", params={"q": "bananas"}).json()
    food = body["food"]
    assert food["canonical"] == "banana"
    assert food["usda"] == "Bananas, raw"
    assert food["checked"] is True
    assert food["per_100g"]["calories"] == KCAL["banana"]
    assert {"label": "1 medium", "grams": 118.0} in food["portions"]
    assert food["cooked"] is None  # nobody weighs a cooked banana


def test_rice_can_be_weighed_dry_or_cooked(foods_client):
    food = foods_client.get("/api/foods", params={"q": "rice"}).json()["food"]
    assert food["per_100g"]["calories"] == KCAL["rice"]
    assert food["cooked"]["per_100g"]["calories"] == foods.table()["rice"]["cooked"]["kcal"]
    assert food["cooked"]["per_100g"]["calories"] < food["per_100g"]["calories"] / 2


def test_german_names_find_the_food(foods_client):
    assert foods_client.get("/api/foods", params={"q": "Milch"}).json()["food"]["canonical"] == "milk"


def test_a_known_ingredient_without_values_says_which_it_is(foods_client):
    body = foods_client.get("/api/foods", params={"q": "garam masala"}).json()
    assert body["canonical"] == "garam_masala"
    assert body["food"] is None  # no good USDA food: left without values


def test_an_unknown_food_finds_nothing(foods_client):
    body = foods_client.get("/api/foods", params={"q": "zzz"}).json()
    assert body["canonical"] is None and body["food"] is None


def test_a_built_meal_is_totalled_by_the_server(foods_client, profile):
    res = foods_client.post("/api/meals", json={
        "name": "Smoothie",
        "ingredients": [{"canonical": "banana", "grams": 120}, {"canonical": "milk", "grams": 200}],
    })
    assert res.status_code == 200
    expected = round(KCAL["banana"] * 1.2 + KCAL["milk"] * 2, 1)
    assert res.json()["calories"] == expected
    day = foods_client.get("/api/day").json()
    meal = day["meals"][0]
    assert meal["calories"] == day["totals"]["calories"] == expected
    assert [(i["name"], i["grams"]) for i in meal["ingredients"]] == [("banana", 120), ("milk", 200)]


def test_cooked_rice_counts_as_cooked_rice(foods_client):
    def kcal(cooked):
        return foods_client.post("/api/meals", json={
            "name": "Rice", "ingredients": [{"canonical": "rice", "grams": 150, "cooked": cooked}],
        }).json()["calories"]
    assert kcal(True) == round(foods.table()["rice"]["cooked"]["kcal"] * 1.5, 1)
    assert kcal(False) == round(KCAL["rice"] * 1.5, 1)


def test_an_ingredient_without_values_is_refused_by_name(foods_client):
    res = foods_client.post("/api/meals", json={
        "name": "Curry", "ingredients": [{"canonical": "garam_masala", "grams": 5}],
    })
    assert res.status_code == 422
    assert res.json()["detail"] == "No nutrition values for garam masala."


def test_a_cooked_form_that_doesnt_exist_is_refused(foods_client):
    res = foods_client.post("/api/meals", json={
        "name": "Banana", "ingredients": [{"canonical": "banana", "grams": 100, "cooked": True}],
    })
    assert res.status_code == 422


def test_a_meal_needs_its_numbers_or_its_ingredients(foods_client):
    assert foods_client.post("/api/meals", json={"name": "Something"}).status_code == 422
    assert foods_client.post("/api/meals", json={"name": "Half", "calories": 300}).status_code == 422


def test_a_huge_built_meal_is_refused(foods_client):
    res = foods_client.post("/api/meals", json={
        "name": "Oil", "ingredients": [{"canonical": "salt", "grams": 1}, {"canonical": "egg", "grams": 4000}],
    })
    assert res.status_code == 422 and "5,000 kcal" in res.json()["detail"]


def test_typed_meals_and_single_foods_cant_be_rated(foods_client):
    foods_client.post("/api/meals", json={"name": "Toast", "calories": 200,
                                          "protein_g": 6, "carbs_g": 30, "fat_g": 6})
    foods_client.post("/api/meals", json={"name": "Banana", "ingredients": [{"canonical": "banana", "grams": 118}]})
    meals = foods_client.get("/api/day").json()["meals"]
    assert [m["rateable"] for m in meals] == [False, False]
    assert meals[0]["ingredients"] == []
    assert "typed as numbers" in meals[0]["rate_note"]
    assert "single food" in meals[1]["rate_note"]


def test_a_two_food_meal_says_which_food_counts(foods_client, monkeypatch):
    # D60: "Skyr, banana" has two foods, but skyr isn't a recipe ingredient.
    monkeypatch.setattr(foods, "teaches_taste", REAL_TEACHES_TASTE)
    monkeypatch.setattr(foods, "taste_ingredients", REAL_TASTE_INGREDIENTS)
    monkeypatch.setattr(embeddings, "ingredient_vector", lambda c, model: [1.0] if c != "skyr" else None)
    foods_client.post("/api/meals", json={"name": "Skyr, banana", "ingredients": [
        {"canonical": "skyr", "grams": 150}, {"canonical": "banana", "grams": 118}]})
    meal = foods_client.get("/api/day").json()["meals"][0]
    assert meal["rateable"] is False
    assert "single food" not in meal["rate_note"]
    assert "only banana is a recipe ingredient" in meal["rate_note"]


def test_deleting_a_built_meal_deletes_what_it_was_made_of(foods_client, db):
    mid = foods_client.post("/api/meals", json={
        "name": "Smoothie", "ingredients": [{"canonical": "banana", "grams": 120}],
    }).json()["meal_log_id"]
    assert foods_client.delete(f"/api/meals/{mid}").status_code == 200
    assert db.execute("SELECT COUNT(*) FROM meal_ingredients").fetchone()[0] == 0


# D50: log again, recent meals and favourites.

def _typed(client, name, kcal=300):
    return client.post("/api/meals", json={"name": name, "calories": kcal, "protein_g": 10,
                                           "carbs_g": 30, "fat_g": 10}).json()["meal_log_id"]


def test_recent_meals_are_the_latest_of_each_name(foods_client, db):
    _typed(foods_client, "Toast", 200)
    _typed(foods_client, "toast ", 250)  # same meal, later and a bit bigger
    built = foods_client.post("/api/meals", json={
        "name": "Smoothie", "ingredients": [{"canonical": "banana", "grams": 120}],
    }).json()["meal_log_id"]
    db.execute("INSERT INTO meal_log (recipe_id, name, calories) VALUES (1, 'x', 500)")  # a cooked recipe
    db.commit()
    meals = foods_client.get("/api/meals/recent").json()["meals"]
    assert [m["name"] for m in meals] == ["Smoothie", "toast "]
    assert meals[0]["meal_id"] == built and meals[0]["ingredients"][0]["canonical"] == "banana"
    assert meals[1]["calories"] == 250


def test_old_meals_drop_out_unless_they_are_favourites(foods_client, db):
    old = _typed(foods_client, "Christmas stollen")
    _typed(foods_client, "Pancakes")
    db.execute("UPDATE meal_log SET logged_at = datetime('now', '-40 days') WHERE name IN ('Christmas stollen', 'Pancakes')")
    db.commit()
    assert foods_client.get("/api/meals/recent").json()["meals"] == []
    assert foods_client.put(f"/api/meals/{old}/favourite", json={"favourite": True}).status_code == 200
    meals = foods_client.get("/api/meals/recent").json()["meals"]
    assert [(m["name"], m["favourite"]) for m in meals] == [("Christmas stollen", True)]


def test_favourites_come_first_and_survive_deleting_an_entry(foods_client):
    a = _typed(foods_client, "Porridge")
    _typed(foods_client, "Salad")
    foods_client.put(f"/api/meals/{a}/favourite", json={"favourite": True})
    b = foods_client.post(f"/api/meals/{a}/again").json()["meal_log_id"]
    foods_client.delete(f"/api/meals/{a}")
    meals = foods_client.get("/api/meals/recent").json()["meals"]
    assert [(m["name"], m["favourite"], m["meal_id"]) for m in meals] == [("Porridge", True, b), ("Salad", False, meals[1]["meal_id"])]
    foods_client.put(f"/api/meals/{b}/favourite", json={"favourite": False})
    assert [m["favourite"] for m in foods_client.get("/api/meals/recent").json()["meals"]] == [False, False]


def test_logging_again_copies_the_numbers_and_the_ingredients(foods_client):
    first = foods_client.post("/api/meals", json={
        "name": "Rice bowl", "ingredients": [{"canonical": "rice", "grams": 150, "cooked": True},
                                             {"canonical": "egg", "grams": 50}],
    }).json()["meal_log_id"]
    again = foods_client.post(f"/api/meals/{first}/again").json()["meal_log_id"]
    meals = {m["id"]: m for m in foods_client.get("/api/day").json()["meals"]}
    assert meals[again]["calories"] == meals[first]["calories"]
    assert meals[again]["ingredients"] == meals[first]["ingredients"]


def test_a_cooked_recipe_isnt_logged_again_here(foods_client, db):
    cur = db.execute("INSERT INTO meal_log (recipe_id, name, calories) VALUES (1, 'x', 500)")
    db.commit()
    assert foods_client.post(f"/api/meals/{cur.lastrowid}/again").status_code == 404
    assert foods_client.post("/api/meals/999/again").status_code == 404
    assert foods_client.put("/api/meals/999/favourite", json={"favourite": True}).status_code == 404


# D51: scanned products in a built meal.

SKYR = {"name": "Skyr Natur", "barcode": "4011800527911", "calories_100g": 63,
        "protein_g_100g": 11, "carbs_g_100g": 4, "fat_g_100g": 0.2}


def test_a_product_and_an_ingredient_make_one_meal(foods_client):
    res = foods_client.post("/api/meals", json={
        "name": "Skyr with banana",
        "ingredients": [{"canonical": "banana", "grams": 118}],
        "products": [{**SKYR, "grams": 150}],
    })
    assert res.status_code == 200
    assert res.json()["calories"] == round(KCAL["banana"] * 1.18 + 63 * 1.5, 1)
    meal = foods_client.get("/api/day").json()["meals"][0]
    assert [(i["name"], i["grams"], i["product"]) for i in meal["ingredients"]] == [
        ("banana", 118, False), ("Skyr Natur", 150, True)]


def test_a_meal_of_products_alone_is_built_too(foods_client):
    res = foods_client.post("/api/meals", json={"name": "Skyr", "products": [{**SKYR, "grams": 200}]})
    assert res.json()["protein_g"] == 22


def test_a_product_needs_all_four_values(foods_client):
    incomplete = {k: v for k, v in SKYR.items() if k != "fat_g_100g"}
    res = foods_client.post("/api/meals", json={"name": "Skyr", "products": [{**incomplete, "grams": 150}]})
    assert res.status_code == 422
    impossible = {**SKYR, "protein_g_100g": 140}  # more than 100 g in 100 g
    assert foods_client.post("/api/meals", json={"name": "Skyr", "products": [{**impossible, "grams": 1}]}).status_code == 422


def test_a_products_name_is_matched_for_taste(foods_client, db):
    foods_client.post("/api/meals", json={
        "name": "Milk and rice", "products": [{**SKYR, "name": "Whole milk", "grams": 200}],
        "ingredients": [{"canonical": "rice", "grams": 100}],
    })
    assert db.execute("SELECT canonical FROM meal_products").fetchone()[0] == "milk"
    meal = foods_client.get("/api/day").json()["meals"][0]
    assert meal["rateable"] is True  # rice and milk: two real ingredients


def test_logging_again_and_deleting_carry_the_products(foods_client, db):
    first = foods_client.post("/api/meals", json={"name": "Skyr", "products": [{**SKYR, "grams": 150}]}).json()["meal_log_id"]
    again = foods_client.post(f"/api/meals/{first}/again").json()["meal_log_id"]
    meals = {m["id"]: m for m in foods_client.get("/api/day").json()["meals"]}
    assert meals[again]["ingredients"] == meals[first]["ingredients"]
    foods_client.delete(f"/api/meals/{first}")
    foods_client.delete(f"/api/meals/{again}")
    assert db.execute("SELECT COUNT(*) FROM meal_products").fetchone()[0] == 0


# D73: earlier meals put together into a new one ("Add to meal").

# "Oats with honey", typed as 420 kcal: one meal is a 100 g stand-in row.
OATS_MEAL = {"name": "Oats with honey", "barcode": None, "grams": 100, "calories_100g": 420,
             "protein_g_100g": 12, "carbs_g_100g": 70, "fat_g_100g": 9, "meals": 1}


def test_a_typed_meal_joins_whole_and_stays_whole(foods_client, db):
    first = foods_client.post("/api/meals", json={
        "name": "My breakfast", "source": "earlier",
        "ingredients": [{"canonical": "banana", "grams": 118}],
        "products": [{**OATS_MEAL, "grams": 150, "meals": 1.5}],
    }).json()
    assert first["calories"] == round(KCAL["banana"] * 1.18 + 420 * 1.5, 1)
    row = foods_client.get("/api/day").json()["meals"][0]["ingredients"][1]
    assert (row["name"], row["meals"], row["product"]) == ("Oats with honey", 1.5, True)
    # Its name says nothing sure about what's in it, so it teaches no taste.
    assert db.execute("SELECT canonical FROM meal_products").fetchone()[0] is None
    # Log again and Undo keep it whole.
    again = foods_client.post(f"/api/meals/{first['meal_log_id']}/again").json()["meal_log_id"]
    snapshot = foods_client.delete(f"/api/meals/{again}").json()["meal"]
    assert snapshot["products"][0]["meals"] == 1.5
    assert foods_client.post("/api/meals/restore", json=snapshot).status_code == 200
    rows = [m["ingredients"][1]["meals"] for m in foods_client.get("/api/day").json()["meals"]]
    assert rows == [1.5, 1.5]
    # A product from a scan isn't one.
    foods_client.post("/api/meals", json={"name": "Skyr", "products": [{**SKYR, "grams": 150}]})
    assert db.execute("SELECT meals FROM meal_products WHERE name = 'Skyr Natur'").fetchone()[0] is None


def test_earlier_meals_can_bring_up_to_twenty_products(foods_client):
    many = [{**SKYR, "grams": 10}] * 20
    assert foods_client.post("/api/meals", json={"name": "Lots", "products": many}).status_code == 200
    assert foods_client.post("/api/meals", json={"name": "Too many", "products": many + many[:1]}).status_code == 422


# D74: a whole pot, and the portion of it eaten.

def test_a_pot_counts_the_portion_eaten(foods_client, db):
    pot = {"name": "Banana oat pot", "ingredients": [{"canonical": "banana", "grams": 472}],
           "products": [{**SKYR, "grams": 400}], "pot": 4}
    whole = KCAL["banana"] * 4.72 + 63 * 4
    res = foods_client.post("/api/meals", json=pot).json()
    assert res["calories"] == pytest.approx(whole / 4, abs=0.2)  # one portion when none is said
    meal = foods_client.get("/api/day").json()["meals"][0]
    assert (meal["pot"], meal["portions"]) == (4, 1)
    # The ingredients stay the whole pot, to edit or log again.
    assert [i["grams"] for i in meal["ingredients"]] == [472, 400]
    two = foods_client.post("/api/meals", json={**pot, "portions": 2}).json()
    assert two["calories"] == pytest.approx(whole / 2, abs=0.2)
    # Log again: the same share of the same pot. Edit: a new share.
    again = foods_client.post(f"/api/meals/{res['meal_log_id']}/again").json()["meal_log_id"]
    meals = {m["id"]: m for m in foods_client.get("/api/day").json()["meals"]}
    assert (meals[again]["calories"], meals[again]["pot"], meals[again]["portions"]) == (res["calories"], 4, 1)
    edited = foods_client.put(f"/api/meals/{again}", json={**pot, "portions": 1.5}).json()
    assert edited["calories"] == pytest.approx(whole * 1.5 / 4, abs=0.2)
    # Undo keeps the pot.
    snapshot = foods_client.delete(f"/api/meals/{again}").json()["meal"]
    assert (snapshot["pot"], snapshot["portions"]) == (4, 1.5)
    foods_client.post("/api/meals/restore", json=snapshot)
    assert any(m["portions"] == 1.5 for m in foods_client.get("/api/day").json()["meals"])
    # Log again lists it with its portion's numbers and the pot.
    recent = foods_client.get("/api/meals/recent").json()["meals"][0]
    assert recent["pot"] == 4 and recent["calories"] < whole


def test_a_pot_needs_ingredients_and_no_more_eaten_than_made(foods_client):
    typed = {"name": "Stew", "calories": 800, "protein_g": 40, "carbs_g": 60, "fat_g": 30, "pot": 4}
    assert foods_client.post("/api/meals", json=typed).status_code == 422
    pot = {"name": "Banana pot", "ingredients": [{"canonical": "banana", "grams": 472}]}
    assert foods_client.post("/api/meals", json={**pot, "pot": 4, "portions": 5}).status_code == 422
    assert foods_client.post("/api/meals", json={**pot, "portions": 1}).status_code == 422  # portions of what?
    assert foods_client.post("/api/meals", json={**pot, "pot": 1}).status_code == 422  # one portion isn't a pot
    # A pot bigger than 5,000 kcal is fine when the portion isn't.
    big = {"name": "Party pot", "ingredients": [{"canonical": "banana", "grams": 5000}] * 2, "pot": 10}
    assert foods_client.post("/api/meals", json=big).status_code == 200


# D75: what's left of a pot, in the kitchen.

CHILI = {"name": "Chili", "ingredients": [{"canonical": "banana", "grams": 472}],
         "products": [{**SKYR, "grams": 400}], "pot": 4}


def test_the_rest_of_a_pot_waits_in_the_kitchen(foods_client, db):
    stocked = db.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]
    first = foods_client.post("/api/meals", json={**CHILI, "keep": True}).json()
    assert first["leftover_id"] is not None
    [left] = foods_client.get("/api/leftovers").json()["items"]
    assert (left["name"], left["portions_left"], left["pot"], left["frozen"], left["stale"]) == ("Chili", 3, 4, False, False)
    assert left["per_portion"]["calories"] == first["calories"]
    # Eating a portion logs the same share of the same pot and counts down.
    eaten = foods_client.post(f"/api/leftovers/{left['id']}/eat").json()
    assert eaten["portions_left"] == 2 and eaten["calories"] == pytest.approx(first["calories"], abs=0.2)
    meal = next(m for m in foods_client.get("/api/day").json()["meals"] if m["id"] == eaten["meal_log_id"])
    assert (meal["pot"], meal["portions"], len(meal["ingredients"])) == (4, 1, 2)
    # Undo: the meal goes, the portion comes back.
    foods_client.delete(f"/api/meals/{eaten['meal_log_id']}")
    foods_client.put(f"/api/leftovers/{left['id']}", json={"portions_left": 3})
    assert foods_client.get("/api/leftovers").json()["items"][0]["portions_left"] == 3
    # The pot's own copy: deleting the first meal doesn't take the leftovers with it.
    foods_client.delete(f"/api/meals/{first['meal_log_id']}")
    assert foods_client.post(f"/api/leftovers/{left['id']}/eat", json={"portions": 3}).json()["portions_left"] == 0
    assert foods_client.get("/api/leftovers").json()["items"] == []  # eaten up: gone from the kitchen
    assert foods_client.post(f"/api/leftovers/{left['id']}/eat").status_code == 404
    # Leftovers aren't ingredients: the kitchen list doesn't change.
    assert db.execute("SELECT COUNT(*) FROM inventory").fetchone()[0] == stocked


def test_only_what_is_left_can_be_eaten_and_only_a_pot_is_kept(foods_client):
    lid = foods_client.post("/api/meals", json={**CHILI, "portions": 3, "keep": True}).json()["leftover_id"]
    assert foods_client.post(f"/api/leftovers/{lid}/eat", json={"portions": 2}).status_code == 422
    plate = {"name": "Plate", "ingredients": [{"canonical": "banana", "grams": 118}], "keep": True}
    assert foods_client.post("/api/meals", json=plate).status_code == 422
    # A pot eaten up at once leaves nothing to keep.
    assert foods_client.post("/api/meals", json={**CHILI, "portions": 4, "keep": True}).json()["leftover_id"] is None
    # And without keep, nothing goes into the kitchen.
    foods_client.post("/api/meals", json=CHILI)
    assert len(foods_client.get("/api/leftovers").json()["items"]) == 1


def test_the_fridge_asks_after_four_days_and_the_freezer_does_not(foods_client, db):
    lid = foods_client.post("/api/meals", json={**CHILI, "keep": True}).json()["leftover_id"]
    db.execute("UPDATE leftovers SET made_at = datetime('now', '-5 days'), fridge_since = datetime('now', '-5 days')")
    db.commit()
    assert foods_client.get("/api/leftovers").json()["items"][0]["stale"] is True
    frozen = foods_client.put(f"/api/leftovers/{lid}", json={"frozen": True}).json()["items"][0]
    assert frozen["frozen"] is True and frozen["stale"] is False and frozen["fridge_days"] is None
    # Out of the freezer, the fridge days start again.
    thawed = foods_client.put(f"/api/leftovers/{lid}", json={"frozen": False}).json()["items"][0]
    assert thawed["stale"] is False and thawed["fridge_days"] < 0.1
    assert foods_client.delete(f"/api/leftovers/{lid}").json()["items"] == []
    assert foods_client.delete(f"/api/leftovers/{lid}").status_code == 404


# D52: serving and pack sizes from Open Food Facts.

@pytest.mark.parametrize("value, unit, expected", [
    (30, "g", 30.0), ("30", "g", 30.0), (250, "ml", 250.0), (30, None, 30.0),
    (1, "oz", None), (0, "g", None), (5000, "g", None), ("a scoop", "g", None), (None, None, None),
])
def test_serving_sizes_are_grams_or_nothing(value, unit, expected):
    from app import nutrition
    assert nutrition._grams(value, unit, nutrition.MAX_SERVING_G) == expected


def test_a_products_serving_is_kept_with_it(client, monkeypatch):
    from app import nutrition
    powder = {"barcode": "4012345678901", "name": "Whey protein", "brand": None, "calories_100g": 380,
              "protein_g_100g": 78, "carbs_g_100g": 6, "fat_g_100g": 5, "source": "openfoodfacts",
              "serving_g": 30.0, "pack_g": 1000.0}
    calls = []
    monkeypatch.setattr(nutrition, "fetch_off", lambda code: calls.append(code) or powder)
    first = client.get("/api/nutrition/barcode/4012345678901").json()["product"]
    again = client.get("/api/nutrition/barcode/4012345678901").json()["product"]
    assert (first["serving_g"], first["pack_g"]) == (30.0, 1000.0)
    assert (again["serving_g"], again["pack_g"]) == (30.0, 1000.0)  # from the cache
    assert len(calls) == 1


# D54: the amount from last time.

def test_a_typed_food_remembers_the_amount_from_last_time(foods_client):
    assert foods_client.get("/api/foods", params={"q": "rice"}).json()["food"]["last"] is None
    foods_client.post("/api/meals", json={"name": "Rice", "ingredients": [{"canonical": "rice", "grams": 200, "cooked": True}]})
    foods_client.post("/api/meals", json={"name": "Bowl", "ingredients": [{"canonical": "rice", "grams": 150, "cooked": True},
                                                                          {"canonical": "egg", "grams": 50}]})
    assert foods_client.get("/api/foods", params={"q": "Reis"}).json()["food"]["last"] == {"grams": 150, "cooked": True,
                                                                                         "canned": False}


def test_a_typed_meal_or_a_deleted_one_doesnt_count(foods_client):
    mid = foods_client.post("/api/meals", json={"name": "Rice", "ingredients": [{"canonical": "rice", "grams": 80}]}).json()["meal_log_id"]
    foods_client.delete(f"/api/meals/{mid}")
    assert foods_client.get("/api/foods", params={"q": "rice"}).json()["food"]["last"] is None


def test_a_scanned_product_remembers_its_grams_by_barcode(foods_client, monkeypatch):
    from app import nutrition
    monkeypatch.setattr(nutrition, "fetch_off", lambda code: {**SKYR, "brand": None, "source": "openfoodfacts",
                                                              "barcode": code, "serving_g": 150.0, "pack_g": 450.0})
    code = SKYR["barcode"]
    assert foods_client.get(f"/api/nutrition/barcode/{code}").json()["product"]["last_grams"] is None
    foods_client.post("/api/meals", json={"name": "Skyr", "products": [{**SKYR, "grams": 200}]})
    assert foods_client.get(f"/api/nutrition/barcode/{code}").json()["product"]["last_grams"] == 200


# D55-D59: from the UX review.

def test_everyday_words_find_the_food_people_mean(client, monkeypatch):
    from app import foods
    main.normalizer = Normalizer(VOCAB + ["oat", "bell_pepper", "paprika", "coffee", "quark", "oat_milk"])
    def food(q):
        return client.get("/api/foods", params={"q": q}).json()["food"]
    assert food("Paprika")["canonical"] == "bell_pepper"  # the vegetable, in a meal
    assert food("Paprikapulver")["canonical"] == "paprika"
    assert food("Proteinpulver")["canonical"] == "protein_powder"
    assert food("Whey")["canonical"] == "protein_powder"
    assert food("Kaffee")["canonical"] == "coffee"
    assert food("Haferdrink")["source"] == "openfoodfacts"
    assert food("Magerquark")["per_100g"]["protein_g"] > 10
    assert food("Reis gekocht")["start_cooked"] is True
    assert food("rice")["start_cooked"] is False
    assert {"label": "1 glass", "grams": 250.0} in food("Milch")["portions"]
    assert food("Haferflocken")["name"] == "oats"


def test_a_meal_can_be_logged_for_yesterday_but_not_tomorrow(foods_client):
    from datetime import datetime, timedelta, timezone
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    meal = {"name": "Toast", "calories": 200, "protein_g": 6, "carbs_g": 30, "fat_g": 6}
    assert foods_client.post("/api/meals", json={**meal, "logged_at": yesterday}).status_code == 200
    day = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    assert [m["name"] for m in foods_client.get("/api/day", params={"date": day, "tz": 0}).json()["meals"]] == ["Toast"]
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    assert foods_client.post("/api/meals", json={**meal, "logged_at": tomorrow}).status_code == 422
    assert foods_client.post("/api/meals", json={**meal, "logged_at": "2026-01-01T12:00:00"}).status_code == 422


def test_a_meal_can_be_edited_in_place(foods_client):
    mid = foods_client.post("/api/meals", json={"name": "Porridge", "ingredients": [{"canonical": "oat", "grams": 50}]}).json()["meal_log_id"]
    foods_client.post(f"/api/meals/{mid}/rate", json={"liked": True})
    res = foods_client.put(f"/api/meals/{mid}", json={"name": "Big porridge", "ingredients": [{"canonical": "oat", "grams": 80}]})
    assert res.status_code == 200
    meal = foods_client.get("/api/day").json()["meals"][0]
    assert (meal["id"], meal["name"], meal["ingredients"][0]["grams"], meal["liked"]) == (mid, "Big porridge", 80, 1)


def test_a_deleted_meal_comes_back_with_undo(foods_client):
    mid = foods_client.post("/api/meals", json={
        "name": "Skyr bowl", "ingredients": [{"canonical": "banana", "grams": 118}], "products": [{**SKYR, "grams": 150}],
    }).json()["meal_log_id"]
    before = foods_client.get("/api/day").json()["meals"][0]
    snapshot = foods_client.delete(f"/api/meals/{mid}").json()["meal"]
    assert foods_client.get("/api/day").json()["meals"] == []
    assert foods_client.post("/api/meals/restore", json=snapshot).status_code == 200
    after = foods_client.get("/api/day").json()["meals"][0]
    assert (after["name"], after["calories"], after["logged_at"], after["ingredients"]) == \
        (before["name"], before["calories"], before["logged_at"], before["ingredients"])


def test_a_cooked_recipe_can_count_two_servings(client):
    r = client.post("/api/recipes/1/cooked", json={"servings": 2}).json()
    meal = client.get("/api/day").json()["meals"][0]
    assert (meal["calories"], meal["servings"]) == (1000.0, 2.0)  # recipe 1: 500 kcal a serving
    client.put(f"/api/meals/{r['meal_log_id']}/servings", json={"servings": 1})
    meal = client.get("/api/day").json()["meals"][0]
    assert (meal["calories"], meal["servings"]) == (500.0, None)
    assert client.put(f"/api/meals/{r['meal_log_id']}", json={"name": "x", "calories": 1, "protein_g": 1,
                                                              "carbs_g": 1, "fat_g": 1}).status_code == 422


def test_worth_buying_leaves_out_desserts_when_losing_weight(client, db, monkeypatch):
    from app import shopping
    monkeypatch.setattr(shopping, "sweet_ids", lambda con: frozenset({3, 4, 5}))  # the yeast recipes
    assert client.get("/api/shopping").json()["items"][0]["canonical"] == "yeast"
    db.execute("INSERT INTO profile (id, sex, age, height_cm, weight_kg, activity, goal) VALUES (1,'f',30,170,70,'moderate','cut')")
    db.commit()
    body = client.get("/api/shopping").json()
    assert body["without_desserts"] is True
    assert "yeast" not in [i["canonical"] for i in body["items"]]


def test_a_typed_line_adds_several_foods_with_amounts(foods_client):
    # D61: "Banana, 2 eggs" is two rows; banana carries last time's amount (D54).
    foods_client.post("/api/meals", json={"name": "Banana", "ingredients": [{"canonical": "banana", "grams": 150}]})
    body = foods_client.get("/api/foods/line", params={"q": "Banana, 2 eggs, Blubberkraut"}).json()
    banana, egg = body["parts"]
    assert banana["food"]["canonical"] == "banana" and banana["food"]["last"]["grams"] == 150
    assert egg["food"]["canonical"] == "egg" and egg["count"] == 2 and egg["portion"] == "1 large"
    assert [m["query"] for m in body["missing"]] == ["Blubberkraut"]
    # D62: a dish is its parts, and logging them gives the dish's values.
    capp = foods_client.get("/api/foods/line", params={"q": "Cappuccino"}).json()
    assert capp["dishes"] == ["cappuccino"] and [p["dish"] for p in capp["parts"]] == ["cappuccino"] * 2


def test_a_canned_ingredient_is_logged_kept_and_put_back(foods_client):
    # D64: canned chickpeas have their own values, come back as last time's
    # form, and survive an undo.
    mid = foods_client.post("/api/meals", json={"name": "Salad", "ingredients": [
        {"canonical": "chickpea", "grams": 200, "canned": True}, {"canonical": "banana", "grams": 100}]}).json()["meal_log_id"]
    meal = foods_client.get("/api/day").json()["meals"][0]
    assert meal["ingredients"][0]["canned"] is True
    expect = round(2 * foods.table()["chickpea"]["canned"]["kcal"] + foods.table()["banana"]["kcal"], 0)
    assert abs(meal["calories"] - expect) <= 1
    last = foods_client.get("/api/foods", params={"q": "chickpeas"}).json()["food"]["last"]
    assert last == {"grams": 200, "cooked": False, "canned": True}
    snap = foods_client.delete(f"/api/meals/{mid}").json()["meal"]
    foods_client.post("/api/meals/restore", json=snap)
    assert foods_client.get("/api/day").json()["meals"][0]["ingredients"][0]["canned"] is True
    bad = foods_client.post("/api/meals", json={"name": "x", "ingredients": [{"canonical": "banana", "grams": 1, "canned": True}]})
    assert bad.status_code == 422 and "no canned form" in bad.json()["detail"]


# --- D71: the shopping list ---


def test_the_shopping_list_adds_once_and_says_why(client):
    r = client.post("/api/list", json={"items": ["yeast", "chicken"], "reason": "ran_out"}).json()
    assert r["added"] and r["unknown"] == []
    again = client.post("/api/list", json={"items": ["yeast"], "reason": "missing"}).json()
    assert again["added"] == [] and len(again["already"]) == 1
    items = {i["canonical"]: i for i in client.get("/api/list").json()["items"]}
    assert items["yeast"]["reason"] == "ran_out"  # the first reason stays
    assert items["chicken"]["in_kitchen"] is True and items["yeast"]["in_kitchen"] is False


def test_bought_moves_into_the_kitchen_and_off_the_list(client, db):
    client.post("/api/list", json={"items": ["yeast", "milk"]})
    r = client.post("/api/list/bought", json={"items": ["yeast", "unicorn"]}).json()
    assert len(r["moved"]) == 1
    assert [i["canonical"] for i in r["items"]] == ["milk"]
    assert db.execute("SELECT 1 FROM inventory WHERE canonical = 'yeast'").fetchone() is not None


def test_removing_from_the_list(client):
    client.post("/api/list", json={"items": ["yeast"]})
    assert client.delete("/api/list/yeast").json()["items"] == []
    assert client.delete("/api/list/yeast").status_code == 200  # already gone: fine


def test_the_list_refuses_odd_input(client):
    assert client.post("/api/list", json={"items": []}).status_code == 422
    assert client.post("/api/list", json={"items": ["x" * 81]}).status_code == 422
    assert client.post("/api/list", json={"items": ["yeast"], "reason": "because"}).status_code == 422


# D79: metric recipes.
def test_a_recipe_opens_in_metric(client):
    with main.connect() as con:
        con.execute("UPDATE recipes SET steps = ? WHERE id = 1", ('["preheat oven to 350 degrees"]',))
    r = client.get("/api/recipes/1").json()
    assert r["steps"] == ["preheat oven to 180 °C"] and r["converted"]
    with main.connect() as con:  # the corpus keeps the author's text
        assert "350 degrees" in con.execute("SELECT steps FROM recipes WHERE id = 1").fetchone()[0]
        con.execute("UPDATE recipes SET steps = ? WHERE id = 1", ('["chop the leek"]',))
    r = client.get("/api/recipes/1").json()
    assert r["steps"] == ["chop the leek"] and not r["converted"]
