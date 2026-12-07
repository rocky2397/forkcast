"""Recipe steps in metric units (D79).

The recipes come from food.com, so their text says "350 degrees", "9x13 pan"
and "1 / 2 cup". Everyone using Forkcast is in Europe: steps are rewritten when
a recipe is opened ("180 °C", "23 x 33 cm pan", "120 ml"). The corpus keeps the
original text.

Two rules decide the hard cases:

- **Leave what isn't clear.** A number that could be something else (a 12-cup
  muffin tin, "turn it 90 degrees", a pound cake) stays as it was.
- **Round for the kitchen, not where it matters.** Ovens go to the nearest
  10 °C, as conversion charts do; meat, sugar and yeast temperatures to the
  nearest degree.

Spoons stay: a US tablespoon is a European one, within a fraction of a ml.
"""

import re

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
          "half a": 0.5, "half an": 0.5, "a half": 0.5, "half": 0.5, "a quarter": 0.25}
_FRAC = r"\d+\s*/\s*\d+"
# "1 1 / 2", "1-1 / 2", "1 and 1 / 2", "3 / 4", "2.5", "two", "half a"
_NUM = (
    rf"(?:\d+(?:\s+and\s+|\s*-\s*|\s+){_FRAC}|{_FRAC}|\d+(?:\.\d+)?"
    rf"|\b(?:half an?|a half|a quarter|half|one|two|three|four|five|six|seven|eight|nine|ten|twelve)\b)"
)
_RANGE = rf"(?<![\d.])(?P<a>{_NUM})(?:\s*(?P<sep>-|to|or)\s*(?P<b>{_NUM}))?"
# Marks a value this module worked out, until the end of the step: when the
# author gave both ("180c / 350f"), theirs is the one to keep.
_OURS = "\x01"


def _value(text: str) -> float | None:
    text = text.strip().lower()
    if text in _WORDS:
        return _WORDS[text]
    m = re.fullmatch(rf"(?:(\d+)(?:\s+and\s+|\s*-\s*|\s+))?(\d+)\s*/\s*(\d+)", text)
    if m:
        whole, top, bottom = int(m[1] or 0), int(m[2]), int(m[3])
        if not m[1] and len(m[2]) == 2 and 0 < int(m[2][1]) < bottom < 10:  # "11 / 2 cups" is 1 1/2
            whole, top = int(m[2][0]), int(m[2][1])
        return whole + top / bottom if bottom else None
    try:
        return float(text)
    except ValueError:
        return None


def _plain(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".")


def _to(x: float, step: float) -> float:
    return int(x / step + 0.5) * step


# --- sizes: each returns (number, unit) -------------------------------------


def _ml(x: float) -> tuple[float, str]:
    if x >= 1000:
        return _to(x / 1000, 0.1), "l"
    return max(_to(x, 10 if x >= 100 else 5), 5), "ml"


def _litres(x: float) -> tuple[float, str]:
    """Pots and dishes: a "2-quart saucepan" is a 2-litre one."""
    return (_to(x / 1000, 0.5), "l") if x >= 750 else _ml(x)


def _g(x: float) -> tuple[float, str]:
    if x >= 1000:
        return _to(x / 1000, 0.1), "kg"
    return max(_to(x, 50 if x >= 500 else 10 if x >= 250 else 5), 5), "g"


def _cm(inches: float) -> tuple[float, str]:
    if inches < 0.4:
        return max(_to(inches * 25.4, 1), 1), "mm"
    return _to(inches * 2.54, 1 if inches > 3 else 0.5), "cm"


def _size_text(convert, x: float) -> str:
    n, unit = convert(x)
    return f"{_plain(n)} {unit}{_OURS}"


def _size(m: re.Match, convert, factor: float) -> str:
    """One amount or a range, in one unit: the larger end decides which."""
    a, b = _value(m["a"]), _value(m["b"]) if m["b"] else None
    if a is None or not 0 < max(a, b or 0) < 1000 or (m["b"] and not b):
        return m[0]
    if b is not None and b <= a and a >= 1:  # "12 - 2 inch balls" is twelve of them
        top, unit = convert(b * factor)
        return f"{m['a']} {m['sep']} {_plain(top)} {unit}{_OURS}"
    if b is not None and b < a:  # "1 / 4 to 1 / 8 inch"
        return f"{_size_text(convert, b * factor)} to {_size_text(convert, a * factor)}"
    top, unit = convert((b or a) * factor)
    if b is None:
        return f"{_plain(top)} {unit}{_OURS}"
    low, low_unit = convert(a * factor)
    if low_unit != unit:
        low = low / 10 if unit == "cm" else low / 1000
    sep = "-" if m["sep"] == "-" else f" {m['sep']} "
    return f"{_plain(low) if low >= 0.1 else f'{low:.2g}'}{sep}{_plain(top)} {unit}{_OURS}"


