import React, { createContext, useCallback, useEffect, useState } from "react";
import {
  isSupportedLanguage,
  LANGUAGE_HTML_CODES,
  LANGUAGE_STORAGE_KEY,
  SupportedLanguage,
} from "./languages";
import { TranslationKey, TRANSLATIONS } from "./translations";

export interface I18nContextValue {
  language: SupportedLanguage;
  setLanguage: (lang: SupportedLanguage) => void;
  t: (key: TranslationKey | string) => string;
}

export const I18nContext = createContext<I18nContextValue | null>(null);

function readInitialLanguage(): SupportedLanguage {
  try {
    if (typeof localStorage === "undefined") return "English";
    const stored = localStorage.getItem(LANGUAGE_STORAGE_KEY);
    return isSupportedLanguage(stored) ? stored : "English";
  } catch {
    return "English";
  }
}

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [language, setLanguageState] = useState<SupportedLanguage>(readInitialLanguage);

  useEffect(() => {
    if (typeof document !== "undefined") {
      document.documentElement.lang = LANGUAGE_HTML_CODES[language] || "en";
    }
  }, [language]);

  const setLanguage = useCallback((next: SupportedLanguage) => {
    const valid: SupportedLanguage = isSupportedLanguage(next) ? next : "English";
    setLanguageState(valid);
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(LANGUAGE_STORAGE_KEY, valid);
      }
    } catch {
      // Ignore storage errors
    }
    if (typeof document !== "undefined") {
      document.documentElement.lang = LANGUAGE_HTML_CODES[valid] || "en";
    }
  }, []);

  const t = useCallback(
    (key: TranslationKey | string): string => {
      const table = TRANSLATIONS[language] as Record<string, string>;
      const fallback = TRANSLATIONS.English as Record<string, string>;
      return table[key] ?? fallback[key] ?? key;
    },
    [language]
  );

  return (
    <I18nContext.Provider value={{ language, setLanguage, t }}>
      {children}
    </I18nContext.Provider>
  );
}
