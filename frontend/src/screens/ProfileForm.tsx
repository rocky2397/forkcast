import { useState } from "react";
import { api, type Profile, type Targets, type WeightPlan } from "../api";
import { SAMPLE_PERSON } from "../sample";
import { decimal, locale, t, tx } from "../i18n";

const ACTIVITIES: { value: Profile["activity"]; label: string }[] = [
  { value: "sedentary", label: t("Sedentary (desk job, little exercise)") },
  { value: "light", label: t("Light (1–3 workouts/week)") },
  { value: "moderate", label: t("Moderate (3–5 workouts/week)") },
  { value: "active", label: t("Active (6–7 workouts/week)") },
  { value: "very_active", label: t("Very active (hard training + physical job)") },
];

const GOALS: { value: Profile["goal"]; label: string }[] = [
  { value: "cut", label: t("Lose fat (eat a little less)") },
  { value: "maintain", label: t("Keep my weight") },
  { value: "bulk", label: t("Build muscle (eat a little more)") },
];

const EMPTY = {
  sex: "",
  age: 0,
  height_cm: 0,
  weight_kg: 0,
  activity: "moderate",
  goal: "maintain",
} as unknown as Profile; // the inputs below won't submit until each is filled

export function ProfileForm({
  initial,
  onSaved,
  kicker,
  offerSample = false,
}: {
  initial: Profile | null;
  onSaved: (profile: Profile, targets: Targets, plan: WeightPlan | null, sample: boolean) => void;
  /** Overrides the line above the heading (the welcome says which step this is). */
  kicker?: string;
  /** D68: in the demo's welcome, a one-tap way past this screen without typing. */
  offerSample?: boolean;
}) {
  // D60: a new profile starts empty. Filled-in sample numbers looked like
  // yours, and saving them gave targets for someone else's body.
  const [form, setForm] = useState<Profile>(initial ?? EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const set = <K extends keyof Profile>(key: K, value: Profile[K]) =>
    setForm((f) => ({ ...f, [key]: value }));
  const filled = (v: number) => (v > 0 ? v : "");
  const number = (v: string) => (v === "" ? 0 : Number(v));
  // D39: the usual healthy range for this height (BMI 18.5 to 25), as context
  const m2 = (form.height_cm / 100) ** 2;
  const low = Math.ceil(18.5 * m2 * 2) / 2;
  const high = Math.floor(25 * m2 * 2) / 2;
  const hasGoal = form.goal_weight_kg != null;
  // D44: the pace is a share of body weight a week; the kilos follow from it.
  const gaining = hasGoal && (form.goal_weight_kg ?? 0) > form.weight_kg;
  const shares = gaining ? { gentle: 0.25, steady: 0.5 } : { gentle: 0.5, steady: 0.75 };
  const perWeek = (pct: number) => (form.weight_kg * pct / 100).toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 2 });

  /** D60: what's missing or out of range, in the app's words rather than the browser's. */
  function problem(): string | null {
    if (!form.sex) return t("Choose your sex: the estimate of what you burn depends on it.");
    if (!(form.age >= 14 && form.age <= 100)) return t("Enter an age between 14 and 100.");
    if (!(form.height_cm >= 120 && form.height_cm <= 230)) return t("Enter a height between 120 and 230 cm.");
    if (!(form.weight_kg >= 35 && form.weight_kg <= 250)) return t("Enter a weight between 35 and 250 kg.");
    return null;
  }

  async function save(sample = false) {
    const missing = sample ? null : problem();
    if (missing) {
      setError(missing);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = sample
        ? await api.saveProfile(SAMPLE_PERSON, true)
        : await api.saveProfile({ ...form, pace: form.pace ?? "steady" });
      onSaved(res.profile, res.targets, res.plan ?? null, sample);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="profile-form"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      <p className="kicker">{kicker ?? (initial ? t("Your profile") : t("One-time setup"))}</p>
      <h1 className="display">{t("Your daily targets")}</h1>
      {offerSample && (
        // D68 (changes D60 for the demo only): the form stays empty, so nothing
        // looks like your numbers; the made-up person is a separate, named choice.
        <div className="sample-offer">
          <p>
            <strong>{t("Just looking around?")}</strong>{" "}
            {t("Use a made-up person (34, 168 cm, 68 kg, aiming for 64 kg) and see the app working. You can put in your own numbers later under Edit profile.")}
          </p>
          <button type="button" className="btn secondary" disabled={busy} onClick={() => save(true)}>
            {t("Use a sample person")}
          </button>
        </div>
      )}
      <p className="lead">
        {tx("Forkcast uses this only to work out how many calories and how much protein, carbs and fat suit you each day. It starts from a widely used estimate of what your body burns, based on your sex, age, height and weight ({link}), adjusted for your activity and goal. Once you've logged complete days and weighed in for about two weeks, it learns what you really burn and uses that.", { link: <a href="https://doi.org/10.1093/ajcn/51.2.241" target="_blank" rel="noreferrer">
          {t("the study behind it")}
        </a> })}{initial && ` ${t("Targets update when you save.")}`}
      </p>
      <div className="form-grid">
      <label>
        {t("Sex")}
        <select required value={form.sex} onChange={(e) => set("sex", e.target.value as Profile["sex"])}>
          <option value="" disabled>
            {t("Choose")}
          </option>
          <option value="m">{t("Male")}</option>
          <option value="f">{t("Female")}</option>
        </select>
      </label>
      <label>
        {t("Age")}
        <input type="number" required min={14} max={100} placeholder={t("years")} value={filled(form.age)} onChange={(e) => set("age", number(e.target.value))} />
      </label>
      <label>
        {t("Height (cm)")}
        <input type="number" required min={120} max={230} placeholder="cm" value={filled(form.height_cm)} onChange={(e) => set("height_cm", number(e.target.value))} />
      </label>
      <label>
        {t("Weight (kg)")}
        <input type="number" required inputMode="decimal" min={35} max={250} step="any" placeholder="kg" value={filled(form.weight_kg)} onChange={(e) => set("weight_kg", number(e.target.value))} />
      </label>
      </div>
      <label>
        {t("Activity")}
        <select value={form.activity} onChange={(e) => set("activity", e.target.value as Profile["activity"])}>
          {ACTIVITIES.map((a) => (
            <option key={a.value} value={a.value}>{a.label}</option>
          ))}
        </select>
      </label>
      <label>
        {t("Goal weight in kg (optional)")}
        <input
          type="number"
          inputMode="decimal"
          min={35}
          max={250}
          step={0.5}
          placeholder="e.g. 70"
          value={form.goal_weight_kg ?? ""}
          onChange={(e) => set("goal_weight_kg", e.target.value === "" ? null : Number(e.target.value))}
        />
        <span className="field-hint">
          {form.height_cm >= 120 &&
            `${t("A healthy weight for {height} cm is about {low}–{high} kg.", { height: form.height_cm, low: decimal(low), high: decimal(high) })} `}
          {t("With a goal weight, Forkcast works out how much to eat each day and roughly how long it takes.")}
        </span>
      </label>
      {hasGoal ? (
        <label>
          {t("Pace")}
          <select value={form.pace ?? "steady"} onChange={(e) => set("pace", e.target.value as Profile["pace"])}>
            <option value="gentle">
              {form.weight_kg > 0 ? t("Gentle: about {kg} kg a week", { kg: perWeek(shares.gentle) }) : t("Gentle")}
            </option>
            <option value="steady">
              {form.weight_kg > 0 ? t("Steady: about {kg} kg a week", { kg: perWeek(shares.steady) }) : t("Steady")}
            </option>
          </select>
          <span className="field-hint">
            {t("A share of your weight: gentle is {gentle}% a week, steady {steady}%, so the kilos shrink as you get closer.", { gentle: decimal(shares.gentle, 2), steady: decimal(shares.steady, 2) })}
          </span>
        </label>
      ) : (
        <label>
          {t("Goal")}
          <select value={form.goal} onChange={(e) => set("goal", e.target.value as Profile["goal"])}>
            {GOALS.map((g) => (
              <option key={g.value} value={g.value}>{g.label}</option>
            ))}
          </select>
        </label>
      )}
      {hasGoal && (
        <p className="field-hint">
          {t("These are estimates, not medical advice. If you are pregnant, under 18 or have a health condition, talk to a doctor before changing how much you eat.")}
        </p>
      )}
      {error && (
        <p className="feedback error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="btn" disabled={busy}>
        {busy ? t("Saving…") : t("Save and work out my targets")}
      </button>
    </form>
  );
}