_VESSEL = r"(?=(?:[\s-]+[a-z-]+){0,3}?[\s-]+(?:pan|saucepan|pot|stockpot|dish|casserole|crock|slow cooker|cooker|bowl|oven|mold|baking))"
_LIQUID = (
    r"(?=\W+(?:can of\s+|of\s+|cold\s+|hot\s+|warm\s+|(?:[a-z-]+\s+){0,2}(?=glass|ramekin|mug|tumbler|cup))*(?:glass(?:es)?|margarita|martini|highball|ramekins?|custard cups?|"
    r"mugs?|tumblers?|cups?|(?:olive\s+|vegetable\s+)?oil|water|milk|juice|beer|ale|wine|vodka|rum|gin|tequila|cola|coca|broth|stock))"
)

_SIZES: list[tuple[re.Pattern, object]] = []


def _unit(pattern: str, convert, factor: float, after: str = "") -> None:
    _SIZES.append(
        (
            re.compile(rf"{_RANGE}[\s-]*(?:of an?\s+|an?\s+)?(?:{pattern})\b(?:(?<=oz|lb|qt)\.)?{after}", re.I),
            lambda m: _size(m, convert, factor),
        )
    )


# Cups of things a European kitchen weighs, in grams a cup. The rest is poured
# or too varied to say, and stays a volume.
_WEIGHED = [
    (120, r"(?:powdered|confectioners?|icing)\s+sugar"),
    (200, r"(?:granulated\s+|white\s+|caster\s+|packed\s+|light\s+|dark\s+|brown\s+)*sugar(?!\s+(?:syrup|water|snap))"),
    (125, r"(?:(?!(?:and|or|with|to|into|in)\b)[a-z-]+\s+){0,3}?flour(?!\s+tortilla)"),
    (250, r"(?:creamy\s+|crunchy\s+|smooth\s+)?peanut butter"),
    (225, r"(?:cold\s+|soft(?:ened)?\s+|melted\s+|unsalted\s+|salted\s+)*(?:butter|margarine|shortening)(?!milk|nut|scotch)"),
    (85, r"(?:unsweetened\s+)?cocoa"),
    (170, r"(?:semi-?sweet\s+|white\s+|milk\s+)*chocolate chips"),
    (90, r"(?:rolled\s+|quick\s+|old[\s-]fashioned\s+)*(?:oats|oatmeal)"),
    (110, r"(?:chopped\s+|toasted\s+|sliced\s+|slivered\s+)*(?:walnuts|pecans|almonds|nuts)"),
    (110, r"(?:grated\s+|shredded\s+|sharp\s+)*(?:cheddar|mozzarella|parmesan|swiss|monterey jack)"),
    (110, r"(?:grated\s+|shredded\s+)*cheese"),
]
for _grams, _what in _WEIGHED:
    _unit(r"cups?|(?<=\d )c|(?<=\d)c", _g, _grams, rf"(?=\s+(?:of\s+)?(?:the\s+)?{_what}\b)")
# "12-cup muffin tin" counts hollows; "2 cup cakes" are cakes.
_unit(r"cup(?:ful)?s?", _ml, 240, r"(?![\s-]*(?:[a-z-]+\s+){0,3}?(?:muffin|cup ?cake|cakes?\b|popover|coffee ?maker))")
_unit(r"(?<=\d )c|(?<=\d)c", _ml, 240, r"(?=\s+[a-z])")
_unit(r"(?:fluid|fl)\.?\s*(?:ounces?|oz)", _ml, 30)
_unit(r"ounces?|oz", _ml, 30, _LIQUID)
_unit(r"ounces?|oz", _g, 28.35)
# "15 lbs pressure" is a pressure cooker.
_unit(r"pounds?|lbs?", _g, 453.6, r"(?![\s-]*(?:of\s+)?(?:pressure|psi|gauge|cakes?\b))")
_unit(r"quarts?|qts?", _litres, 946, _VESSEL)
_unit(r"quarts?|qts?", _ml, 946)
_unit(r"half[\s-]pints?", _ml, 237)
_unit(r"pints?", _ml, 473)
_unit(r"gallons?", _ml, 3785)
_unit(r"sticks?", _g, 113.4, r"(?=\s+(?:of\s+)?(?:the\s+)?(?:(?:un)?salted\s+|softened\s+|melted\s+|cold\s+)*(?:butter|margarine|oleo))")

