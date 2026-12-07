import { useEffect, useMemo, useState } from "react";
import { api, pretty, type RecipeDetail } from "../api";
import { cookingNow, startCooking, stopCooking } from "../cooking";
import { displayName, sentence, servingsText } from "../format";
import { BackIcon, CloseIcon, NextIcon } from "../Icons";
import { errorText } from "../LoadError";
import { t, tx, whole } from "../i18n";

type Ingredient = RecipeDetail["ingredients"][number];

/** Notes longer than this get clamped to three lines with "Read more". */
const LONG_NOTE = 140;

export function RecipeView({ id, onBack }: { id: number; onBack: () => void }) {
  const [recipe, setRecipe] = useState<RecipeDetail | null>(null);
  const [cooked, setCooked] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [usedUp, setUsedUp] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [cooking, setCooking] = useState(false);
  const [moreText, setMoreText] = useState(false);
  // D56: how much of it was eaten; one serving unless said otherwise.
  const [servings, setServings] = useState(1);
  // D70: pinned while you cook; what "I ate it" logged, so it can be undone.
  const [pinned, setPinned] = useState(() => cookingNow()?.id === id);
  const [logged, setLogged] = useState<{ mealId: number; removed: string[] } | null>(null);
  const [fixing, setFixing] = useState<string | null>(null);
  // D71: what went on the shopping list from this page ("ran_out", "missing").
  const [listed, setListed] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.recipe(id).then(setRecipe);
  }, [id]);

  // What the cook could have run out of: in-inventory recipe ingredients
  // (staples excluded — nobody finishes the salt on one dish) plus any
  // suggested substitute, which is in the inventory by construction.
  // D70: fresh meat, fish and greens usually all go in, so they start ticked.
  const depletable = useMemo(() => {
    if (!recipe) return [];
    const seen = new Set<string>();
    const out: { canonical: string; usedFor: string | null; runsOut: boolean }[] = [];
    for (const ing of recipe.ingredients) {
      const own = ing.in_inventory && !ing.staple;
      const c = own ? ing.canonical : ing.sub;
      if (c && !seen.has(c)) {
        seen.add(c);
        out.push({ canonical: c, usedFor: own ? null : ing.canonical, runsOut: !!(own ? ing.runs_out : ing.sub_runs_out) });
      }
    }
    return out;
  }, [recipe]);

  /** D70: "Don't have it" / "Have it": fix the kitchen where the guess shows. */
  async function fix(canonical: string, have: boolean) {
    if (fixing) return;
    setFixing(canonical);
    setError(null);
    try {
      if (have) await api.addInventory([], [canonical], "recipe");
      else await api.removeInventory(canonical, "recipe");
      setRecipe(await api.recipe(id));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setFixing(null);
    }
  }

  function cookNow() {
    if (!recipe) return;
    startCooking(id, displayName(recipe.name));
    setPinned(true);
    if (recipe.steps.length > 0) setCooking(true);
  }

  function toggle(c: string) {
    setUsedUp((prev) => {
      const next = new Set(prev);
      if (next.has(c)) next.delete(c);
      else next.add(c);
      return next;
    });
  }

  async function logCooked() {
    if (busy || cooked) return;
    if (!confirming) {
      // D56/D58: ask how much was eaten (and what ran out) in a panel brought into view.
      setUsedUp(new Set(depletable.filter((d) => d.runsOut).map((d) => d.canonical)));
      setConfirming(true);
      requestAnimationFrame(() =>
        document.querySelector(".cook-confirm")?.scrollIntoView({ block: "center", behavior: "smooth" }),
      );
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await api.logCooked(id, [...usedUp], servings);
      setCooked(true);
      setConfirming(false);
      setLogged({ mealId: res.meal_log_id, removed: res.removed });
      stopCooking(id);
      setPinned(false);
      // D60: what ran out is off the kitchen list now; show the recipe against what's left.
      if (usedUp.size > 0) {
        setUsedUp(new Set());
        api.recipe(id).then(setRecipe);
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  /** D71: put foods on the shopping list, saying why. */
  async function toList(names: string[], reason: "ran_out" | "missing") {
    if (busy || names.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      await api.addToList(names, reason);
      setListed(new Set(listed).add(reason));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  /** D70: take the meal back off the log and put back what was ticked as run out. */
  async function undo() {
    if (!logged || busy) return;
    setBusy(true);
    try {
      await api.deleteMeal(logged.mealId);
      if (logged.removed.length) await api.addInventory([], logged.removed);
      // D71: they're back in the kitchen, so off the shopping list again.
      if (listed.has("ran_out")) for (const c of logged.removed) await api.removeFromList(c);
      const next = new Set(listed);
      next.delete("ran_out");
      setListed(next);
      setLogged(null);
      setCooked(false);
      setRecipe(await api.recipe(id));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  if (!recipe) {
    return (
      <div className="recipe-detail" aria-busy="true">
        <div className="skeleton" aria-hidden="true">
          <span style={{ width: 140 }} />
          <span />
          <span />
        </div>
      </div>
    );
  }

  // Staples are assumed present when recipes are ranked, so they are listed
  // apart rather than as missing. Rows show the recipe's own wording: "lime
  // zest" and "lime juice" both match lime and would otherwise read twice.
  const have = recipe.ingredients.filter((i) => i.in_inventory);
  const missing = recipe.ingredients.filter((i) => !i.in_inventory && !i.staple);
  const pantry = recipe.ingredients.filter((i) => !i.in_inventory && i.staple);
  const missingFoods = [...new Set(missing.map((i) => i.canonical ?? i.raw))];
  const missingNames = [...new Set(missing.map((i) => i.canonical).filter((c): c is string => !!c))];
  const swaps = [...new Map(missing.filter((i) => i.sub).map((i) => [i.canonical, i.sub as string]))];
  const status =
    missingFoods.length === 0
      ? t("Ready to cook")
      : missingFoods.length === 1
        ? t("1 ingredient away")
        : t("{n} ingredients away", { n: missingFoods.length });
  const steps = recipe.steps.map(sentence);

  return (
    <article className="recipe-detail">
      <button className="back" onClick={onBack}>
        <BackIcon size={20} /> {t("Recipes")}
      </button>
      <p className="kicker">
        {status} · {recipe.minutes} min
      </p>
      <h1>{displayName(recipe.name)}</h1>
      {recipe.description && (
        // Authors' notes run long; three lines keep the ingredients in view.
        <>
          <p
            id="recipe-description"
            className={recipe.description.length > LONG_NOTE && !moreText ? "description clamped" : "description"}
          >
            “{sentence(recipe.description)}”
          </p>
          {recipe.description.length > LONG_NOTE && (
            <button
              className="link more-link"
              aria-expanded={moreText}
              aria-controls="recipe-description"
              onClick={() => setMoreText(!moreText)}
            >
              {moreText ? t("Show less") : t("Read more")}
            </button>
          )}
        </>
      )}

      <dl className="stats">
        {recipe.calories != null && <Stat value={Math.round(recipe.calories)} label="kcal" />}
        {recipe.protein_g != null && <Stat value={`${Math.round(recipe.protein_g)} g`} label={t("protein")} />}
        {recipe.carbs_g != null && <Stat value={`${Math.round(recipe.carbs_g)} g`} label={t("carbs")} />}
        {recipe.fat_g != null && <Stat value={`${Math.round(recipe.fat_g)} g`} label={t("fat")} />}
      </dl>

      <div className="detail-columns">
        <section aria-labelledby="ingredients">
          <h2 id="ingredients" className="section-title">{t("Ingredients")}</h2>
          {/* D59: food.com lists ingredients without amounts; say so rather than leave people looking. */}
          <p className="field-hint amounts-note">
            {t("The recipe source lists no amounts. Where the method doesn't name one either, go by taste. Calories are for one serving.")}
          </p>
          <IngredientGroup label={t("In your kitchen")} kind="have" items={have} onFix={fix} fixing={fixing} />
          <IngredientGroup label={t("Missing")} kind="missing" items={missing} onFix={fix} fixing={fixing} />
          {missingNames.length > 0 &&
            (listed.has("missing") ? (
              <p className="field-hint list-done">{t("On your shopping list.")}</p>
            ) : (
              <button className="link list-add" onClick={() => toList(missingNames, "missing")} disabled={busy}>
                {missingNames.length === 1
                  ? t("Put the missing one on the shopping list")
                  : t("Put the missing {n} on the shopping list", { n: missingNames.length })}
              </button>
            ))}
          {swaps.map(([food, sub]) => (
            <p key={food} className="swap-note">
              {tx("No {food}? Your {swap} works instead.", { food: pretty(food ?? ""), swap: <strong>{pretty(sub)}</strong> })}
            </p>
          ))}
          <IngredientGroup label={t("Pantry")} kind="pantry" items={pantry} />
        </section>

        <section aria-labelledby="method">
          <h2 id="method" className="section-title">{t("Method")}</h2>
          {recipe.converted && (
            <p className="field-hint metric-note">{t("Measures are metric, rounded from the original recipe.")}</p>
          )}
          <ol className="steps">
            {steps.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>

          {confirming && !cooked ? (
            <div className="cook-confirm">
              <h3>{t("How much did you eat?")}</h3>
              <label className="servings">
                <select value={servings} onChange={(e) => setServings(Number(e.target.value))} aria-label={t("Servings eaten")}>
                  {[0.5, 1, 1.5, 2, 3].map((n) => (
                    <option key={n} value={n}>
                      {servingsText(n)}
                      {recipe.calories != null && ` (${whole(recipe.calories * n)} kcal)`}
                    </option>
                  ))}
                </select>
              </label>
              {depletable.length > 0 && (
                <>
              <h3>{t("What ran out?")}</h3>
              <p className="feedback">
                {t("Ticked items come off your kitchen list. Fresh meat, fish and greens usually all go in, so they start ticked; untick what's left.")}
              </p>
              <ul className="scan-list">
                {depletable.map((d) => (
                  <li key={d.canonical}>
                    <label>
                      <input
                        type="checkbox"
                        checked={usedUp.has(d.canonical)}
                        onChange={() => toggle(d.canonical)}
                      />
                      <span className="scan-name">
                        {pretty(d.canonical)}
                        {d.usedFor && <span className="sub-hint"> {t("(used for {food})", { food: pretty(d.usedFor) })}</span>}
                      </span>
                      <span className="scan-qty">{usedUp.has(d.canonical) ? t("Ran out") : t("Some left")}</span>
                    </label>
                  </li>
                ))}
              </ul>
                </>
              )}
              <div className="detail-actions">
                <button className="btn" onClick={logCooked} disabled={busy}>
                  {usedUp.size > 0
                    ? t("Log it and remove {n} from your kitchen", { n: usedUp.size })
                    : t("Log it")}
                </button>
                <button className="btn secondary" onClick={() => setConfirming(false)} disabled={busy}>
                  {t("Cancel")}
                </button>
              </div>
            </div>
          ) : logged ? (
            <div className="notice cook-done" role="status">
              <p>
                {t("Logged. Enjoy!")}{" "}
                {logged.removed.length > 0 && (
                  <>
                    {t("Off your kitchen list: {foods}.", { foods: logged.removed.map(pretty).join(", ") })}{" "}
                    {listed.has("ran_out") ? (
                      t("On your shopping list.")
                    ) : (
                      <button className="link" onClick={() => toList(logged.removed, "ran_out")} disabled={busy}>
                        {t("Put what ran out on the shopping list")}
                      </button>
                    )}
                  </>
                )}
              </p>
              <button className="link" onClick={undo} disabled={busy}>
                {t("Undo")}
              </button>
            </div>
          ) : (
            <div className="detail-actions">
              {pinned ? (
                steps.length > 0 && (
                  <button className="btn" onClick={() => setCooking(true)}>
                    {t("Open cook mode")}
                  </button>
                )
              ) : (
                <button className="btn" onClick={cookNow}>
                  {t("I'm cooking this")}
                </button>
              )}
              <button className={pinned ? "btn" : "btn secondary"} onClick={logCooked} disabled={busy || cooked}>
                {t("I ate it")}
              </button>
            </div>
          )}
          {pinned && !confirming && !logged && (
            <p className="field-hint cooking-note">
              {tx("Pinned while you cook. Say “I ate it” when you've eaten, or {stop}.", { stop: <button
                className="link"
                onClick={() => {
                  stopCooking(id);
                  setPinned(false);
                }}
              >
                {t("stop cooking")}
              </button> })}
            </p>
          )}
          {error && <p className="error">{error}</p>}
        </section>
      </div>

      {cooking && (
        <CookMode title={displayName(recipe.name)} steps={steps} onClose={() => setCooking(false)} />
      )}
    </article>
  );
}

function Stat({ value, label }: { value: string | number; label: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

const GROUP_HINTS: Record<string, string> = {
  pantry: t("Basics Forkcast assumes every kitchen has."),
};

/** D70: rows in "In your kitchen" offer "Don't have it", rows in "Missing"
 *  offer "Have it", so a wrong guess about the kitchen is fixed where it shows. */
function IngredientGroup({
  label,
  kind,
  items,
  onFix,
  fixing,
}: {
  label: string;
  kind: string;
  items: Ingredient[];
  onFix?: (canonical: string, have: boolean) => void;
  fixing?: string | null;
}) {
  if (items.length === 0) return null;
  const shown = new Set<string>();
  return (
    <>
      <p className={`group-label ${kind}`}>{label}</p>
      {GROUP_HINTS[kind] && <p className="group-hint">{GROUP_HINTS[kind]}</p>}
      <ul className={`ingredient-list ${kind}`}>
        {items.map((ing, i) => {
          // One button per food: "lime zest" and "lime juice" both fix lime.
          const c = ing.canonical;
          const button = onFix && c && !shown.has(c) && (kind === "have" || kind === "missing");
          if (c) shown.add(c);
          return (
            // Keyed by the line itself, so a row's button never turns into another food's.
            <li key={`${ing.raw}|${ing.canonical}|${i}`}>
              <span className="ingredient-raw">{ing.raw}</span>
              {button && (
                <button
                  className="have-toggle"
                  onClick={() => onFix(c, kind === "missing")}
                  disabled={fixing != null}
                  aria-label={`${kind === "have" ? t("Don't have it") : t("Have it")}: ${pretty(c)}`}
                >
                  {fixing === c ? "…" : kind === "have" ? t("Don't have it") : t("Have it")}
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}

/** One step at a time, large enough to read from across the counter, with
 *  the screen kept awake where the browser allows it (Screen Wake Lock). */
function CookMode({ title, steps, onClose }: { title: string; steps: string[]; onClose: () => void }) {
  const [i, setI] = useState(0);
  const [awake, setAwake] = useState(false);

  useEffect(() => {
    let lock: WakeLockSentinel | null = null;
    let cancelled = false;
    navigator.wakeLock
      ?.request("screen")
      .then((l) => {
        if (cancelled) return void l.release();
        lock = l;
        setAwake(true);
      })
      .catch(() => setAwake(false));
    return () => {
      cancelled = true;
      lock?.release().catch(() => {});
    };
  }, []);

  const last = i === steps.length - 1;
  return (
    <div className="cook-mode" role="dialog" aria-modal="true" aria-label={t("Cook mode: {title}", { title })}>
      <div className="cook-head">
        <p className="kicker">{title}</p>
        <button className="icon-btn" aria-label={t("Close cook mode")} onClick={onClose}>
          <CloseIcon />
        </button>
      </div>
      <div className="cook-progress" aria-hidden="true">
        {steps.map((_, n) => (
          <span key={n} className={n <= i ? "done" : ""} />
        ))}
      </div>
      <div className="cook-step" aria-live="polite">
        <span className="step-number">
          {t("Step {i} of {n}", { i: i + 1, n: steps.length })}
        </span>
        <p>{steps[i]}</p>
      </div>
      <div className="cook-nav">
        <button className="btn secondary" onClick={() => setI(i - 1)} disabled={i === 0}>
          <BackIcon size={18} /> {t("Back")}
        </button>
        <button className="btn" onClick={() => (last ? onClose() : setI(i + 1))}>
          {last ? t("Done") : t("Next")} {!last && <NextIcon size={18} />}
        </button>
      </div>
      {awake && <p className="cook-awake">{t("Screen stays on while you cook.")}</p>}
    </div>
  );
}
