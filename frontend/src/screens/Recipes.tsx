import { useEffect, useState } from "react";
import { LoadError, errorText } from "../LoadError";
import {
  api,
  pretty,
  type CookableRecipe,
  type MacroFocus,
  type ShoppingItem,
  type TasteProfile,
} from "../api";
import { displayName, foodColor, MEAL_NAMES, mealOfDay, whatsFor } from "../format";
import { useMediaQuery } from "../useMediaQuery";
import { Guide, GuideHint, HelpButton } from "../Guide";
import { useGuide } from "../useGuide";
import { RecipeView } from "./RecipeView";
import { BackIcon } from "../Icons";
import { CookingCard } from "../CookingCard";
import { locale, t, tx } from "../i18n";

const MACRO_LABELS: Record<MacroFocus["macro"], string> = {
  protein_g: t("protein"),
  carbs_g: t("carbs"),
  fat_g: t("fat"),
};

const COVERS: Record<MacroFocus["macro"], string> = {
  protein_g: t("Covers today's protein"),
  carbs_g: t("Covers today's carbs"),
  fat_g: t("Covers today's fat"),
};

const FILTERS = [t("Cookable now"), t("One away"), t("Two away")];

export function Recipes({ onBack }: { onBack?: () => void } = {}) {
  const [maxMissing, setMaxMissing] = useState(0);
  const [recipes, setRecipes] = useState<CookableRecipe[]>([]);
  const [tasteInfo, setTasteInfo] = useState<TasteProfile | null>(null);
  const [focus, setFocus] = useState<MacroFocus | null>(null);
  const [basket, setBasket] = useState<ShoppingItem[]>([]);
  // D71: Worth buying picks put on the shopping list from here.
  const [listed, setListed] = useState<Set<string>>(new Set());
  const [listFailed, setListFailed] = useState<string | null>(null);
  function putOnList(canonical: string) {
    setListed((prev) => new Set(prev).add(canonical));
    setListFailed(null);
    api.addToList([canonical], "worth_buying").catch(() => {
      // D66: a failed request says so.
      setListed((prev) => {
        const next = new Set(prev);
        next.delete(canonical);
        return next;
      });
      setListFailed(canonical);
    });
  }
  // D66: an open recipe on a phone is a step in the browser's history: Back closes it.
  const [openId, setOpenId] = useState<number | null>(() => history.state?.recipe ?? null);
  useEffect(() => {
    const onPop = (e: PopStateEvent) => setOpenId(e.state?.recipe ?? null);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  const closeRecipe = () => {
    if (history.state?.recipe != null) history.back();
    else setOpenId(null);
  };
  const [loading, setLoading] = useState(true);
  // D58: "Worth buying" takes a few seconds; say so while it works.
  const [basketLoading, setBasketLoading] = useState(true);
  const [withoutDesserts, setWithoutDesserts] = useState(false);
  const guide = useGuide("forkcast.feedguide.v1");
  // From 960px the list and the open recipe sit side by side.
  const wide = useMediaQuery("(min-width: 960px)");

  useEffect(() => {
    api.taste().then(setTasteInfo).catch(() => {});
    // Slower than the feed (it scans the near-miss corpus), so it loads
    // independently instead of holding the recipe list back.
    api
      .shopping()
      .then((s) => {
        setBasket(s.items);
        setWithoutDesserts(Boolean(s.without_desserts));
      })
      .catch(() => {})
      .finally(() => setBasketLoading(false));
  }, []);

  // A tester wanted more than three. The picks are made one after another,
  // so the first three stay the same and two more are added below them.
  const [moreBusy, setMoreBusy] = useState(false);
  async function showMore() {
    setMoreBusy(true);
    try {
      setBasket((await api.shopping(5)).items);
    } finally {
      setMoreBusy(false);
    }
  }

  const [feedError, setFeedError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    setLoading(true);
    setFeedError(null);
    api
      .cookable(maxMissing, true)
      .then((r) => {
        setRecipes(r.recipes);
        setFocus(r.macro_focus);
      })
      .catch((e) => setFeedError(errorText(e)))
      .finally(() => setLoading(false));
  }, [maxMissing, attempt]);

  // On a wide screen something is always open: the top recipe by default.
  const selected = openId ?? (wide ? recipes[0]?.id ?? null : null);

  if (!wide && openId !== null) {
    return <RecipeView id={openId} onBack={closeRecipe} />;
  }

  const leans = tasteInfo && tasteInfo.meals_logged > 0
    ? tasteInfo.profile.slice(0, 3).map((p) => pretty(p.ingredient)).join(", ")
    : null;
  const weekday = new Date().toLocaleDateString(locale, { weekday: "long" });

  const unlocksTotal = basket.reduce((n, i) => n + i.unlocks, 0);

  return (
    <div className="recipes-layout">
      <section className="screen" aria-label={t("Recipes")}>
        {onBack && (
          <button className="back" onClick={onBack}>
            <BackIcon size={20} /> {t("Cook")}
          </button>
        )}
        <p className="kicker">{weekday} · {MEAL_NAMES[mealOfDay()]}</p>
        <h1 className="display">{whatsFor(mealOfDay())}</h1>
        {(leans || (focus && focus.grams > 0)) && (
          <p className="lead">
            {leans && (
              <>
                {tx("From what you've cooked, you lean towards {foods}.", { foods: <em>{leans}</em> })}{" "}
              </>
            )}
            {focus && focus.grams > 0 && (
              <>
                {tx("You have {grams} to go today.", { grams: <strong>{focus.grams} g {MACRO_LABELS[focus.macro]}</strong> })}
              </>
            )}
          </p>
        )}

        <CookingCard
          onOpen={(rid) => {
            setOpenId(rid);
            if (!wide) {
              history.pushState({ tab: "recipes", recipe: rid }, "");
              window.scrollTo(0, 0);
            }
          }}
        />

        <div className="filter-row">
          <div className="filter-tabs" role="group" aria-label={t("How many ingredients you're missing")}>
            {FILTERS.map((label, n) => (
              <button key={label} aria-pressed={n === maxMissing} onClick={() => setMaxMissing(n)}>
                {label}
              </button>
            ))}
          </div>
          <HelpButton open={guide.open} onToggle={guide.toggle} label={t("How to read this list")} controls="feed-guide" />
        </div>

        {guide.hint && <GuideHint onOpen={guide.show} onDismiss={guide.dismiss} />}
        {guide.open && <FeedGuide onClose={guide.close} />}
        {/* D58: the shopping list sits below 30 recipes; a way to it from the top. */}
        {(basketLoading || basket.length > 0) && (
        <button
          type="button"
          className="link-button jump-shopping"
          onClick={() => {
            // D65: land on the heading, at the top, with focus there too.
            const heading = document.getElementById("worth-buying");
            heading?.scrollIntoView({ behavior: "smooth", block: "start" });
            heading?.focus({ preventScroll: true });
          }}
        >
          {t("What's worth buying? ↓")}
        </button>
        )}

        {loading && (
          <div aria-busy="true" aria-label={t("Searching 87,861 recipes")}>
            {[0, 1, 2].map((i) => (
              <div key={i} className="skeleton" aria-hidden="true">
                <span style={{ width: 90 }} />
                <span />
                <span />
              </div>
            ))}
          </div>
        )}
        {feedError && <LoadError error={feedError} onRetry={() => setAttempt((n) => n + 1)} />}
        {!loading && !feedError && recipes.length === 0 && (
          <p className="empty">
            {maxMissing === 0
              ? t("Nothing is cookable yet. Add what's in your kitchen, or look one ingredient away.")
              : t("Nothing this close yet. Add a few more ingredients to your kitchen.")}
          </p>
        )}

        {!loading && (
          <ul className="recipe-list">
            {recipes.map((r) => (
              <li key={r.id}>
                <RecipeCard
                  recipe={r}
                  focus={focus}
                  current={wide && r.id === selected}
                  onOpen={() => {
                    setOpenId(r.id);
                    // On a phone the recipe replaces the list: start at its top.
                    if (!wide) {
                      history.pushState({ tab: "recipes", recipe: r.id }, "");
                      window.scrollTo(0, 0);
                    }
                  }}
                />
              </li>
            ))}
          </ul>
        )}

        {basketLoading && (
          <section className="shopping" aria-labelledby="worth-buying" aria-busy="true">
            <h2 id="worth-buying" className="section-title" tabIndex={-1}>{t("Worth buying")}</h2>
            <p className="taste-note">{t("Working out which few things would unlock the most recipes…")}</p>
          </section>
        )}
        {basket.length > 0 && (
          <section className="shopping" aria-labelledby="worth-buying">
            <h2 id="worth-buying" className="section-title" tabIndex={-1}>{t("Worth buying")}</h2>
            <p className="taste-note">
              {t("These {n} unlock {total} more recipes together.", { n: basket.length, total: unlocksTotal })}
              {withoutDesserts && ` ${t("Desserts aren't counted, since you're losing weight.")}`}
            </p>
            <ol className="shopping-list">
              {basket.map((item, i) => (
                <li key={item.canonical} className="shopping-item">
                  <div className="shopping-head">
                    <span className="shopping-name">{pretty(item.canonical)}</span>
                    <span className="shopping-count">
                      {i === 0 ? t("{n} recipes", { n: item.unlocks }) : t("+{n} more", { n: item.unlocks })}
                    </span>
                  </div>
                  <div className="bar" aria-hidden="true">
                    <span style={{ width: `${Math.max(4, (item.unlocks / basket[0].unlocks) * 100)}%` }} />
                  </div>
                  <div className="shopping-examples">
                    {item.examples.map(displayName).join(" · ")}
                  </div>
                  {/* D71: one tap onto the shopping list. */}
                  <button
                    className="link list-add"
                    onClick={() => putOnList(item.canonical)}
                    disabled={listed.has(item.canonical)}
                    aria-label={
                      listed.has(item.canonical)
                        ? t("{food} is on your list", { food: pretty(item.canonical) })
                        : t("Put {food} on the shopping list", { food: pretty(item.canonical) })
                    }
                  >
                    {listed.has(item.canonical)
                      ? t("On your list")
                      : listFailed === item.canonical
                        ? t("Couldn't add it. Try again")
                        : t("Put on the shopping list")}
                  </button>
                </li>
              ))}
            </ol>
            {basket.length === 3 && (
              <button type="button" className="link-button" disabled={moreBusy} onClick={showMore}>
                {moreBusy ? t("Finding two more…") : t("Show 2 more")}
              </button>
            )}
          </section>
        )}
      </section>

      {wide && selected !== null && (
        <aside className="detail-pane" aria-label={t("Selected recipe")}>
          <RecipeView key={selected} id={selected} onBack={closeRecipe} />
        </aside>
      )}
    </div>
  );
}

export function RecipeCard({
  recipe: r,
  focus,
  current,
  onOpen,
}: {
  recipe: CookableRecipe;
  focus: MacroFocus | null;
  current: boolean;
  onOpen: () => void;
}) {
  const sig = r.signature ?? [];
  const have = r.ingredients_needed - r.ingredients_missing;
  const focusGrams = focus ? r[focus.macro] : null;
  const covers = focus && focus.grams > 0 && focusGrams != null && focusGrams >= focus.grams;
  return (
    <button className="recipe-card" aria-current={current ? "true" : undefined} onClick={onOpen}>
      <span className="signature">
        <span className="dots" aria-hidden="true">
          {sig.map((s) =>
            s.have ? (
              <span key={s.canonical} className="dot" style={{ background: foodColor(s.canonical, s.family) }} />
            ) : (
              <span key={s.canonical} className="dot missing" />
            ),
          )}
        </span>
        {t("{have} of {needed} in your kitchen", { have, needed: r.ingredients_needed })}
      </span>
      <span className="recipe-title">{displayName(r.name)}</span>
      <span className="recipe-meta">
        <span>{r.minutes} min</span>
        {r.calories != null && <span>{Math.round(r.calories)} kcal</span>}
        {r.protein_g != null && <span>{t("{n} g protein", { n: Math.round(r.protein_g) })}</span>}
      </span>
      {r.missing.length > 0 ? (
        r.missing.map((m) => (
          <span key={m} className="swap-line">
            {tx("Needs {food}", { food: <strong>{pretty(m)}</strong> })}
            {r.subs?.[m] && (
              <>
                {" "}— <em>{t("use your {food} instead", { food: pretty(r.subs[m]) })}</em>
              </>
            )}
          </span>
        ))
      ) : (
        <span className="recipe-tags">
          {r.like_your && <span className="tag-taste">{t("Like your {name}", { name: displayName(r.like_your.name) })}</span>}
          {covers ? (
            <span className="tag-fit">{COVERS[focus!.macro]}</span>
          ) : (
            r.macro_fit != null && r.macro_fit >= 0.8 && <span className="tag-fit">{t("Fits what's left today")}</span>
          )}
        </span>
      )}
    </button>
  );
}

/** "How to read this list": shown until dismissed, back any time via "?". */
function FeedGuide({ onClose }: { onClose: () => void }) {
  return (
    <Guide
      id="feed-guide"
      title={t("How to read this list")}
      onClose={onClose}
      items={[
        {
          term: (
            <>
              <span className="dots" aria-hidden="true">
                <span className="dot" style={{ background: "#D2553B" }} />
                <span className="dot" style={{ background: "#5B7F3F" }} />
                <span className="dot" style={{ background: "#E3B55B" }} />
                <span className="dot missing" />
              </span>
              <span className="visually-hidden">{t("Coloured dots")}</span>
            </>
          ),
          text: t("Each dot is one of the recipe's main ingredients, coloured by kind of food. A dashed dot is one you don't have."),
        },
        {
          term: t("5 of 5 in your kitchen"),
          text: t("How many of those you have. Salt, pepper, oil, butter, flour and sugar are assumed, so they never count as missing."),
        },
        {
          term: t("Like your Cherry Tomato Pasta"),
          termClass: "tag-taste",
          text: t("The dish you've cooked that this recipe is closest to, by its main ingredients. Recipes close to what you cook rank higher; dishes you marked Not for me don't count. It only appears when the match is close."),
        },
        {
          term: t("Fits what's left today"),
          termClass: "tag-fit",
          text: t("The dish's mix of protein, carbs and fat suits the calories and macros you still have open today."),
        },
        {
          term: t("One away · Two away"),
          text: t("Recipes you could cook after buying one or two things. If something in your kitchen works instead, the card says so."),
        },
      ]}
    />
  );
}