# Jars and bags named by size: "a quart jar", "a gallon-size freezer bag".
_NAMED = r"(?=[\s-]*(?:sized?\b|jars?\b|mason|bags?\b|zip|plastic|freezer|container|resealable|storage|glass))"
_PER = [
    (re.compile(rf"(?<!\d )(?<!\d-)\bgallon{_NAMED}", re.I), "4-litre"),
    (re.compile(rf"(?<!\d )(?<!\d-)(?<!half )(?<!half-)\bquart{_NAMED}", re.I), "1-litre"),
    (re.compile(rf"(?<!\d )(?<!\d-)(?<!half )(?<!half-)\bpint{_NAMED}", re.I), "500 ml"),
    (re.compile(r"\ban inch\b", re.I), "2.5 cm" + _OURS),
    (re.compile(r"\ba (?:pound|lb) of\b", re.I), f"450 g{_OURS} of"),
    (re.compile(r"\b(per|each|every)\s+(?:pound|lb)\b", re.I), r"\1 450 g" + _OURS),
    (re.compile(r"\b(per|each|every)\s+inch\b", re.I), r"\1 2.5 cm" + _OURS),
]

_SIDES = re.compile(
    rf"(?<![\d./])(?P<sides>{_NUM}(?:[\s-]*(?:inch(?:es)?|in\.)?[\s-]*(?:x|by)[\s-]*{_NUM}){{1,2}})(?P<inch>[\s-]*inch(?:es)?\b)?"
    r"(?P<pan>(?=(?:[\s-]+[a-z/-]+){0,4}?[\s-]+(?:pans?|dish(?:es)?|casseroles?|sheets?|tins?|pyrex|cake|loaf|baking)\b))?",
    re.I,
)
_INCH = re.compile(rf"(?<!\dx)(?<!\dx )(?<!\d x )(?<!\d by )(?<!\d-by-){_RANGE}[\s-]*(?:of an\s+|an\s+)?inch(?:es)?\b", re.I)
_METRIC_AFTER = re.compile(r"\s*-?\s*(?:cm|mm|centimet|millimet)", re.I)


def _sides(m: re.Match) -> str:
    """"9x13 pan", "13 x 9 x 2 inch": only with inches said, or a pan's size."""
    sides = [_value(s) for s in re.findall(_NUM, m["sides"], re.I)]
    if None in sides or _METRIC_AFTER.match(m.string, m.end()):
        return m[0]
    if not m["inch"] and not (m["pan"] is not None and all(1 <= s <= 18 for s in sides) and max(sides) >= 5):
        return m[0]
    return " x ".join(_plain(_to(s * 2.54, 1 if s > 3 else 0.5)) for s in sides) + f" cm{_OURS}"


# --- temperatures -----------------------------------------------------------

