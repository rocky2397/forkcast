import { lang, setLang } from "./i18n";

/** D80: the other language, in that language's own words. */
export function LangSwitch() {
  const other = lang === "de" ? "en" : "de";
  return (
    <button type="button" className="lang-switch" lang={other} onClick={() => setLang(other)}>
      {other === "de" ? "Deutsch" : "English"}
    </button>
  );
}
