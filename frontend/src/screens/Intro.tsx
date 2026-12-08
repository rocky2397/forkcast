import { useState } from "react";
import { api, hasMovedHere, isDemo, type Profile, type Targets, type WeightPlan } from "../api";
import { ProfileForm } from "./ProfileForm";
import { rememberSample } from "../sample";
import { PlanLine } from "./Today";
import { t, tx, whole } from "../i18n";
import { LangSwitch } from "../LangSwitch";
import { installed } from "../install";

/** First visit (D68, replacing D16's walkthrough).
 *
 *  A growth PM's review: the old first screen explained how to set the app up, not
 *  what you get, and the profile could be skipped although nothing fits your
 *  day without it. So: what you get, how it works, your targets (required;
 *  the demo offers a made-up person instead of typing), then the payoff,
 *  your day in numbers. Anyone who already has a profile never sees this.
 */
type Stage = "value" | "how" | "profile" | "day";

const STEPS = [
  {
    title: t("Your kitchen"),
    text: t("Scan your shopping or type it in, in English or German. You tick a checklist first, so nothing misread is saved."),
  },
  {
    title: t("Pick a meal"),
    text: t("87,861 recipes, best fits first: what you have, the dishes you like and what's left of today's calories and protein."),
  },
  {
    title: t("Say you ate it"),
    text: t("Tap “I ate it”, or log anything else by photo, barcode or a few words. With your weigh-ins, Forkcast learns what you really burn."),
  },
];

export function Intro({
  startAt,
  onWelcomed,
  onDone,
}: {
  /** "profile" for someone who has seen the first two screens before. */
  startAt: "value" | "profile";
  onWelcomed: () => void;
  /** Where to go next: the meal picks, or Today. */
  onDone: (next: "cook" | "today") => void;
}) {
  const [stage, setStage] = useState<Stage>(startAt);
  const [saved, setSaved] = useState<{ targets: Targets; plan: WeightPlan | null; sample: boolean } | null>(null);

  function to(next: Stage) {
    setStage(next);
    window.scrollTo(0, 0);
  }

  if (stage === "value")
    return (
      <div className="intro">
        <LangSwitch />
        <p className="kicker">Forkcast</p>
        <h1>{t("Meals that fit your fridge and your goal.")}</h1>
        <p className="intro-tagline">
          {t("It picks recipes from what you already have and what's left of today's calories and protein, and learns what your body really burns.")}
        </p>
        <button className="btn" onClick={() => to("how")}>
          {t("Get started")}
        </button>
        {isDemo() && <p className="intro-note">{t("A demo: no sign-up, private to this browser.")}</p>}
        {hasMovedHere() && installed() && <MoveCode />}
      </div>
    );

  if (stage === "how")
    return (
      <div className="intro">
        <p className="kicker">{t("How it works")}</p>
        <h1>{t("Three steps a day")}</h1>
        <ol className="intro-steps">
          {STEPS.map((s, i) => (
            <li key={s.title}>
              <span className="intro-num" aria-hidden="true">
                {i + 1}
              </span>
              <div>
                <strong>{s.title}</strong>
                <p>{s.text}</p>
              </div>
            </li>
          ))}
        </ol>
        {isDemo() && (
          // D57: what this demo kitchen starts with, said before anyone wonders.
          <p className="intro-note intro-demo">
            {t("This demo kitchen already has 25 ingredients and two dishes cooked earlier this week, so you can pick a meal straight away.")}
          </p>
        )}
        <button
          className="btn"
          onClick={() => {
            api.step("welcome_finished");
            onWelcomed();
            to("profile");
          }}
        >
          {t("Set my targets")}
        </button>
        <button className="intro-skip" onClick={() => to("value")}>
          {t("Back")}
        </button>
      </div>
    );

  if (stage === "profile")
    return (
      <div className="screen intro-profile">
        <ProfileForm
          initial={null}
          kicker={t("Last step")}
          offerSample={isDemo()}
          onSaved={(_p: Profile, targets, plan, sample) => {
            rememberSample(sample);
            setSaved({ targets, plan, sample });
            to("day");
          }}
        />
      </div>
    );

  const targets = saved!.targets;
  return (
    <div className="intro">
      <p className="kicker">{saved!.sample ? t("The sample person's targets") : t("Your targets")}</p>
      <h1>{t("Here's your day")}</h1>
      <div className="day-targets">
        <div>
          {tx("{calories} kcal a day", { calories: <strong>{whole(targets.calories)}</strong> })}
        </div>
        <div>
          {tx("{grams} protein", { grams: <strong>{whole(targets.protein_g)} g</strong> })}
        </div>
      </div>
      {saved!.plan && <PlanLine plan={saved!.plan} />}
      <p className="day-note">
        {t("That's a formula's estimate. After about two weeks of weigh-ins and complete days, Forkcast learns what you really burn and adjusts it.")}
      </p>
      <button className="btn" onClick={() => onDone("cook")}>
        {t("See meals that fit")}
      </button>
      <button className="intro-skip" onClick={() => onDone("today")}>
        {t("See my day")}
      </button>
    </div>
  );
}

/** D81: an app on the home screen keeps its own storage, so the old one's
 *  kitchen comes over as a code. Only there (in a browser it comes by itself),
 *  and only once Forkcast has moved. */
function MoveCode() {
  const [code, setCode] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <details className="intro-move">
      <summary>{t("Coming from the old app?")}</summary>
      <form
        className="add-row"
        onSubmit={(e) => {
          e.preventDefault();
          api
            .moveKitchen(code.trim())
            .then(() => window.location.reload())
            .catch((err) => setProblem(err instanceof Error ? err.message : String(err)));
        }}
      >
        <input
          aria-label={t("Code from the old app")}
          placeholder={t("Code from the old app")}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
        <button disabled={!code.trim()}>{t("Bring my data")}</button>
      </form>
      {problem && <p className="error" role="alert">{problem}</p>}
    </details>
  );
}
