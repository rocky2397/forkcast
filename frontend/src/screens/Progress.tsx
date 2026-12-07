import { useState } from "react";
import { api, type DayClass, type Progress } from "../api";
import { locale, t, tx, whole as fmt } from "../i18n";

/** D40: streak, the last 14 days and the weekly recap. It rewards being on
 *  target, never eating less: a day under your minimum doesn't count. */

const LABEL: Record<DayClass, string> = {
  deficit: t("Deficit"),
  maintenance: t("Maintenance"),
  surplus: t("Surplus"),
  below_minimum: t("Below your minimum"),
  not_logged: t("Not logged"),
  today: t("Today, in progress"),
};


function dayName(iso: string) {
  return new Date(`${iso}T12:00:00`).toLocaleDateString(locale, { weekday: "short", day: "numeric", month: "short" });
}

const mealsIn = (n: number) => (n === 1 ? t("1 meal") : t("{n} meals", { n }));

/** The day strip's dots, in words. */
function dayText(d: Progress["strip"][number]) {
  return [
    `${dayName(d.date)}: ${LABEL[d.status]}`,
    d.status !== "not_logged" && `${fmt(d.calories)} kcal`,
    d.on_target && t("on target"),
  ]
    .filter(Boolean)
    .join(", ");
}

/** "3 meals cooked", with the number in bold and its own sentence for one. */
function Count({ n, one, many }: { n: number; one: string; many: string }) {
  return (n === 1 ? one : many).split("{n}").flatMap((part, i) => (i === 0 ? [part] : [<strong key={i}>{n}</strong>, part]));
}

