import { useEffect, useRef, useState } from "react";
import { api, isDemo, scansOn, type CookableRecipe, type DaySummary, type MacroFocus } from "../api";
import { CookingCard } from "../CookingCard";
import { mealOfDay, whatsFor } from "../format";
import { ScanIcon } from "../Icons";
import { InstallHint } from "../InstallHint";
import { Leftovers } from "./Leftovers";
import { errorText } from "../LoadError";
import { RecipeCard } from "./Recipes";
import { locale, t, tx } from "../i18n";

const MACROS = [["protein_g", t("protein")], ["carbs_g", t("carbs")], ["fat_g", t("fat")]] as const;

/** D76: "To go: 113 g protein · 252 g carbs. Over: 5 g fat." Null with nothing to say. */
function macrosLeft({ targets, totals }: DaySummary): string | null {
  if (!targets) return null;
  const toGo: string[] = [];
  const over: string[] = [];
  for (const [key, name] of MACROS) {
    const grams = Math.round(targets[key] - totals[key]);
    if (grams > 0) toGo.push(`${grams} g ${name}`);
    if (grams < 0) over.push(`${-grams} g ${name}`);
  }
  const parts = [toGo.length && t("To go: {macros}.", { macros: toGo.join(" · ") }), over.length && t("Over: {macros}.", { macros: over.join(" · ") })];
  return parts.filter(Boolean).join(" ") || null;
}

/** D72: the home screen. What's left of today, the fridge (one tap from the
 *  kitchen list and the shopping list), the three meals that fit best, and a
 *  way to log anything else. Fridge, pick, ate it. */
export function Cook({
  onOpenRecipe,
  onKitchen,
  onScan,
  onAllMeals,
  onLog,
  onDay,
}: {
  onOpenRecipe: (id: number) => void;
  onKitchen: () => void;
  /** A photo to read, or the demo's sample fridge; the Kitchen screen takes it from there. */
  onScan: (start: { file: File } | { sample: true }) => void;
  onAllMeals: () => void;
  onLog: () => void;
  onDay: () => void;
}) {
  const [day, setDay] = useState<DaySummary | null>(null);
  const [fridge, setFridge] = useState<{ items: number; list: number } | null>(null);
  const [meals, setMeals] = useState<{ recipes: CookableRecipe[]; away: boolean } | null>(null);
  const [focus, setFocus] = useState<MacroFocus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const loadDay = () => api.day().then(setDay).catch(() => {});
  useEffect(() => {
    loadDay();
    // Cookable now first; if fewer than three, the ones a single item away.
    // An empty kitchen gets no suggestions: "one thing away" would be any
    // one-ingredient recipe, which helps nobody.
    Promise.all([api.inventory(), api.list(), api.cookable(0, true)])
      .then(async ([inv, list, now]) => {
        setFridge({ items: inv.items.length, list: list.items.length });
        setFocus(now.macro_focus);
        if (inv.items.length === 0) return setMeals({ recipes: [], away: false });
        if (now.recipes.length >= 3) return setMeals({ recipes: now.recipes.slice(0, 3), away: false });
        const near = await api.cookable(1, true);
        setMeals({ recipes: [...now.recipes, ...near.recipes].slice(0, 3), away: now.recipes.length === 0 });
      })
      .catch((e) => setError(errorText(e)));
  }, []);

  const left = day?.targets ? Math.round(day.targets.calories - day.totals.calories) : null;
  // Over on calories, "to go" would read as an order to eat more.
  const macros = day && left != null && left > 0 ? macrosLeft(day) : null;
  const meal = mealOfDay();

  return (
    <div className="screen cook">
      <p className="kicker">{new Date().toLocaleDateString(locale, { weekday: "long" })}</p>
      <h1 className="display">{whatsFor(meal)}</h1>
      {left != null && (
        <p className="lead">
          {left >= 0 ? (
            <>
              {tx("{calories} left today", { calories: <strong>{left.toLocaleString(locale)} kcal</strong> })}
            </>
          ) : (
            <>
              {tx("{calories} over today", { calories: <strong>{(-left).toLocaleString(locale)} kcal</strong> })}
            </>
          )}
          .{" "}
          <button className="link" onClick={onDay}>
            {t("See your day")}
          </button>
        </p>
      )}
      {macros && <p className="macros-left">{macros}</p>}

      <CookingCard onOpen={onOpenRecipe} />

      {/* D75: a pot cooked ahead comes before cooking something new. */}
      <Leftovers where="cook" onEaten={loadDay} />

      <section className="fridge-card" aria-labelledby="fridge-title">
        <h2 id="fridge-title" className="group-label">
          {t("Your fridge")}
        </h2>
        <p>
          {fridge
            ? [
                fridge.items === 1 ? t("1 thing in your kitchen") : t("{n} things in your kitchen", { n: fridge.items }),
                fridge.list > 0 && t("{n} on your shopping list", { n: fridge.list }),
              ]
                .filter(Boolean)
                .join(", ") + "."
            : " "}
        </p>
        <input
          ref={fileRef}
          type="file"
          accept="image/*"
          capture="environment"
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) onScan({ file });
          }}
        />
        <div className="fridge-actions">
          {scansOn() && (
            <button className="btn scan-primary" onClick={() => fileRef.current?.click()}>
              <ScanIcon size={20} /> {t("Scan your fridge")}
            </button>
          )}
          {isDemo() && (
            <button className={scansOn() ? "btn secondary" : "btn"} onClick={() => onScan({ sample: true })}>
              {t("Use a sample fridge")}
            </button>
          )}
          <button className="link" onClick={onKitchen}>
            {t("See what's in your fridge")}
          </button>
        </div>
      </section>

      <section aria-labelledby="fits-title">
        <h2 id="fits-title" className="section-title">
          {meals?.away ? t("One thing away") : t("Meals that fit")}
        </h2>
        {error && <p className="error">{error}</p>}
        {meals && meals.recipes.length === 0 && (
          <p className="empty-note">
            {fridge?.items === 0
              ? t("Your kitchen is empty. Scan your fridge or add a few things to see meals that fit.")
              : t("Nothing fits what's in your kitchen yet. Update your fridge to see meals.")}
          </p>
        )}
        <div className="cook-picks">
          {meals?.recipes.map((r) => (
            <RecipeCard key={r.id} recipe={r} focus={focus} current={false} onOpen={() => onOpenRecipe(r.id)} />
          ))}
        </div>
        <button className="btn secondary see-all" onClick={onAllMeals}>
          {t("See all meals")}
        </button>
      </section>

      <p className="cook-log">
        {t("Ate something else?")}{" "}
        <button className="link" onClick={onLog}>
          {t("Log it")}
        </button>
      </p>

      <InstallHint />
    </div>
  );
}