_T = r"(?<![\d./-])(?P<a>\d{2,3})(?:\s*(?:degrees?|°)?\s*{u}\s*(?P<sep>-|to|or|and)\s*(?P<b>\d{2,3}))?"
_DEG = r"(?:degrees?|deg\b\.?|°|\*)"
_F = re.compile(_T.replace("{u}", "f?") + rf"\s*{_DEG}?\s*-?\s*(?:fahrenheit|f)\b(?:\s*degrees?\b)?", re.I)
_C = re.compile(_T.replace("{u}", "c?") + rf"\s*{_DEG}?\s*-?\s*(?:celsius|centigrade|c)\b(?:\s*degrees?\b)?", re.I)
_T = _T.replace("{u}", "")
# Never the sign in "180 °C": that temperature is done.
_DEGREES = re.compile(rf"{_T}\s*-?\s*{_DEG}(?!\s*C\b)(?:\s*degrees?\b)?", re.I)
# "preheat oven to 350", "bake 375 for", "bake @ 350", "in a 350-375 oven"
_BARE = re.compile(
    rf"(?P<lead>\b(?:to|at|on|bake|baked|baking|oven|pre-?heat|(?:un)?covered|reach(?:es|ed)?|registers?|temperature|minutes|min|hours?|hrs?)(?:\s+(?:about\s+|approximately\s+)?|(?=@))(?:@\s*)?|@\s*"
    rf"|°C{_OURS}[a-z ,]{{0,40}}\bor\s+)"
    rf"{_T}(?![\da-z]|\.\d|\s*-?\s*(?:g|gm|gr|grams?|kg|ml|mls|millil\w*|mg|l|lit\w*|cm|mm|k?cal\w*|watts?|w|min|mins|minutes?|seconds?|secs?|degrees?|times|people|°)\b|\s*°|\s*(?:-|to|or|x|/)\s*\d)"
    rf"|(?P<lead2>\b(?:in|an?|pre-?heated|heated|the|hot|into|of)\s+){_T.replace('<a>', '<o>').replace('<b>', '<p>').replace('<sep>', '<sep2>')}(?=\s+(?:pre-?heated\s+|convection\s+)?(?:oven|oil)\b)",
    re.I,
)
# How the source garbles a degree sign: "350 degs", "180oc", "350~f", "350foven".
_GARBLED = [
    (re.compile(r"(\d{3})\s*(?:~|dg\b|degs|degr?ess?|degres|dgrees|dregrees|degreees|degreee)(?![a-z])", re.I), r"\1 degrees"),
    (re.compile(r"(\d{3})\s*(?:deg|[o~^])\s?([fc])\b", re.I), r"\1\2"),
    (re.compile(r"(\d{3})\s?(?:deg|[o~^])?\s?([fc])(?=oven\b)", re.I), r"\1\2 "),
]
_HEATING = re.compile(r"\b(?:oven|bake|baking|pre-?heat|heat|roast|broil|grill|cook|reduce|lower|increase|temperature|temp|turn|fry|fryer|oil|skillet)", re.I)
_TURNING = re.compile(r"\b(?:angle|rotat\w*|turn(?:ing)?\s+(?:it|the\s+(?:pan|dish|tray|sheet|steaks?|meat|chicken|dough|bowl|paper))?)", re.I)
_OVEN_TO = re.compile(r"\b(?:oven|bake|roast|pre-?heat(?:ed)?)\b[a-z ,]{0,30}$", re.I)
_PRECISE = re.compile(r"\b(?:internal|thermometer|registers?|reads?|reach(?:es|ed)?|temperature (?:of|is)|no longer pink|candy|soft[\s-]?ball|hard[\s-]?ball|crack|thread)", re.I)
# "lower the oven by 25 °F" is a difference, not a temperature.
_CHANGE = re.compile(r"\b(?:lower|reduc|increas|rais|drop)(?:(?!\bto\b)[a-z ])*$", re.I)
_MEAT = re.compile(r"\b(?:internal|pink|meat|registers?|center|centre|thickest|done)\b", re.I)
_SUGAR = re.compile(r"\b(?:candy|syrup|(?:soft|firm|hard|thread)[\s-]?(?:ball|crack)|crack stage)\b", re.I)
_LOW = re.compile(r"\b(?:(?:keep|kept|stay|hold)\w*\s+(?:\w+\s+){0,3}warm|dehydrat\w*|smok(?:er|ing)|jerky|jars)\b", re.I)
_HOURS = re.compile(r"\b(?:[2-9]|1\d)(?:\s*(?:-|to)\s*\d+)?\s*(?:hours|hrs)\b", re.I)
_WARMING = re.compile(r"\b(?:warm|keep|kept|hold|low|slow|smok\w*|dry|dehydrat\w*|hours?|hrs?|yeast|water|milk)\b", re.I)


def _celsius(f: float, step: str) -> int:
    """Below 250 °F it is meat, dough or a warm oven, and up to 310 it may be
    boiling sugar: to the degree. Anything hotter is an oven or a pan of oil."""
    precise = f < 250 or f <= 310 and _PRECISE.search(step)
    return int(_to((f - 32) / 1.8, 1 if precise else 10))