/** D42: "Done for today?" — the user says whether a day's log is complete. */
export function DayCheck({ progress, onChange }: { progress: Progress; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  const today = progress.strip[progress.strip.length - 1];
  const yesterday = progress.strip[progress.strip.length - 2];
  async function answer(day: string, complete: boolean | null) {
    setBusy(true);
    try {
      await api.checkDay(day, complete);
      onChange();
    } finally {
      setBusy(false);
    }
  }
  if (yesterday && yesterday.meals > 0 && yesterday.confirmed === null) {
    return (
      <div className="day-check" role="group" aria-label={t("Was yesterday complete?")}>
        <p>
          {t("Was yesterday's log complete? {calories} kcal in {meals}.", { calories: fmt(yesterday.calories), meals: mealsIn(yesterday.meals) })}
        </p>
        <div className="day-check-actions">
          <button type="button" className="btn secondary" disabled={busy} onClick={() => answer(yesterday.date, true)}>
            {t("Yes, complete")}
          </button>
          <button type="button" className="btn secondary" disabled={busy} onClick={() => answer(yesterday.date, false)}>
            {t("No, I missed some")}
          </button>
        </div>
      </div>
    );
  }
  if (!today || today.meals === 0) return null;
  if (today.confirmed !== null) {
    return (
      <p className="day-check-done">
        {today.confirmed ? t("Today is marked complete.") : t("Today is marked incomplete and won't count.")}{" "}
        <button type="button" className="link-button" disabled={busy} onClick={() => answer(today.date, null)}>
          {t("Undo")}
        </button>
      </p>
    );
  }
  return (
    <div className="day-check" role="group" aria-label={t("Done for today?")}>
      <p>
        {t("Done for today?")} {today.meals === 1 && `${t("Only one meal logged so far.")} `}
        {t("Confirming tells your streak this day is complete.")}
      </p>
      <div className="day-check-actions">
        <button type="button" className="btn secondary" disabled={busy} onClick={() => answer(today.date, true)}>
          {t("Done for today")}
        </button>
      </div>
    </div>
  );
}

/** "On average 320 kcal a day under what you burn (plan: 400 under), over 9 logged days: roughly 0.4 kg less, as an estimate" */
function balanceText(b: NonNullable<Progress["recap"]["balance"]>) {
  const under = b.avg_per_day <= 0;
  const planned = fmt(Math.abs(b.planned_per_day));
  const kg = Math.abs(b.est_kg).toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const each = { kcal: fmt(Math.abs(b.avg_per_day)) };
  const average = under
    ? t("On average {kcal} kcal a day under what you burn", each)
    : t("On average {kcal} kcal a day over what you burn", each);
  const plan =
    b.planned_per_day === 0
      ? ""
      : ` (${b.planned_per_day < 0 ? t("plan: {kcal} under", { kcal: planned }) : t("plan: {kcal} over", { kcal: planned })})`;
  const days = b.days === 1 ? t("over 1 logged day") : t("over {n} logged days", { n: b.days });
  const estimate =
    b.est_kg <= 0 ? t("roughly {kg} kg less, as an estimate", { kg }) : t("roughly {kg} kg more, as an estimate", { kg });
  return `${average}${plan}, ${days}: ${estimate}`;
}

export function ProgressCard({ progress }: { progress: Progress }) {
  const { streak, strip, totals, recap } = progress;
  const logged = totals.days - totals.not_logged;
  return (
    <section className="progress-card" aria-labelledby="progress-title">
      <h2 id="progress-title" className="section-title">
        {streak > 0 ? streak === 1 ? t("1 day in a row on target") : t("{n} days in a row on target", { n: streak }) : t("Your days")}
      </h2>
      <p className="progress-hint">
        {t("A day is on target when you ate within 10% of your {target} kcal. Days you logged less than half of it count as not logged and don't break the streak.", { target: fmt(progress.target) })}
      </p>

      <ol className="day-strip" aria-label={t("The last 14 days")}>
        {strip.map((d) => (
          <li
            key={d.date}
            className={`day-dot ${d.status}${d.on_target ? " on-target" : ""}`}
            title={dayText(d)}
          >
            <span className="visually-hidden">{dayText(d)}</span>
          </li>
        ))}
      </ol>
      <ul className="day-legend" aria-hidden="true">
        <li className="deficit">{t("Deficit")}</li>
        <li className="maintenance">{t("Maintenance")}</li>
        <li className="surplus">{t("Surplus")}</li>
        <li className="not_logged">{t("Not logged")}</li>
        <li className="legend-target">{t("On target")}</li>
      </ul>

      <p className="progress-totals">
        {tx("Last {days} days: {deficit} in a deficit · {maintenance} at maintenance · {surplus} in a surplus", {
          days: totals.days,
          deficit: <strong>{totals.deficit}</strong>,
          maintenance: <strong>{totals.maintenance}</strong>,
          surplus: <strong>{totals.surplus}</strong>,
        })}
        {totals.below_minimum > 0 && (
          <>
            {" "}
            · {tx("{n} below your minimum", { n: <strong className="warn-text">{totals.below_minimum}</strong> })}
          </>
        )}{" "}
        · {t("{n} not logged. Measured against the {burn} kcal you burn.", { n: totals.not_logged, burn: fmt(progress.burn) })}
      </p>
      {logged > 0 && totals.below_minimum >= 2 && (
        <p className="progress-hint warn-text">
          {t("Eating under {minimum} kcal regularly isn't a faster route: those days never count as on target.", { minimum: fmt(progress.minimum) })}
        </p>
      )}

      <div className="recap" aria-labelledby="recap-title">
        <h3 id="recap-title" className="recap-title">
          {t("Last {days} days", { days: recap.days })}
        </h3>
        <ul className="recap-list">
          <li>
            <Count n={recap.cooked} one={t("{n} meal cooked")} many={t("{n} meals cooked")} />
            {recap.new_recipes > 0 &&
              `, ${recap.new_recipes === 1 ? t("1 new recipe") : t("{n} new recipes", { n: recap.new_recipes })}`}
          </li>
          <li>
            {tx("{n} of {logged} logged days on target", {
              n: <strong>{recap.days_on_target}</strong>,
              logged: recap.days_logged,
            })}
          </li>
          <li>
            <Count n={recap.protein_days} one={t("{n} day with your protein")} many={t("{n} days with your protein")} />
          </li>
          {recap.balance && <li>{balanceText(recap.balance)}</li>}
          {recap.liked > 0 && (
            <li>
              <Count n={recap.liked} one={t("{n} dish you liked")} many={t("{n} dishes you liked")} />
            </li>
          )}
        </ul>
      </div>
    </section>
  );
}
