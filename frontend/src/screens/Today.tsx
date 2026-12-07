import { useEffect, useRef, useState } from "react";
import {
  api,
  ApiError,
  localToday,
  noonOf,
  type MealIn,
  type MealIngredient,
  type MealSnapshot,
  isDemo,
  scansOn,
  type DayMeal,
  type DaySummary,
  type Product,
  type Profile,
  type RecentMeal,
  type Progress,
  type Targets,
  type WeightPlan,
  type WeightSummary,
} from "../api";
import { DayCheck, ProgressCard } from "./Progress";
import { WeightCard } from "./Weight";
import { CookingCard } from "../CookingCard";
import { ProfileForm } from "./ProfileForm";
import { rememberSample, usingSample } from "../sample";
import { detectBarcode } from "../barcode";
import { displayName, macroLine, servingsText } from "../format";
import { Guide, GuideHint, HelpButton } from "../Guide";
import { useGuide } from "../useGuide";
import { BackIcon, CloseIcon, ScanIcon } from "../Icons";
import { MealBuilder } from "./MealBuilder";
import { LogAgain } from "./LogAgain";
import {
  amountOf,
  asMealProduct,
  complete,
  defaultName,
  gramsOf,
  mealsText,
  productPart,
  totalsOf,
  wholeMealPart,
  wholeRow,
  type Part,
} from "../mealParts";
import { errorText } from "../LoadError";
import { decimal, half, locale, t, tx, whole as fmt } from "../i18n";

const GOAL_TARGETS: Record<Profile["goal"], string> = {
  cut: t("Targets for losing fat, from your profile."),
  maintain: t("Targets for keeping your weight, from your profile."),
  bulk: t("Targets for building muscle, from your profile."),
};

/** Grams per 100 g: one decimal under 10 g (6.5 g protein, not 7), whole above. */
const grams = (n: number) => (n < 10 ? decimal(n) : fmt(n));
/** A value read off a label, or "?" when it couldn't be read (never a 0 that looks real). */
const shown = (n: number | null, g = true) => (n == null ? "?" : g ? grams(n) : fmt(n));

/** Calories as a ring: eaten against the daily target, what's left in the middle. */
function CalorieRing({ eaten, target }: { eaten: number; target: number }) {
  const r = 62;
  const c = 2 * Math.PI * r;
  const share = target > 0 ? Math.min(eaten / target, 1) : 0;
  const left = target - eaten;
  return (
    <figure className="ring" aria-label={t("{eaten} of {target} kcal eaten today", { eaten: fmt(eaten), target: fmt(target) })}>
      <svg viewBox="0 0 160 160" width="168" height="168" aria-hidden="true">
        <circle cx="80" cy="80" r={r} className="ring-track" />
        <circle
          cx="80"
          cy="80"
          r={r}
          className={left < 0 ? "ring-fill over" : "ring-fill"}
          strokeDasharray={`${share * c} ${c}`}
          transform="rotate(-90 80 80)"
        />
      </svg>
      <figcaption className="ring-center" aria-hidden="true">
        <span className="ring-value">{fmt(Math.abs(left))}</span>
        <span className="ring-label">{left >= 0 ? t("kcal left") : t("kcal over")}</span>
      </figcaption>
    </figure>
  );
}

/** D39: the goal-weight plan in one or two plain sentences. */
export function PlanLine({ plan }: { plan: WeightPlan }) {
  const goal = `${decimal(plan.goal_weight_kg)} kg`; // not rounded: 72.5 stays 72.5
  let text: string;
  if (plan.direction === "keep") {
    text = t("You're at your goal of {goal}: about {kcal} kcal a day keeps you there.", { goal, kcal: fmt(plan.calories) });
  } else if (plan.weeks == null) {
    text = t("Goal: {goal}.", { goal });
  } else {
    const eat = { goal, kcal: fmt(plan.calories), change: fmt(plan.change) };
    const pace = { kg: decimal(plan.kg_per_week, 2), weeks: plan.weeks, share: decimal((plan.pace_share ?? 0) * 100, 2) };
    text = [
      plan.direction === "lose"
        ? t("To reach {goal}: about {kcal} kcal a day, {change} less than you burn.", eat)
        : t("To reach {goal}: about {kcal} kcal a day, {change} more than you burn.", eat),
      plan.pace_share && !plan.limited
        ? t("At about {kg} kg a week ({share}% of your weight), that's roughly {weeks} weeks.", pace)
        : t("At about {kg} kg a week, that's roughly {weeks} weeks.", pace),
    ].join(" ");
  }
  return (
    <p className="plan-line">
      {text}
      {plan.limited && <span className={plan.limited_warn ? "plan-limited" : "plan-note"}> {plan.limited}</span>}
    </p>
  );
}

function MacroBar({ label, value, target }: { label: string; value: number; target: number }) {
  const pct = target > 0 ? Math.min((value / target) * 100, 100) : 0;
  const diff = Math.round(target - value);
  return (
    <div className="macro">
      <div className="macro-head">
        <span className="macro-label">{label}</span>
        <span className="macro-value">
          {fmt(value)} / {fmt(target)} g
        </span>
      </div>
      <div className="meter-track" aria-hidden="true">
        <div className={diff < 0 ? "meter-fill over" : "meter-fill"} style={{ width: `${pct}%` }} />
      </div>
      <span className={diff < 0 ? "macro-note over" : "macro-note"}>
        {diff > 0 ? t("{n} g to go", { n: diff }) : diff < 0 ? t("{n} g over", { n: -diff }) : t("Right on target")}
      </span>
    </div>
  );
}

