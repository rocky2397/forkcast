// D80: Forkcast in German or English.
//
// The English text is its own key, gettext style: t("Log a meal") reads as what
// it shows, and de.ts holds the German. `npm run lint` fails when a text has no
// German or isn't wrapped (scripts/check-german.mjs), so neither language can
// fall behind unnoticed.
import { createElement, Fragment, type ReactNode } from "react";
import { DE, PORTIONS } from "./de";

export type Lang = "en" | "de";

const KEY = "forkcast.lang.v1";

/** What was chosen, else what the link says (?lang=de), else the browser's language. */
function pick(): Lang {
  const link = new URLSearchParams(window.location.search).get("lang");
  if (link === "de" || link === "en") return link;
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "de" || saved === "en") return saved;
  } catch {
    // Private mode: the browser's language then.
  }
  return navigator.language.toLowerCase().startsWith("de") ? "de" : "en";
}

export const lang: Lang = pick();
document.documentElement.lang = lang;

/** For dates and numbers: 1,234.5 and 7 December, or 1.234,5 and 7. Dezember. */
export const locale = lang === "de" ? "de-DE" : "en-GB";

/** Switch, for good: the page starts again in the other language. */
export function setLang(next: Lang) {
  const url = new URL(window.location.href);
  url.searchParams.delete("lang");
  try {
    localStorage.setItem(KEY, next);
  } catch {
    url.searchParams.set("lang", next); // private mode: the address remembers it
  }
  history.replaceState(history.state, "", url);
  window.location.reload();
}

const HOLE = /\{(\w+)\}/g;

const text = (en: string) => (lang === "de" ? (DE[en] ?? en) : en);

/** A text in the visitor's language, with {holes} filled in. */
export function t(en: string, vars: Record<string, string | number | null | undefined> = {}): string {
  return text(en).replace(HOLE, (whole, k: string) => (k in vars ? String(vars[k] ?? "") : whole));
}

/** The same with links or bold text in the holes: German may put them elsewhere in the sentence. */
export function tx(en: string, vars: Record<string, ReactNode>): ReactNode {
  return createElement(
    Fragment,
    null,
    ...text(en)
      .split(HOLE)
      .map((piece, i) => (i % 2 ? vars[piece] : piece)),
  );
}

/** Whole numbers: "1,234" or "1.234". */
export const whole = (n: number) => Math.round(n).toLocaleString(locale);

/** Up to `digits` decimals: "6.5" or "6,5". */
export const decimal = (n: number, digits = 1) => n.toLocaleString(locale, { maximumFractionDigits: digits });

/** ½ and 1½ as cooks write them. */
export const half = (n: number) => (n === 0.5 ? "½" : n === 1.5 ? "1½" : decimal(n, 2));

/** A food's portion ("slice", "2 tbsp"). Rare ones without a German word are just a portion: the grams follow. */
export function portionName(label: string): string {
  if (lang !== "de") return label;
  const [, n, unit] = label.match(/^(?:([\d.]+) )?(.*)$/)!;
  const word = PORTIONS[unit.trim().toLowerCase()] ?? "Portion";
  return n ? `${decimal(Number(n), 2)} ${word}` : word;
}

// --- ingredient names --------------------------------------------------------
// The server knows ~1,800 of them in German. German visitors load them once,
// before the first screen; English ones are the keys themselves.

const NAMES = "forkcast.names.de.v1";
let names: Record<string, string> = {};

export async function loadNames(): Promise<void> {
  if (lang !== "de") return;
  try {
    names = JSON.parse(localStorage.getItem(NAMES) ?? "{}");
  } catch {
    // Private mode, or never loaded.
  }
  const fresh = fetch("/api/names")
    .then((r) => (r.ok ? r.json() : null))
    .then((got: Record<string, string> | null) => {
      if (!got) return;
      names = got;
      try {
        localStorage.setItem(NAMES, JSON.stringify(got));
      } catch {
        // Loaded again next time.
      }
    })
    .catch(() => {}); // offline: what was kept, else English
  // Only a first visit waits for them.
  if (Object.keys(names).length === 0) await fresh;
}

/** An ingredient as people write it: "red onion", "rote Zwiebeln". */
export const foodName = (canonical: string) => names[canonical] ?? canonical.replaceAll("_", " ");
