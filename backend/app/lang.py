"""D80: Forkcast in German.

The app says which language it's in with every request (X-Forkcast-Lang); the
middleware in main.py sets `current` from it. English is the language of the
code and of the database, so everything here turns English into German on the
way out, and German names into ingredients on the way in:

- tr("Only {n} left.", n=...) a message, gettext style like the frontend's t()
- food(), recipe_name(), steps(), line() what the corpus says in English
- ingredient() a typed German name -> the ingredient

The German comes from three files next to this one, translated once and
checked in; nothing is translated while the app runs. Not every recipe has a
translation yet, so the German feed suggests only those that do.
"""

import json
import re
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

HEADER = "x-forkcast-lang"
current: ContextVar[str] = ContextVar("forkcast_lang", default="en")


def german() -> bool:
    return current.get() == "de"


def pick(header: str | None) -> str:
    return "de" if header == "de" else "en"


# --- the translated corpus ----------------------------------------------------


def _file(name: str) -> dict:
    with open(Path(__file__).with_name(name), encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def names() -> dict[str, str]:
    """Ingredient -> its German name, as on a shopping list. No two are the same."""
    return _file("german_names.json")


@lru_cache(maxsize=1)
def _recipes() -> dict[int, dict]:
    return {int(k): v for k, v in _file("german_recipes.json").items()}


@lru_cache(maxsize=1)
def _lines() -> dict[str, str]:
    """A recipe's ingredient line -> German: "fresh basil leaf" -> "frische Basilikumblätter"."""
    return _file("german_lines.json")


@lru_cache(maxsize=1)
def recipe_ids_json() -> str:
    """The recipes that have a German version, as SQL's json_each() takes them."""
    return json.dumps(sorted(_recipes()))


def food(canonical: str) -> str | None:
    """An ingredient's German name, or None in English."""
    return names().get(canonical) if german() else None


def recipe_name(recipe_id: int | None, name: str | None) -> str | None:
    got = _recipes().get(recipe_id) if german() else None
    return got["name"] if got else name


def steps(recipe_id: int) -> list[str] | None:
    got = _recipes().get(recipe_id) if german() else None
    return list(got["steps"]) if got else None


def line(raw: str, canonical: str | None) -> str:
    if not german():
        return raw
    return _lines().get(raw) or names().get(canonical or "") or raw


@lru_cache(maxsize=1)
def _by_name() -> dict[str, str]:
    from .normalize import _clean

    return {_clean(v): k for k, v in names().items()}


def ingredient(raw: str) -> str | None:
    """A typed name that is exactly an ingredient's German one."""
    from .normalize import _clean

    return _by_name().get(_clean(raw))


# --- what a photo showed --------------------------------------------------------

_SEEN = {
    "canned food": "Konserven", "whole chicken": "ganzes Hähnchen", "smoked salmon": "Räucherlachs",
    "chicken breast": "Hähnchenbrust", "orange juice": "Orangensaft", "leftovers": "Essensreste",
    "salad": "Salat", "sauce": "Soße", "dip": "Dip", "juice": "Saft", "soda": "Limonade", "jam": "Marmelade",
    "meat": "Fleisch", "deli meat": "Aufschnitt", "cold cuts": "Aufschnitt", "soft drink": "Limonade",
    "salad dressing": "Salatdressing", "cooked rice": "gekochter Reis", "sliced cheese": "Käsescheiben",
    "ready meal": "Fertiggericht", "soup": "Suppe", "bread roll": "Brötchen", "spread": "Aufstrich",
}
# (one, more)
_UNITS = {
    "carton": ("Karton", "Kartons"), "container": ("Becher", "Becher"), "can": ("Dose", "Dosen"),
    "package": ("Packung", "Packungen"), "pack": ("Packung", "Packungen"), "packet": ("Packung", "Packungen"),
    "bottle": ("Flasche", "Flaschen"), "jar": ("Glas", "Gläser"), "bag": ("Beutel", "Beutel"),
    "box": ("Schachtel", "Schachteln"), "bunch": ("Bund", "Bund"), "head": ("Kopf", "Köpfe"),
    "block": ("Block", "Blöcke"), "tub": ("Becher", "Becher"), "cup": ("Becher", "Becher"),
    "piece": ("Stück", "Stück"), "slice": ("Scheibe", "Scheiben"), "tube": ("Tube", "Tuben"),
    "bowl": ("Schüssel", "Schüsseln"), "loaf": ("Laib", "Laibe"), "stick": ("Stück", "Stück"),
    "wedge": ("Stück", "Stück"), "stalk": ("Stange", "Stangen"), "tray": ("Schale", "Schalen"),
    "clove": ("Zehe", "Zehen"), "bulb": ("Knolle", "Knollen"),
}
_QUANTITIES = {
    "several": "mehrere", "a few": "ein paar", "few": "ein paar", "half": "halb", "bunch": "1 Bund",
    "a bunch": "1 Bund", "some": "etwas", "many": "viele", "multiple": "mehrere", "a dozen": "12", "dozen": "12",
}


def seen(name: str, canonical: str | None) -> str:
    """What the photo reader said (always English), for the confirm screen."""
    if not german():
        return name
    low = name.strip().lower()
    for key in (low, low.removesuffix("s"), low.removesuffix("es"), low + "s"):
        got = _SEEN.get(key) or names().get(key.replace(" ", "_")) or _lines().get(key)
        if got:
            return got
    return names().get(canonical or "") or name


def quantity(text: str | None) -> str | None:
    """"2 bottles" -> "2 Flaschen". Where there's no German word, the number alone."""
    if not german() or not text:
        return text
    low = text.strip().lower()
    if low in _QUANTITIES:
        return _QUANTITIES[low]
    m = re.match(r"^(about |approx\.? |~|at least )?(\d+(?:[.,/]\d+)?(?:\s*-\s*\d+)?\+?)\s*(?:(g|kg|ml|l)\b|([a-z]+))?", low)
    if not m:
        return None
    n = ("ca. " if m[1] else "") + m[2].replace(".", ",")
    if m[3]:
        return f"{n} {m[3]}"
    word = m[4] or ""
    unit = _UNITS.get(word) or _UNITS.get(word.removesuffix("s")) or _UNITS.get(word.removesuffix("es"))
    if word == "loaves":
        unit = _UNITS["loaf"]
    return f"{n} {unit[0] if m[2] == '1' else unit[1]}" if unit else n


# --- messages -------------------------------------------------------------------


def num(x: float) -> str:
    """A number as it's written: 6.5 or 6,5."""
    return f"{x:g}".replace(".", ",") if german() else f"{x:g}"


def upper_first(text: str) -> str:
    return text[:1].upper() + text[1:]


def listed(words: list[str]) -> str:
    """"fat, carbs and protein" """
    if len(words) == 1:
        return words[0]
    return ", ".join(words[:-1]) + (" und " if german() else " and ") + words[-1]


def tr(en: str, **vars) -> str:
    """A message in the visitor's language, its {holes} filled in."""
    text = DE.get(en, en) if german() else en
    return text.format(**vars) if vars else text


DE = {
    # signing in
    "too many attempts — wait a few minutes": "Zu viele Versuche. Warte ein paar Minuten.",
    "wrong password": "Falsches Passwort",
    # a kitchen brought along from the old address (D81)
    "There's no kitchen with this code.": "Zu diesem Code gibt es keine Küche.",
    # typed ingredients
    "Each ingredient name can be up to 100 characters.": "Ein Zutatenname darf höchstens 100 Zeichen lang sein.",
    # meal times
    "That time couldn't be read.": "Diese Uhrzeit konnte nicht gelesen werden.",
    "The time needs its offset from UTC.": "Bei der Uhrzeit fehlt die Zeitzone.",
    "A meal can't be logged in the future.": "Eine Mahlzeit kann nicht in der Zukunft liegen.",
    "Meals can be logged up to 60 days back.": "Mahlzeiten kannst du bis zu 60 Tage zurück eintragen.",
    # photos
    "unsupported image type: {kind}": "Dieses Bildformat geht nicht: {kind}",
    "image too large": "Das Bild ist zu groß.",
    "The photo couldn't be read: {why}": "Das Foto konnte nicht gelesen werden: {why}",
    "That's 10 scans for today in this demo. Add ingredients by name, or come back tomorrow.":
        "Das waren 10 Scans für heute in dieser Demo. Gib Zutaten per Name ein oder komm morgen wieder.",
    "The demo has used all its scans for today. Add ingredients by name, or come back tomorrow.":
        "Die Demo hat alle Scans für heute verbraucht. Gib Zutaten per Name ein oder komm morgen wieder.",
    "Photo scanning is switched off in this demo, because it calls a paid AI model. "
    "The walkthrough in the README shows it.":
        "Der Foto-Scan ist in dieser Demo ausgeschaltet, weil er ein kostenpflichtiges KI-Modell nutzt. "
        "Die README zeigt, wie er funktioniert.",
    "Sample photo from the aicook dataset by Karel Cornelis (MIT licence)":
        "Beispielfoto aus dem aicook-Datensatz von Karel Cornelis (MIT-Lizenz)",
    # goals
    "{goal} kg is below a healthy weight for {height} cm (from about {low} kg). Forkcast won't plan for it.":
        "{goal} kg liegen unter einem gesunden Gewicht für {height} cm (ab etwa {low} kg). "
        "Dafür erstellt Forkcast keinen Plan.",
    "Weight-loss plans are for adults. Please talk to a doctor about your weight goal.":
        "Abnehmpläne sind für Erwachsene. Bitte sprich mit einer Ärztin oder einem Arzt über dein Gewichtsziel.",
    "What you burn is already close to a safe minimum, so Forkcast won't plan "
    "a deficit. A doctor or dietitian can help with this goal.":
        "Dein Verbrauch liegt schon nah am sicheren Minimum. Deshalb plant Forkcast kein Defizit. "
        "Eine ärztliche Praxis oder Ernährungsberatung kann dir bei diesem Ziel helfen.",
    "Slowed down to keep your daily calories above a safe minimum.":
        "Verlangsamt, damit deine Kalorien pro Tag über einem sicheren Minimum bleiben.",
    "Slowed down: Forkcast keeps the deficit to at most a quarter of what you burn.":
        "Verlangsamt: Forkcast hält das Defizit bei höchstens einem Viertel deines Verbrauchs.",
    # meals and pots
    "Portions eaten need the portions the pot made.": "Es fehlt, wie viele Portionen der Topf ergeben hat.",
    "That's more than the {n} portions the pot made.": "Das sind mehr als die {n} Portionen, die der Topf ergeben hat.",
    "No nutrition values for {food}.": "Für {food} gibt es keine Nährwerte.",
    "{food} has no cooked form.": "{food} gibt es nicht als gekochte Variante.",
    "{food} has no canned form.": "{food} gibt es nicht aus der Dose.",
    "That's over 5,000 kcal for one meal. Check the amounts.":
        "Das sind über 5.000 kcal für eine Mahlzeit. Prüfe die Mengen.",
    "Only a meal built from ingredients can be a pot.": "Nur eine Mahlzeit aus Zutaten kann ein Topf sein.",
    "Give the meal's calories, protein, carbs and fat, or its ingredients.":
        "Gib Kalorien, Eiweiß, Kohlenhydrate und Fett der Mahlzeit an oder ihre Zutaten.",
    "Only a pot has portions left to keep.": "Nur von einem Topf bleiben Portionen übrig.",
    "A cooked recipe is changed by its servings.": "Ein gekochtes Rezept änderst du über die Portionen.",
    "Only {n} left.": "Nur noch {n} übrig.",
    # barcodes and labels
    "not a barcode: {code}": "Das ist kein Barcode: {code}",
    "Open Food Facts couldn't be reached just now.": "Open Food Facts ist gerade nicht erreichbar.",
    "barcode {code} not on Open Food Facts": "Den Barcode {code} gibt es nicht bei Open Food Facts.",
    "Take a photo of the nutrition table instead (often on the back or side of the pack)":
        "Fotografiere stattdessen die Nährwerttabelle (oft auf der Rückseite oder Seite der Packung)",
    "Couldn't find a barcode or a nutrition table in the photo. Try a closer, sharper photo of either one.":
        "Auf dem Foto war kein Barcode und keine Nährwerttabelle zu finden. "
        "Versuch es mit einem näheren, schärferen Foto von einem der beiden.",
    "Found barcode {code}, but Open Food Facts couldn't be reached just now. {table}.":
        "Barcode {code} gefunden, aber Open Food Facts ist gerade nicht erreichbar. {table}.",
    "Found barcode {code} on Open Food Facts, but it has no nutrition values there yet. {table}.":
        "Barcode {code} bei Open Food Facts gefunden, aber dort fehlen die Nährwerte noch. {table}.",
    "Found barcode {code}, but this product isn't on Open Food Facts yet. {table}.":
        "Barcode {code} gefunden, aber dieses Produkt gibt es noch nicht bei Open Food Facts. {table}.",
    "this barcode is already on Open Food Facts": "Diesen Barcode gibt es schon bei Open Food Facts.",
    "The calories couldn't be read from the photo. Please check them against the label.":
        "Die Kalorien waren auf dem Foto nicht lesbar. Bitte vergleiche sie mit der Packung.",
    "The usual misreadings are kJ instead of kcal, a lost decimal comma or a value from the next row.":
        "Häufige Lesefehler sind kJ statt kcal, ein verlorenes Komma oder ein Wert aus der nächsten Zeile.",
    "These numbers don't add up: {kcal} kcal, but the fat, carbs and protein make about {sum} kcal. "
    "Please check them against the label. {usual}":
        "Diese Werte passen nicht zusammen: {kcal} kcal, aber Fett, Kohlenhydrate und Eiweiß ergeben etwa {sum} kcal. "
        "Bitte vergleiche sie mit der Packung. {usual}",
    "{unread} couldn't be read from the photo. Please check against the label.":
        "Auf dem Foto nicht lesbar: {unread}. Bitte sieh auf der Packung nach.",
    "{unread} couldn't be read from the photo, and the rest don't add up: {kcal} kcal is less than "
    "the {read} alone would give (about {sum} kcal). Please check them against the label. {usual}":
        "Auf dem Foto nicht lesbar: {unread}. Und der Rest passt nicht zusammen: {kcal} kcal sind weniger, als "
        "{read} allein ergeben würden (etwa {sum} kcal). Bitte vergleiche die Werte mit der Packung. {usual}",
    "protein": "Eiweiß",
    "carbs": "Kohlenhydrate",
    "fat": "Fett",
    # foods
    "median of {n} products sold in Germany": "Median aus {n} Produkten im deutschen Handel",
    "whole milk": "Vollmilch",
    "whole-milk yogurt": "Vollmilchjoghurt",
    "cappuccino": "Cappuccino",
    "latte macchiato": "Latte macchiato",
    "flat white": "Flat White",
    "coffee with milk": "Kaffee mit Milch",
    "spaghetti bolognese": "Spaghetti Bolognese",
    # why a meal can't be rated
    "No rating: Forkcast can't tell what's in a meal typed as numbers. Add it by ingredients to rate it.":
        "Keine Bewertung: Bei einer Mahlzeit nur aus Zahlen weiß Forkcast nicht, was drin ist. "
        "Trag sie mit Zutaten ein, um sie zu bewerten.",
    "No rating: a single food doesn't say what you like to cook. Meals with two or more ingredients can be rated.":
        "Keine Bewertung: Ein einzelnes Lebensmittel verrät nicht, was du gern kochst. "
        "Mahlzeiten mit zwei oder mehr Zutaten kannst du bewerten.",
    "No rating: none of these foods are recipe ingredients, so the recipe feed has nothing to learn from.":
        "Keine Bewertung: Keines dieser Lebensmittel ist eine Rezeptzutat. Die Rezeptvorschläge können daraus nichts lernen.",
    "No rating: only {food} is a recipe ingredient here, and the recipe feed needs two to learn what you like. "
    "Basics like oil or salt don't count.":
        "Keine Bewertung: Nur eine Rezeptzutat ist dabei ({food}). Um deinen Geschmack zu lernen, brauchen die "
        "Rezeptvorschläge zwei. Grundzutaten wie Öl oder Salz zählen nicht.",
}
