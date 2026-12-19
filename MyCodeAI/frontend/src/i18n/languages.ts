export const SUPPORTED_LANGUAGES = [
  "English",
  "Tamil",
  "Hindi",
  "Spanish",
  "French",
  "German",
  "Japanese",
  "Chinese",
] as const;

export type SupportedLanguage = (typeof SUPPORTED_LANGUAGES)[number];

export const LANGUAGE_HTML_CODES: Record<SupportedLanguage, string> = {
  English: "en",
  Tamil: "ta",
  Hindi: "hi",
  Spanish: "es",
  French: "fr",
  German: "de",
  Japanese: "ja",
  Chinese: "zh",
};

export const LANGUAGE_STORAGE_KEY = "myai-language";

export function isSupportedLanguage(value: unknown): value is SupportedLanguage {
  return typeof value === "string" && (SUPPORTED_LANGUAGES as readonly string[]).includes(value);
}