const EMPTY_MEAL = { name: "", calories: "", protein_g: "", carbs_g: "", fat_g: "" };

/** "Wednesday, 18 November" for a local YYYY-MM-DD. */
function dayLabel(day: string, opts: Intl.DateTimeFormatOptions = { weekday: "long", day: "numeric", month: "long" }) {
  return new Date(`${day}T12:00:00`).toLocaleDateString(locale, opts);
}

function shiftDay(day: string, by: number): string {
  const d = new Date(`${day}T12:00:00`);
  d.setDate(d.getDate() + by);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const SERVINGS = [0.5, 1, 1.5, 2, 3];
/** D74: "1 of 4 portions", "½ of 6 portions". */
const portionText = (ate: number, pot: number) => t("{ate} of {pot} portions", { ate: half(ate), pot: half(pot) });
const num = (s: string) => Number(s.replace(",", "."));

/** D56: a product row of a logged meal, back in the form to edit it. */
function partFromLogged(i: MealIngredient): Part {
  const v = i.per_100g ?? { calories: 0, protein_g: 0, carbs_g: 0, fat_g: 0 };
  // D73: a meal typed as numbers that joined this one whole.
  if (i.meals) return wholeRow(i.name, v, i.grams / i.meals, i.meals);
  const part = productPart(
    {
      barcode: i.barcode ?? null, name: i.name, brand: null, source: "openfoodfacts",
      calories_100g: v.calories, protein_g_100g: v.protein_g, carbs_g_100g: v.carbs_g, fat_g_100g: v.fat_g,
    },
    String(i.grams),
  );
  return { ...part, product: { barcode: i.barcode ?? null, source: "logged" } };
}

/** D56: a logged meal's ingredients and products, back as rows to change.
 *  D73: also how an earlier meal joins a new one ("Add to meal"). */
async function partsOfLogged(items: MealIngredient[]): Promise<Part[]> {
  return Promise.all(
    items.map(async (i): Promise<Part> => {
      if (i.product || !i.canonical) return partFromLogged(i);
      const { food } = await api.foodByKey(i.canonical);
      const canned = Boolean(i.canned && food.canned);
      const form = canned && food.canned ? food.canned : i.cooked && food.cooked ? food.cooked : food;
      return { food, ...amountOf(i.grams, form.portions), cooked: i.cooked, canned };
    }),
  );
}

function mealTime(m: DayMeal): string {
  // logged_at is SQLite datetime('now'): UTC, space-separated.
  const d = new Date(m.logged_at.replace(" ", "T") + "Z");
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
}

export function Today({
  onOpenRecipe,
  startLogging = false,
}: { onOpenRecipe?: (id: number) => void; startLogging?: boolean } = {}) {
  const [day, setDay] = useState<DaySummary | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [weight, setWeight] = useState<WeightSummary | null>(null);
  const [recent, setRecent] = useState<RecentMeal[]>([]);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [sample, setSample] = useState(usingSample);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    if (startLogging && loaded)
      requestAnimationFrame(() => document.querySelector(".meal-form")?.scrollIntoView({ block: "start" }));
  }, [startLogging, loaded]);
  const [editing, setEditing] = useState(false);
  // D72: "Ate something else? Log it" on Cook opens Progress with the form open.
  const [adding, setAdding] = useState(startLogging);
  const [meal, setMeal] = useState(EMPTY_MEAL);
  // D49: a meal built from ingredients and amounts instead of typed numbers.
  const [parts, setParts] = useState<Part[]>([]);
  const [mealError, setMealError] = useState<string | null>(null);
  // D73: something logged before went into this meal ("Add to meal").
  const [fromEarlier, setFromEarlier] = useState(false);
  // D74: the ingredients are a whole pot: how many portions it made, how many you ate.
  // D75: and whether the portions not eaten go into the kitchen.
  const [pot, setPot] = useState<{ made: string; ate: string; keep: boolean } | null>(null);
  // D58: the calories-and-macros fields, behind a link, so the form opens on
  // one box rather than two that look alike.
  const [typing, setTyping] = useState(false);
  const [busy, setBusy] = useState(false);
  const [product, setProduct] = useState<Product | null>(null);
  const [grams, setGrams] = useState("100");
  const [scanBusy, setScanBusy] = useState(false);
  const [scanError, setScanError] = useState<string | null>(null);
  // D48: a barcode found on a pack that Open Food Facts doesn't have; the next
  // photo (the nutrition table) is read and remembered under it.
  const [pendingBarcode, setPendingBarcode] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const guide = useGuide("forkcast.todayguide.v1");

  const [loadError, setLoadError] = useState<string | null>(null);
  // D56: the day being looked at (today, or an earlier one to fill in),
  // the meal being edited, and the last one removed, for Undo.
  const [viewDay, setViewDay] = useState(localToday);
  const [editingId, setEditingId] = useState<number | null>(null);
  // D66: every meal removed while the bar shows, so Undo puts them all back.
  const [undo, setUndo] = useState<{ name: string; meal: MealSnapshot }[] | null>(null);
  const isToday = viewDay === localToday();
  const loggedAt = isToday ? undefined : noonOf(viewDay);

  const refresh = (d: string = viewDay) =>
    Promise.all([
      api.day(d === localToday() ? undefined : d), api.profile(), api.progress(), api.weight(),
      api.recentMeals().catch(() => ({ meals: [] })),
    ])
      .then(([d, p, g, w, r]) => {
        setRecent(r.meals);
        setDay(d);
        setProgress(g.progress);
        setWeight(w);
        setProfile(p.profile);
        setLoadError(null);
        setLoaded(true);
      })
      .catch((e) => setLoadError(e instanceof Error ? e.message : String(e)));
  useEffect(() => {
    refresh(viewDay);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [viewDay]);
  useEffect(() => {
    if (!undo) return;
    const timer = setTimeout(() => setUndo(null), 10000);
    return () => clearTimeout(timer);
  }, [undo]);

  function onSaved(p: Profile, _targets: Targets, _plan: unknown, sample: boolean) {
    rememberSample(sample); // D68: your own numbers replace the sample person
    setSample(sample);
    setProfile(p);
    setEditing(false);
    refresh();
  }

  async function addMeal() {
    if (busy) return;
    setBusy(true);
    setMealError(null);
    try {
      let body: MealIn;
      if (parts.length > 0) {
        // The server works the numbers out from the ingredients (D49).
        const ingredients = parts
          .filter((p) => !p.product)
          .map((p) => ({ canonical: p.food.canonical, grams: gramsOf(p), cooked: p.cooked, canned: Boolean(p.canned) }));
        const products = parts.filter((p) => p.product).map(asMealProduct);
        body = {
          name: meal.name.trim() || defaultName(parts),
          ...(ingredients.length > 0 && { ingredients }),
          ...(products.length > 0 && { products }),
          ...(fromEarlier && editingId === null && { source: "earlier" as const }),
          ...(pot && { pot: num(pot.made), portions: num(pot.ate) }),
          ...(pot && pot.keep && editingId === null && num(pot.made) > num(pot.ate) && { keep: true }),
        };
      } else {
        body = {
          name: meal.name.trim(),
          calories: Number(meal.calories) || 0,
          protein_g: Number(meal.protein_g) || 0,
          carbs_g: Number(meal.carbs_g) || 0,
          fat_g: Number(meal.fat_g) || 0,
        };
      }
      // D56: an edit keeps its time; a new meal on an earlier day goes at noon.
      if (editingId !== null) await api.editMeal(editingId, body);
      else await api.addMeal({ ...body, ...(loggedAt && { logged_at: loggedAt }) });
      closeForm();
      await refresh();
    } catch (e) {
      setMealError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  // D74: a pot makes more than one portion, and you can't eat more than it made.
  const potProblem = !pot
    ? null
    : !(num(pot.made) > 1)
      ? t("A pot makes more than one portion.")
      : !(num(pot.ate) > 0)
        ? t("Say how many portions you ate.")
        : num(pot.ate) > num(pot.made)
          ? t("That's more than the {n} portions it made.", { n: pot.made })
          : null;
  const partsReady = parts.length > 0 && parts.every((p) => gramsOf(p) > 0) && !potProblem;

  function closeForm() {
    setMeal(EMPTY_MEAL);
    setParts([]);
    setFromEarlier(false);
    setPot(null);
    setAdding(false);
    setEditingId(null);
    setTyping(false);
    setProduct(null);
    setScanError(null);
    setMealError(null);
  }

  /** D60: from the button under the ring, the form opens further down: go there. */
  function openForm() {
    setAdding(true);
    requestAnimationFrame(() => {
      document.querySelector(".meal-form")?.scrollIntoView({ block: "start", behavior: "smooth" });
      document.querySelector<HTMLInputElement>("#builder-query")?.focus({ preventScroll: true });
    });
  }

  async function removeMeal(m: DayMeal) {
    const res = await api.deleteMeal(m.id);
    // D56: a mis-tap costs nothing: Undo puts it back as it was.
    const removed = { name: m.name ? (m.recipe_id !== null ? displayName(m.name) : m.name) : t("the meal"), meal: res.meal };
    setUndo((u) => [...(u ?? []), removed]);
    await refresh();
  }

  async function undoRemove() {
    if (!undo) return;
    const meals = undo;
    setUndo(null);
    for (const r of meals) await api.restoreMeal(r.meal);
    await refresh();
  }

  /** D73: a meal logged before joins the one being built: its ingredients and
   *  products as rows, at the amounts you had, or one row for a meal typed in as
   *  numbers. The totals add up as for any built meal. */
  async function addEarlier(m: RecentMeal) {
    setMealError(null);
    try {
      // D74: from a pot, only the share that meal was: 1 of 4 portions is a quarter of each ingredient.
      const share = m.pot ? (m.portions ?? 1) / m.pot : 1;
      const items = m.ingredients.map((i) => ({ ...i, grams: i.grams * share, meals: i.meals ? i.meals * share : i.meals }));
      const rows = items.length > 0 ? await partsOfLogged(items) : [wholeMealPart(m)];
      setParts((ps) => [...ps, ...rows]);
      setFromEarlier(true);
      setTyping(false);
    } catch (e) {
      setMealError(errorText(e));
    }
  }

  /** D73: "Add to meal" on Log again: a new meal, starting with that one. */
  async function startFromEarlier(m: RecentMeal) {
    closeForm();
    setAdding(true);
    await addEarlier(m);
    requestAnimationFrame(() => document.querySelector(".meal-form")?.scrollIntoView({ block: "start", behavior: "smooth" }));
  }

  /** D56: back into the form, filled in, to change and save over. */
  async function startEdit(m: DayMeal) {
    closeForm();
    if (m.ingredients.length > 0) {
      setParts(await partsOfLogged(m.ingredients));
      if (m.pot) setPot({ made: String(m.pot), ate: String(m.portions ?? 1), keep: false });
      setMeal({ ...EMPTY_MEAL, name: m.name ?? "" });
    } else {
      const v = (n: number | null) => (n == null ? "" : String(Math.round(n * 10) / 10));
      setMeal({ name: m.name ?? "", calories: v(m.calories), protein_g: v(m.protein_g), carbs_g: v(m.carbs_g), fat_g: v(m.fat_g) });
      setTyping(true);
    }
    setEditingId(m.id);
    setAdding(true);
    requestAnimationFrame(() => document.querySelector(".meal-form")?.scrollIntoView({ block: "start", behavior: "smooth" }));
  }

  async function changeServings(m: DayMeal, servings: number) {
    await api.setServings(m.id, servings);
    await refresh();
  }

  async function rate(m: DayMeal, thumb: boolean) {
    // tapping the active choice clears the rating
    const next = m.liked !== null && Boolean(m.liked) === thumb ? null : thumb;
    await api.rateMeal(m.id, next);
    await refresh();
  }

  async function onProductPhoto(file: File | undefined) {
    if (!file) return;
    setScanBusy(true);
    setScanError(null);
    setProduct(null);
    try {
      // barcode-first (D9): on-device detection costs nothing when supported
      const code = await detectBarcode(file);
      const listed = code ? await api.barcodeLookup(code).catch(() => null) : null;
      const res =
        listed && listed.product.calories_100g != null
          ? listed
          : await api.scanProduct(file, code ?? pendingBarcode);
      setProduct(res.product);
      setPendingBarcode(null);
      // D54: what you had last time; D52: else one serving, when Open Food Facts
      // knows it (a 30 g scoop, not 100 g); else 100 g.
      setGrams(String(res.product.last_grams ?? res.product.serving_g ?? 100));
    } catch (e) {
      const found = e instanceof ApiError ? (e.detail as { barcode?: string | null } | null)?.barcode : null;
      if (found) setPendingBarcode(found);
      setScanError(e instanceof Error ? e.message : String(e));
    } finally {
      setScanBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  /** D48: a label reading for a barcode Open Food Facts doesn't have, complete
   *  and adding up (D36), is remembered for that barcode when it's used. */
  function savable(p: Product): boolean {
    return (
      p.source === "label" &&
      Boolean(p.barcode) &&
      !p.check &&
      [p.calories_100g, p.protein_g_100g, p.carbs_g_100g, p.fat_g_100g].every((v) => v != null)
    );
  }

  async function useProduct() {
    if (!product) return;
    if (savable(product)) await api.saveProduct(product).catch(() => null);
    if (complete(product)) {
      // D51: a product joins the ingredient list like any other row.
      setParts([...parts, productPart(product, String(Number(grams) || 100))]);
      setProduct(null);
      return;
    }
    if (parts.length > 0) {
      setMealError(t("Some of this product's values couldn't be read, so it can't join the list. Log it as a meal of its own and type them in."));
      return;
    }
    const factor = (Number(grams) || 0) / 100;
    // One decimal: 30 g of something with 6.5 g protein per 100 g is 2 g, not 0 or 1.95.
    const scale = (v: number | null) => (v == null ? "" : String(Math.round(v * factor * 10) / 10));
    setTyping(true);
    setMeal({
      name: [product.name, `${Number(grams) || 0} g`].filter(Boolean).join(", "),
      calories: scale(product.calories_100g),
      protein_g: scale(product.protein_g_100g),
      carbs_g: scale(product.carbs_g_100g),
      fat_g: scale(product.fat_g_100g),
    });
    setProduct(null);
  }

  async function forgetProduct() {
    if (!product?.barcode) return;
    await api.forgetProduct(product.barcode).catch(() => null);
    setPendingBarcode(product.barcode);
    setProduct(null);
    setScanError(null);
  }

  if (loadError && !loaded) {
    return (
      <div className="screen">
        <p className="empty">{t("Couldn't load your day.")}</p>
        <p className="feedback">{loadError}</p>
        <button className="btn" onClick={() => refresh()}>{t("Try again")}</button>
      </div>
    );
  }
  if (!loaded)
    return (
      <div className="screen" aria-busy="true">
        <p className="empty-note">{t("Loading your day…")}</p>
      </div>
    );

  if (!profile || editing) {
    return (
      <div className="screen narrow">
        {editing && (
          <button className="back" onClick={() => setEditing(false)}>
            <BackIcon size={20} /> {t("Today")}
          </button>
        )}
        {/* D60: the sample person's numbers never pre-fill "your own". */}
        <ProfileForm
          initial={sample ? null : profile}
          kicker={sample ? t("Your own numbers") : undefined}
          onSaved={onSaved}
        />
      </div>
    );
  }

  // D56: only the day in the heading: right after switching, the last day's
  // meals would otherwise show under the new day's name until it loads.
  const ready = day?.date === viewDay;
  const targets = day?.targets;
  const totals = ready ? day?.totals : undefined;
  const date = dayLabel(viewDay);
  const short = dayLabel(viewDay, { weekday: "short", day: "numeric", month: "short" });
  const meals = ready ? (day?.meals ?? []) : [];

  return (
    <div className="screen">
      {/* D56: earlier days, to fill in a meal you forgot. */}
      <nav className="day-nav" aria-label={t("Day")}>
        <button className="link-button" onClick={() => setViewDay(shiftDay(viewDay, -1))}>
          {t("‹ Earlier")}
        </button>
        <p className="kicker">{date}</p>
        {isToday ? (
          <span className="day-nav-spacer" />
        ) : (
          <button className="link-button" onClick={() => setViewDay(shiftDay(viewDay, 1))}>
            {t("Later ›")}
          </button>
        )}
      </nav>
      <div className="title-row">
        <h1 className="display">{isToday ? t("Today") : dayLabel(viewDay, { weekday: "long" })}</h1>
        <HelpButton open={guide.open} onToggle={guide.toggle} label={t("How this page works")} controls="today-guide" />
      </div>
      <p className="lead">
        {sample ? (
          // D68: say whose targets these are until someone puts in their own.
          <>
            {t("Targets for a sample person (34, 168 cm, 68 kg, aiming for 64 kg).")}{" "}
            <button className="link" onClick={() => setEditing(true)}>
              {t("Use my own numbers")}
            </button>
          </>
        ) : (
          <>
            {GOAL_TARGETS[profile.goal]}{" "}
            <button className="link" onClick={() => setEditing(true)}>
              {t("Edit profile")}
            </button>
          </>
        )}
        {!isToday && (
          <>
            {" "}
            <button className="link" onClick={() => setViewDay(localToday())}>
              {t("Back to today")}
            </button>
          </>
        )}
      </p>
      {isToday && onOpenRecipe && <CookingCard onOpen={onOpenRecipe} />}

      {guide.hint && <GuideHint onOpen={guide.show} onDismiss={guide.dismiss} />}
      {guide.open && (
        <Guide
          id="today-guide"
          title={t("How this page works")}
          onClose={guide.close}
          items={[
            {
              term: t("The ring"),
              text: t("Calories eaten today against your daily target. The number in the middle is what's left."),
            },
            {
              term: t("Protein, carbs, fat"),
              text: t("What you've eaten against each target. The recipe feed puts dishes first that fill whichever is furthest behind."),
            },
            {
              term: t("Your targets"),
              text: t("Worked out from your profile: a widely used estimate of what your body burns from your sex, age, height and weight, then your activity level and goal. After about two weeks of complete days and weigh-ins, Forkcast learns what you really burn from them and uses that instead (the Weight card says which). With a goal weight, the line under the ring says how much less or more than you burn to eat, and roughly how long it takes. Change them under Edit profile."),
            },
            {
              term: t("Log a meal"),
              text: t("Three ways: scan a barcode or a nutrition label, add the ingredients with how much of each, or type the numbers. A scanned product goes into the ingredient list, so skyr from a pack and a banana make one meal. Ingredient values are per 100 g from the USDA's food tables; each ingredient says which USDA food it used. Rice, pasta and beans can be weighed dry or cooked, which makes a big difference; beans and peas can also come from a can, drained. Each food starts at the amount you had last time, once you've logged it. Meals you typed or built in the last month wait under Log again, one tap each; star one to keep it there. Add to meal puts one into a new meal with other things, under a name of your own: a usual breakfast becomes one tap. Cooked a whole pot? Add everything that went in, say how many portions it made and how many you ate. The rest can wait in your kitchen: Cook offers it before anything new, one tap a portion, and asks after four days in the fridge whether it's still good."),
            },
            {
              term: t("Liked · Not for me"),
              text: t("Rate the recipes you cook and the meals you build from two or more ingredients. Recipes close to them move up the feed; ones you mark Not for me stop counting. Meals typed in as numbers, and single foods like a banana, can't be rated: there's no dish for the feed to learn from."),
            },
            {
              term: t("Weight"),
              text: t("Log your weight now and then, ideally in the morning. The line is a smoothed trend, so one day's water or salt doesn't count for much. With a goal weight, Forkcast compares your pace over the last three weeks with the plan and says when you'd reach the goal at that pace. Your daily target follows the trend."),
            },
            {
              term: t("Done for today?"),
              text: t("Tell Forkcast when a day's log is complete. Confirmed days always count; days you mark incomplete never do. Without an answer, a day with less than half your target logged counts as not logged."),
            },
            {
              term: t("Your days"),
              text: t("Below your meals: one dot per day for the last two weeks, coloured by whether you ate less than you burn, about the same, or more. The streak counts days within 10% of your target. Days logged under half the target count as not logged, and days under your minimum never count."),
            },
          ]}
        />
      )}

      <div className="today-layout">
        {targets && totals && (
          <section className="today-summary" aria-label={isToday ? t("Today's totals") : t("Totals for {date}", { date })}>
            <CalorieRing eaten={totals.calories} target={targets.calories} />
            <p className="ring-caption">
              {t("{eaten} of {target} kcal eaten", { eaten: fmt(totals.calories), target: fmt(targets.calories) })}
            </p>
            {/* D60: on a phone the meals start a screen further down; logging starts here. */}
            {!adding && (
              <button className="btn secondary log-btn log-btn-phone" onClick={openForm}>
                {t("Log a meal")}
              </button>
            )}
            {day?.plan && <PlanLine plan={day.plan} />}
            <div className="macros">
              <MacroBar label={t("Protein")} value={totals.protein_g} target={targets.protein_g} />
              <MacroBar label={t("Carbs")} value={totals.carbs_g} target={targets.carbs_g} />
              <MacroBar label={t("Fat")} value={totals.fat_g} target={targets.fat_g} />
            </div>
          </section>
        )}

        <div className="today-main">
        <section aria-labelledby="meals-title">
          <h2 id="meals-title" className="section-title">{isToday ? t("Today's meals") : t("Meals on {day}", { day: short })}</h2>
          {!ready && <p className="empty-note" aria-busy="true">{t("Loading…")}</p>}
          {ready && meals.length === 0 && (
            <p className="empty-note">
              {isToday
                ? t("Nothing logged yet. Cook a recipe and tap “I ate it”, or log a meal.")
                : t("Nothing logged on {day}. Log what you ate that day.", { day: short })}
            </p>
          )}
          {!adding && (
            <LogAgain meals={recent} onChange={() => refresh()} onAddToMeal={startFromEarlier} loggedAt={loggedAt} />
          )}
          {adding ? (
            <form
              className="meal-form"
              onSubmit={(e) => {
                e.preventDefault();
                addMeal();
              }}
            >
              <h3 className="form-title">
                {editingId !== null ? t("Edit meal") : isToday ? t("Log a meal") : t("Log a meal for {day}", { day: short })}
              </h3>
              <input
                ref={fileRef}
                type="file"
                accept="image/*"
                capture="environment"
                hidden
                onChange={(e) => onProductPhoto(e.target.files?.[0])}
              />
              <button type="button" className="scan-btn" onClick={() => fileRef.current?.click()} disabled={scanBusy}>
                <ScanIcon size={20} />
                {scanBusy
                  ? t("Reading the product…")
                  : pendingBarcode
                    ? t("Photograph the nutrition table")
                    : t("Scan a barcode or nutrition label")}
              </button>
              {pendingBarcode ? (
                <p className="field-hint">
                  {t("The next photo is read as the nutrition table for barcode {barcode}.", { barcode: pendingBarcode })}{" "}
                  <button type="button" className="link-button" onClick={() => setPendingBarcode(null)}>
                    {t("Different product")}
                  </button>
                </p>
              ) : (
                // D58: one line; the guide has the rest.
                <p className="field-hint">
                  {t("A packed food: scan its barcode or nutrition table.")}{" "}
                  {isDemo() && scansOn() && t("Labels are read by Anthropic's Claude; the photo isn't kept.")}
                </p>
              )}
              {scanError && <p className="feedback error">{scanError}</p>}
              {product && (
                <div className="product-card">
                  <div className="product-head">
                    <strong>{product.name ?? t("Unnamed product")}</strong>
                    <span className="product-source">
                      {product.source === "openfoodfacts"
                        ? t("from Open Food Facts")
                        : product.source === "saved"
                          ? t("saved from your earlier scan")
                          : t("read from the label")}
                    </span>
                  </div>
                  <p className="product-macros">
                    {t("Per 100 g:")}{" "}
                    {t("{kcal} kcal · {protein} g protein · {carbs} g carbs · {fat} g fat", {
                      kcal: shown(product.calories_100g, false),
                      protein: shown(product.protein_g_100g),
                      carbs: shown(product.carbs_g_100g),
                      fat: shown(product.fat_g_100g),
                    })}
                  </p>
                  {product.check && (
                    <p className="feedback warning" role="alert">
                      {product.check}
                    </p>
                  )}
                  {savable(product) && (
                    <p className="field-hint product-note">
                      {tx("Barcode {barcode} isn't on Open Food Facts yet. When you add it, Forkcast remembers these values for it, so the barcode alone works next time. {link} to make it work for everyone.", { barcode: product.barcode, link: <a
                        href={`https://world.openfoodfacts.org/product/${product.barcode}`}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        {t("Add it to Open Food Facts")}
                      </a> })}
                    </p>
                  )}
                  {product.source === "saved" && (
                    <p className="field-hint product-note">
                      {t("You scanned this label before.")}{" "}
                      <button type="button" className="link-button" onClick={forgetProduct}>
                        {t("Wrong? Forget these values")}
                      </button>
                    </p>
                  )}
                  {product.last_grams != null ? (
                    <p className="field-hint product-note">
                      {t("Starts at {n} g, what you had last time. Change it to what you had.", { n: fmt(product.last_grams) })}
                    </p>
                  ) : (product.serving_g || product.pack_g) && (
                    <p className="field-hint product-note">
                      {/* D52: a suggestion from Open Food Facts, not a fixed amount. */}
                      {product.serving_g
                        ? [
                            t("Starts at one serving, {n} g according to Open Food Facts.", { n: fmt(product.serving_g) }),
                            product.pack_g && t("The pack is {n} g.", { n: fmt(product.pack_g) }),
                            t("Change it to what you had."),
                          ]
                            .filter(Boolean)
                            .join(" ")
                        : t("The pack is {n} g, according to Open Food Facts.", { n: fmt(product.pack_g ?? 0) })}
                    </p>
                  )}
                  <div className="product-use">
                    <label className="inline-label">
                      {t("How much?")}
                      <input
                        type="number"
                        inputMode="decimal"
                        value={grams}
                        onChange={(e) => setGrams(e.target.value)}
                      />
                      g
                    </label>
                    <button type="button" className="btn" onClick={useProduct}>
                      {complete(product) ? t("Add to meal") : t("Use these values")}
                    </button>
                  </div>
                </div>
              )}
              <MealBuilder
                parts={parts}
                onChange={setParts}
                onDish={(dish) => setMeal((m) => (m.name.trim() ? m : { ...m, name: dish }))}
                more={
                  // D73: meals logged before, to put together into this one.
                  recent.length > 0 &&
                  !typing && (
                    <div className="earlier">
                      <p className="field-hint">{t("Or add something you logged before:")}</p>
                      <div className="suggest-chips">
                        {recent.map((m) => (
                          <button
                            key={m.meal_id}
                            type="button"
                            className="suggest-chip earlier-chip"
                            aria-label={t("Add {name} to this meal", { name: m.name })}
                            onClick={() => addEarlier(m)}
                          >
                            + {m.name}
                          </button>
                        ))}
                      </div>
                    </div>
                  )
                }
              />
              {parts.length > 0 &&
                (pot ? (
                  <fieldset className="pot">
                    <legend>{t("A whole pot")}</legend>
                    <div className="pot-row">
                      <label>
                        {t("It made")}
                        <input
                          type="number"
                          inputMode="decimal"
                          min="1"
                          step="any"
                          value={pot.made}
                          onChange={(e) => setPot({ ...pot, made: e.target.value })}
                        />
                        {t("portions")}
                      </label>
                      <label>
                        {t("I ate")}
                        <input
                          type="number"
                          inputMode="decimal"
                          min="0"
                          step="any"
                          value={pot.ate}
                          onChange={(e) => setPot({ ...pot, ate: e.target.value })}
                        />
                      </label>
                    </div>
                    {potProblem ? (
                      <p className="field-hint">{potProblem}</p>
                    ) : (
                      <p className="field-hint pot-share">
                        {(() => {
                          const sum = totalsOf(parts);
                          const f = num(pot.ate) / num(pot.made);
                          const macros = macroLine({
                            calories: sum.calories * f,
                            protein_g: sum.protein_g * f,
                            carbs_g: sum.carbs_g * f,
                            fat_g: sum.fat_g * f,
                          });
                          return `${t("Your share: {macros}.", { macros })} `;
                        })()}
                        {editingId !== null || !pot.keep ? t("Log the next portion under Log again, one tap.") : ""}
                      </p>
                    )}
                    {/* D75: the rest waits in the kitchen, and Cook offers it before cooking again. */}
                    {editingId === null && !potProblem && num(pot.made) > num(pot.ate) && (
                      <label className="pot-keep">
                        <input type="checkbox" checked={pot.keep} onChange={(e) => setPot({ ...pot, keep: e.target.checked })} />
                        {num(pot.made) - num(pot.ate) === 1
                          ? t("Keep the other portion in your kitchen")
                          : t("Keep the other {n} portions in your kitchen", { n: half(num(pot.made) - num(pot.ate)) })}
                      </label>
                    )}
                    <button type="button" className="link-button" onClick={() => setPot(null)}>
                      {t("I ate all of it")}
                    </button>
                  </fieldset>
                ) : (
                  <button type="button" className="link-button pot-open" onClick={() => setPot({ made: "4", ate: "1", keep: true })}>
                    {t("Cooked a whole pot? Split it into portions")}
                  </button>
                ))}
              {parts.length === 0 && !typing && (
                <button type="button" className="link-button type-numbers" onClick={() => setTyping(true)}>
                  {t("Or type the calories yourself")}
                </button>
              )}
              {(parts.length > 0 || typing) && (
              <label className="field">
                {parts.length > 0 ? t("Name it (optional)") : t("What did you eat?")}
                <input
                  placeholder={parts.length > 0 ? defaultName(parts) : t("e.g. Skyr with berries")}
                  value={meal.name}
                  onChange={(e) => setMeal({ ...meal, name: e.target.value })}
                />
              </label>
              )}
              {parts.length > 0 && fromEarlier && editingId === null && (
                <p className="field-hint">
                  {t("It waits under Log again by this name, one tap next time. Star it there to keep it at the top.")}
                </p>
              )}
              {parts.length === 0 && typing && (
              <div className="meal-form-grid">
                <label className="field">
                  kcal
                  <input type="number" inputMode="decimal" value={meal.calories} onChange={(e) => setMeal({ ...meal, calories: e.target.value })} />
                </label>
                <label className="field">
                  {t("Protein g")}
                  <input type="number" inputMode="decimal" value={meal.protein_g} onChange={(e) => setMeal({ ...meal, protein_g: e.target.value })} />
                </label>
                <label className="field">
                  {t("Carbs g")}
                  <input type="number" inputMode="decimal" value={meal.carbs_g} onChange={(e) => setMeal({ ...meal, carbs_g: e.target.value })} />
                </label>
                <label className="field">
                  {t("Fat g")}
                  <input type="number" inputMode="decimal" value={meal.fat_g} onChange={(e) => setMeal({ ...meal, fat_g: e.target.value })} />
                </label>
              </div>
              )}
              {mealError && <p className="feedback error">{mealError}</p>}
              {/* D58: say why Log meal can't be pressed yet, rather than grey it silently. */}
              {parts.length > 0 && !partsReady && (
                <p className="field-hint">{t("Every ingredient needs an amount above 0.")}</p>
              )}
              {parts.length === 0 && typing && (!meal.name.trim() || !meal.calories) && (
                <p className="field-hint">{t("Give the meal a name and its calories.")}</p>
              )}
              <div className="form-actions">
                <button
                  type="submit"
                  className="btn"
                  disabled={busy || (parts.length > 0 ? !partsReady : !typing || !meal.name.trim() || !meal.calories)}
                >
                  {editingId !== null ? t("Save changes") : t("Log meal")}
                </button>
                <button type="button" className="btn secondary" onClick={closeForm}>
                  {t("Cancel")}
                </button>
              </div>
            </form>
          ) : (
            <button className="btn secondary log-btn log-btn-wide" onClick={() => setAdding(true)}>
              {t("Log a meal")}
            </button>
          )}
          <ol className="meal-list">
            {meals.map((m) => (
              <li key={m.id} className="meal">
                <span className="meal-time">{mealTime(m)}</span>
                <div className="meal-main">
                  <span className="meal-name">
                    {/* Clean up corpus recipe names; what you typed stays as typed. */}
                    {m.name ? (m.recipe_id !== null ? displayName(m.name) : m.name) : t("Unnamed meal")}
                  </span>
                  <span className="meal-macros">
                    {m.servings != null && `${servingsText(m.servings)} · `}
                    {m.pot != null && `${portionText(m.portions ?? 1, m.pot)} · `}
                    {macroLine(m)}
                  </span>
                  {m.ingredients.length > 0 && (
                    <span className="meal-ingredients">
                      {m.pot != null && `${t("Whole pot:")} `}
                      {m.ingredients
                        .map((i) =>
                          i.meals
                            ? `${i.name}, ${mealsText(i.meals)}`
                            : [i.name, `${fmt(i.grams)} g`, i.cooked ? t("cooked") : i.canned ? t("canned") : ""].filter(Boolean).join(" "),
                        )
                        .join(" · ")}
                    </span>
                  )}
                  {m.rateable ? (
                    <span className="rate" role="group" aria-label={t("Rate {name}", { name: m.name })}>
                      <button className="pill" aria-pressed={m.liked === 1} onClick={() => rate(m, true)}>
                        {t("Liked")}
                      </button>
                      <button className="pill" aria-pressed={m.liked === 0} onClick={() => rate(m, false)}>
                        {t("Not for me")}
                      </button>
                    </span>
                  ) : (
                    // A tester asked why these have no Liked button: ratings teach the
                    // recipe feed, which needs a dish to learn from (D46, D49).
                    <span className="rate-note">{m.rate_note}</span>
                  )}
                  {m.recipe_id !== null ? (
                    <label className="servings">
                      {t("How much did you eat?")}
                      <select
                        value={m.servings ?? 1}
                        onChange={(e) => changeServings(m, Number(e.target.value))}
                        aria-label={t("Servings of {name}", { name: m.name })}
                      >
                        {SERVINGS.map((n) => (
                          <option key={n} value={n}>
                            {servingsText(n)}
                          </option>
                        ))}
                      </select>
                    </label>
                  ) : (
                    <button className="link-button meal-edit" onClick={() => startEdit(m)} aria-label={t("Edit {name}", { name: m.name })}>
                      {t("Edit")}
                    </button>
                  )}
                </div>
                <button className="remove" onClick={() => removeMeal(m)} aria-label={t("Remove {name}", { name: m.name })}>
                  <CloseIcon size={18} />
                </button>
              </li>
            ))}
          </ol>

        </section>
        {/* About now: shown on today, not on an earlier day being filled in. */}
        {isToday && progress && <DayCheck progress={progress} onChange={() => refresh()} />}
        {isToday && weight && profile && (
          <WeightCard key={`${weight.entries.length}:${weight.trend_kg}`} initial={weight} onChange={() => refresh()} />
        )}
        {isToday && progress && <ProgressCard progress={progress} />}
        </div>
      </div>
      {undo && (
        <div className="undo-bar" role="status">
          <span>{undo.length === 1 ? t("Removed {name}.", { name: undo[0].name }) : t("Removed {n} meals.", { n: undo.length })}</span>
          <button className="link-button" onClick={undoRemove}>
            {t("Undo")}
          </button>
        </div>
      )}
    </div>
  );
}