def _from_f(m: re.Match, step: str) -> str:
    a, b = int(m["a"]), int(m["b"]) if m["b"] else None
    if b is None and a <= 75 and _CHANGE.search(m.string[: m.start()]):
        return f"{int(_to(a / 1.8, 5))} °C{_OURS}"
    if b is not None and not 0 < b - a <= 150:  # not a range of temperatures
        return f"{m['a']} {m['sep']} {_celsius(b, step)} °C{_OURS}"
    if b is None:
        return f"{_celsius(a, step)} °C{_OURS}"
    low, high = _celsius(a, step), _celsius(b, step)
    if low == high:
        return f"{low} °C{_OURS}"
    return f"{low}{'-' if m['sep'] == '-' else ' ' + m['sep'] + ' '}{high} °C{_OURS}"


def _keep_c(m: re.Match, step: str) -> str:
    a = int(m["a"])
    # "75 c corn" is cups: below 100, "c" needs a degree sign or the end of a phrase.
    cups = a < 100 and re.search(r"\d\s*c$", m[0], re.I) and re.match(r"\s+(?!or\b|and\b|for\b|in\b|until\b)[a-z]", m.string[m.end():], re.I)
    if a < 30 or cups:
        return m[0]
    if a >= 275:  # no oven does: "350c" is a slip for Fahrenheit
        return _from_f(m, step)
    tail = f"{'-' if m['sep'] == '-' else ' ' + m['sep'] + ' '}{m['b']}" if m["b"] else ""
    return f"{m['a']}{tail} °C"


def _is_f(value: int, before: str, step: str, recipe_f: bool, recipe_c: bool) -> bool | None:
    """Whether a temperature without a unit is Fahrenheit; None: can't tell.

    A wrong guess can leave chicken raw or burn a cake, so the number stays as
    the author wrote it unless something in the recipe settles it.
    """
    if 250 <= value <= 260 and recipe_c and not recipe_f:
        return False
    if value >= 250:
        return True
    if value < 60 or _TURNING.search(step) and value in (90, 180):
        return None  # "reduce the heat 25 degrees", "turn the pan 180 degrees"
    if value > 105 and _MEAT.search(before) and not _SUGAR.search(step):
        return True  # no meat is cooked to more than 100 °C
    if recipe_c and not recipe_f:
        return False
    if value >= 130 and _LOW.search(step) or value >= 95 and re.search(r"\bdehydrat", step, re.I) or value >= 200 and _HOURS.search(step) or value >= 220 and _SUGAR.search(step):
        return True  # food is kept warm at 200 °F, and sugar burns at 200 °C
    if _PRECISE.search(before):  # no meat or dough is cooked to more than 100 °C
        return True if value > 105 or recipe_f else None
    baking = _OVEN_TO.search(before) and not _WARMING.search(step)
    if recipe_f and (not baking or value >= 200 and not recipe_c):
        return True
    if recipe_f:  # "bake at 150" with a Fahrenheit oven elsewhere: either could be it
        return None
    if 140 <= value <= 240 and value % 10 == 0 and baking:
        return False  # nothing bakes at 180 °F
    if 95 <= value <= 120 and re.search(r"\b(?:yeast|water|milk|liquid)\b", step, re.I):
        return True
    return None


def _temperatures(step: str, recipe_f: bool, recipe_c: bool) -> str:
    for pattern, plain in _GARBLED:
        step = pattern.sub(plain, step)
    step = _C.sub(lambda m: _keep_c(m, step), step)
    step = _F.sub(lambda m: _from_f(m, step), step)

    def degrees(m: re.Match) -> str:
        if step[m.end():].lstrip().lower().startswith("angle"):
            return m[0]
        # "230 degrees / 450 f": the author gave both, so this one is Celsius.
        both = re.match(rf"\s*(?:/|\(|or|,)+\s*(\d{{3}}) °C{_OURS}", step[m.end():])
        if both and abs(int(both[1]) - int(m["a"])) <= 15:
            return _keep_c(m, step)
        is_f = _is_f(int(m["a"]), step[: m.start()], step, recipe_f, recipe_c)
        if is_f is None:
            return m[0]
        return _from_f(m, step) if is_f else _keep_c(m, step)

    step = _DEGREES.sub(degrees, step)

    def bare(m: re.Match) -> str:
        value = int(m["o"] or m["a"])
        sugar = _SUGAR.search(step)
        if not (220 if sugar else 250) <= value <= 550 or value % 5 and not sugar:
            return m[0]
        if not (m["o"] or _HEATING.search(step)) or recipe_c and not recipe_f and value <= 260:
            return m[0]
        if m["p"]:
            return f"{m['lead2']}{_celsius(value, step)}-{_celsius(int(m['p']), step)} °C{_OURS}"
        if m["o"]:
            return f"{m['lead2']}{_celsius(value, step)} °C{_OURS}"
        return m["lead"] + _from_f(m, step)

    return _BARE.sub(bare, step)


