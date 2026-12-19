import { useContext } from "react";
import { I18nContext, I18nContextValue } from "./I18nProvider";
import { TRANSLATIONS } from "./translations";

const FALLBACK_CONTEXT: I18nContextValue = {
  language: "English",
  setLanguage: () => {},
  t: (key: string) => (TRANSLATIONS.English as Record<string, string>)[key] ?? key,
};

export function useTranslation(): I18nContextValue {
  const ctx = useContext(I18nContext);
  return ctx ?? FALLBACK_CONTEXT;
}
