"""Recipe steps in metric units (D79). The texts are written the way food.com's
are: lower case, spaces around commas and slashes.

The ones that matter most are temperatures: a wrong guess leaves chicken raw or
burns a cake, so the unclear ones must stay as the author wrote them."""

import pytest

from app import metric
from app.metric import step_to_metric, to_metric


@pytest.mark.parametrize(
    "step, expected",
    [
        ("preheat oven to 350 degrees f", "preheat oven to 180 °C"),
        ("preheat oven to 325f", "preheat oven to 160 °C"),
        ("bake at 375 for 20 minutes", "bake at 190 °C for 20 minutes"),
        ("bake in a 400 degree oven", "bake in a 200 °C oven"),
        ("bake at 375-400 degrees", "bake at 190-200 °C"),
        ("bake 375 for 30-35 minutes", "bake 190 °C for 30-35 minutes"),
        ("bake @ 350 until brown", "bake @ 180 °C until brown"),
        ("preheat oven 425", "preheat oven 220 °C"),
        ("heat in a 350-375 oven", "heat in a 180-190 °C oven"),
        ("bake at 350 degs for 20 minutes", "bake at 180 °C for 20 minutes"),
        ("bake in a 350~f oven", "bake in a 180 °C oven"),
        ("bake in a 350foven", "bake in a 180 °C oven"),
        ("bake until a thermometer reads 165f", "bake until a thermometer reads 74 °C"),
        ("lowering the temperature 25f after 15 minutes", "lowering the temperature 15 °C after 15 minutes"),
    ],
)
def test_fahrenheit_becomes_celsius(step, expected):
    assert step_to_metric(step) == expected


@pytest.mark.parametrize(
    "step, expected",
    [
        ("preheat oven to 180c / 350f / gas 4", "preheat oven to 180 °C / gas 4"),
        ("preheat the oven to 350f (175c)", "preheat the oven to 175 °C"),
        ("bake at 200-225c / 390-435f for 13 minutes", "bake at 200-225 °C for 13 minutes"),
        ("bake at 230degrees / 450 f / gas 8", "bake at 230 °C / gas 8"),
        ("heat to 200c or gas mark 6", "heat to 200 °C or gas mark 6"),
        ("preheat oven to 350c", "preheat oven to 180 °C"),  # no oven does 350 °C
    ],
)
def test_the_authors_celsius_is_kept_and_said_once(step, expected):
    assert step_to_metric(step) == expected


def test_meat_is_never_read_as_celsius_above_boiling():
    assert step_to_metric("cook to an internal temperature of 160 degrees") == "cook to an internal temperature of 71 °C"
    celsius_oven = to_metric(["preheat oven to 180c", "roast until the internal temperature is 165 degrees"])
    assert celsius_oven[1] == "roast until the internal temperature is 74 °C"


@pytest.mark.parametrize(
    "step",
    [
        "cook mixture to 180 degrees or until tiny bubbles form",
        "rotate the pan 180 degrees",
        "slice at a 45 degree angle",
        "the temperature will rise another 8-10 degrees",
        "cook for 350 seconds",
        "bake 250 g of the dough",
        "heat 300 ml water in a pan",
    ],
)
def test_an_unclear_number_stays(step):
    assert step_to_metric(step) == step


def test_250_in_a_celsius_recipe_is_celsius():
    assert to_metric(["preheat oven to 220c", "turn the oven up to 250 degrees"])[1] == "turn the oven up to 250 °C"
    assert to_metric(["preheat oven to 220c", "bake at 250 for 5 minutes"])[1] == "bake at 250 for 5 minutes"


def test_a_low_oven_in_a_recipe_that_uses_both_stays():
    assert to_metric(["preheat oven to 300f", "bake at 150 deg"]) == ["preheat oven to 150 °C", "bake at 150 deg"]


def test_food_is_kept_warm_in_fahrenheit():
    assert step_to_metric("keep warm in a 200 degree oven") == "keep warm in a 93 °C oven"
    assert step_to_metric("bake at 225 degrees for 2 hours") == "bake at 107 °C for 2 hours"  # meringues


@pytest.mark.parametrize(
    "step, expected",
    [
        ("add 1 / 2 cup milk", "add 120 ml milk"),
        ("add 1 1 / 2 cups water", "add 360 ml water"),
        ("add 11 / 2 cups water", "add 360 ml water"),  # a typo for 1 1/2
        ("reserve a 1 / 2 cup of broth", "reserve 120 ml of broth"),
        ("add 5 cups of broth", "add 1.2 l of broth"),
        ("stir in 2 cups flour", "stir in 250 g flour"),
        ("melt 1 / 4 c butter", "melt 55 g butter"),
        ("whisk 1 cup milk and flour", "whisk 240 ml milk and flour"),
        ("melt 1 stick of butter", "melt 115 g of butter"),
        ("add 8 oz cream cheese", "add 225 g cream cheese"),
        ("add 8 oz of water", "add 240 ml of water"),
        ("brown 1 - 2 pounds beef", "brown 450-900 g beef"),
        ("roast 20 minutes per pound", "roast 20 minutes per 450 g"),
        ("in a 2-quart casserole", "in a 2 l casserole"),
    ],
)
def test_amounts(step, expected):
    assert step_to_metric(step) == expected


@pytest.mark.parametrize(
    "step, expected",
    [
        ("grease a 9x13 pan", "grease a 23 x 33 cm pan"),
        ("grease a 13 x 9 x 2-inch baking dish", "grease a 33 x 23 x 5 cm baking dish"),
        ("butter a 9-by-13-inch pan", "butter a 23 x 33 cm pan"),
        ("grease 2 9-inch round pans", "grease 2 x 23 cm round pans"),
        ("butter an 8-inch cake pan", "butter a 20 cm cake pan"),
        ("cut into 1 / 4 inch slices", "cut into 6 mm slices"),
        ("cut into 1 / 2 to 1 inch pieces", "cut into 1.5 to 2.5 cm pieces"),
        ("roll to approx 1 1 / 2inches", "roll to approx 4 cm"),
        ("slice into 1 cm / 1 / 2 inch pieces", "slice into 1 cm pieces"),
    ],
)
def test_lengths(step, expected):
    assert step_to_metric(step) == expected


@pytest.mark.parametrize(
    "step",
    [
        "pour into a 12-cup muffin tin",
        "pound the chicken flat",
        "cook at 15 lbs pressure",
        "add 2 tablespoons oil and 1 teaspoon salt",
        "fill the muffin cups",
        "bake 20 x 30 cm",
    ],
)
def test_what_isnt_a_us_measure_stays(step):
    assert step_to_metric(step) == step


def test_steps_cut_at_a_decimal_point_are_put_back_together():
    assert to_metric(["chop the leek", "add 1", "5 cups of water", "boil"]) == ["chop the leek", "add 360 ml of water", "boil"]
    assert metric.rejoin(["bake at 350", "2 people can share"]) == ["bake at 350", "2 people can share"]


def test_converting_twice_changes_nothing():
    once = to_metric(["preheat oven to 350f", "pour 2 cups milk into a 9x13 pan", "cook to 165 degrees f"])
    assert to_metric(once) == once and "\x01" not in "".join(once)
