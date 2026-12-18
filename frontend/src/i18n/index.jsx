import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import zhCN from "./zh-CN.js";
import en from "./en.js";

export const LOCALE_STORAGE_KEY = "pa_locale";
export const SUPPORTED_LOCALES = ["zh-CN", "en"];
const DICTIONARIES = { "zh-CN": zhCN, en };

function detectLocale() {
  try {
    const saved = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    if (saved === "zh-CN" || saved === "en") return saved;
  } catch {
    // Blocked storage falls back to browser language.
  }
  let candidates = [];
  if (typeof navigator !== "undefined") {
    if (Array.isArray(navigator.languages) && navigator.languages.length) {
      candidates = navigator.languages;
    } else if (navigator.language) {
      candidates = [navigator.language];
    }
  }
  const browser = String(candidates[0] || "").trim().toLowerCase();
  if (!browser) return "en";
  return browser.startsWith("zh") ? "zh-CN" : "en";
}

export function translate(locale, key, vars) {
  const dictionary = DICTIONARIES[locale] || DICTIONARIES.en;
  let value = dictionary[key];
  if (value === undefined) value = zhCN[key];
  if (value === undefined) return key;
  if (!vars) return value;
  return String(value).replace(/\{(\w+)\}/g, (match, name) =>
    Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : match
  );
}

export function intlLocale(locale) {
  return locale === "zh-CN" ? "zh-CN" : "en-US";
}

const LocaleContext = createContext({
  locale: "en",
  setLocale: () => {},
  t: (key, vars) => translate("en", key, vars),
});

export function LocaleProvider({ children }) {
  const [locale, setLocaleState] = useState(detectLocale);
  const setLocale = useCallback((next) => {
    if (next !== "zh-CN" && next !== "en") return;
    setLocaleState(next);
    try {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, next);
    } catch {
      // Ignore blocked storage; the in-memory choice still applies.
    }
  }, []);
  const t = useCallback(
    (key, vars) => translate(locale, key, vars),
    [locale]
  );
  useEffect(() => {
    if (typeof document !== "undefined") {
      document.documentElement.lang = locale === "zh-CN" ? "zh-CN" : "en";
    }
  }, [locale]);
  const value = useMemo(() => ({ locale, setLocale, t }), [locale, setLocale, t]);
  return (
    <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>
  );
}

export function useI18n() {
  return useContext(LocaleContext);
}

export function LanguageSwitcher({ className = "" }) {
  const { locale, setLocale, t } = useI18n();
  return (
    <div
      className={`lang-switch ${className}`}
      role="group"
      aria-label={t("language.label")}
    >
      <button
        type="button"
        className={locale === "zh-CN" ? "on" : ""}
        aria-pressed={locale === "zh-CN"}
        onClick={() => setLocale("zh-CN")}
      >
        {t("language.zh")}
      </button>
      <button
        type="button"
        className={locale === "en" ? "on" : ""}
        aria-pressed={locale === "en"}
        onClick={() => setLocale("en")}
      >
        {t("language.en")}
      </button>
    </div>
  );
}