_TWICE = re.compile(
    rf"(?P<low>\d+(?:-| to | or ))?(?P<x>\d+(?:\.\d+)?)\s*(?P<u>°C|kg|g|grams?|ml|l|cm|mm)(?!\w)(?P<ours>{_OURS}?)\s*(?:/|,|\(|or|-)+\s*(?:or\s+)?"
    rf"(?P<low2>\d+(?:-| to | or ))?(?P<y>\d+(?:\.\d+)?)\s*(?P<v>°C|kg|g|grams?|ml|l|cm|mm)(?P<ours2>{_OURS}?)(?!\w)(?:\s*(?P<close>\)))?",
    re.I,
)


def _once(m: re.Match) -> str:
    """"180 °C / 180 °C", after "180c / 350f": say it once, the author's way."""
    same = m["u"][0].lower() == m["v"][0].lower() and len(m["u"]) == len(m["v"]) or m["u"].lower()[:4] == "gram" and m["v"] == "g"
    x, y = float(m["x"]), float(m["y"])
    if not same or not (m["ours"] or m["ours2"]) or abs(x - y) > max(0.15 * max(x, y), 0.5 if m["u"] == "cm" else 0):
        return m[0]
    if m["close"] and "(" not in m[0]:
        return m[0]
    if bool(m["low"]) != bool(m["low2"]):
        return m[0]
    if m["ours"] and not m["ours2"]:
        return f"{m['low2'] or ''}{m['y']} {m['v']}"
    return f"{m['low'] or ''}{m['x']} {m['u']}"


_ARTICLE = re.compile(rf"\ban? (\d[^{_OURS}]{{0,16}}{_OURS})", re.I)  # "an 11 x 7 pan" is now "a 28 x 18 cm pan"


def step_to_metric(step: str, recipe_f: bool = False, recipe_c: bool = False) -> str:
    out = _temperatures(step, recipe_f, recipe_c)
    out = _SIDES.sub(_sides, out)
    out = _INCH.sub(lambda m: _size(m, _cm, 1), out)
    for pattern, replace in _SIZES + _PER:
        out = pattern.sub(replace, out)
    out = re.sub(rf"\ban? (\d+(?:\.\d+)? (?:ml|l|g|kg){_OURS} of\b)", r"\1", out)  # "a 1 / 2 cup of broth"
    out = _ARTICLE.sub(lambda m: ("an " if re.match(r"8|1[18](?!\d)", m[1]) else "a ") + m[1], out)
    out = re.sub(rf"(?<![\d.,/-])\b([2-6]) (\d+ cm){_OURS}", r"\1 x \2", out)  # "2 9-inch pans": 2 x 23 cm
    return re.sub(r"°C(?=[a-z])", "°C ", _TWICE.sub(_once, out).replace(_OURS, ""))


def rejoin(steps: list[str]) -> list[str]:
    """The source cut steps at every full stop, also in "1.5 cups": "add 1",
    then "5 cups of water". Put those back together before reading the amounts."""
    out: list[str] = []
    for step in steps:
        if out and re.search(r"(?:^|[^\d./])\d{1,2}$", out[-1]) and re.match(r"\d{1,3}(?!\d)", step):
            out[-1] += "." + step
        else:
            out.append(step)
    return out


def to_metric(steps: list[str]) -> list[str]:
    """A recipe's steps in metric units; what the other steps say helps decide."""
    steps = rejoin(steps)
    text = " ; ".join(steps)
    recipe_c = any(100 <= int(m["a"]) < 275 for m in _C.finditer(text))
    recipe_f = bool(_F.search(text)) or any(int(m["a"]) >= (265 if recipe_c else 250) for m in _DEGREES.finditer(text))
    return [step_to_metric(s, recipe_f, recipe_c) for s in steps]
