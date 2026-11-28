import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  APP_LANGUAGE_STORAGE_KEY,
  I18nContext,
  detectSpeechLang,
  getStoredAppLanguage,
  normalizeAppLang,
  resolveBeatTitle,
  resolveConceptLabel,
  type AppLanguage,
  type I18nContextValue,
} from "./core";

export const LanguageProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [lang, setLangState] = useState<AppLanguage>(() => getStoredAppLanguage());

  useEffect(() => {
    try {
      window.localStorage.setItem(APP_LANGUAGE_STORAGE_KEY, lang);
    } catch {
      // Ignore storage quota / privacy mode failures.
    }
    if (typeof document !== "undefined") {
      document.documentElement.lang = lang;
    }
  }, [lang]);

  const setLang = useCallback((next: AppLanguage) => {
    setLangState(normalizeAppLang(next, "vi"));
  }, []);

  const tx = useCallback(
    (viText: string, enText: string) => (lang === "en" ? enText : viText),
    [lang]
  );

  const boundResolveConcept = useCallback(
    (node: {
      id?: string;
      label?: string;
      canonical_name?: string;
      display_label?: string;
    }) => resolveConceptLabel(node, lang),
    [lang]
  );

  const boundResolveBeat = useCallback(
    (beat: { title?: string; title_en?: string; archetype?: string }, beatNum: number = 1) =>
      resolveBeatTitle(beat, lang, beatNum),
    [lang]
  );

  const boundDetectSpeech = useCallback(
    (text: string) => detectSpeechLang(text, lang),
    [lang]
  );

  const value = useMemo<I18nContextValue>(
    () => ({
      lang,
      setLang,
      tx,
      resolveConceptLabel: boundResolveConcept,
      resolveBeatTitle: boundResolveBeat,
      detectSpeechLang: boundDetectSpeech,
    }),
    [lang, setLang, tx, boundResolveConcept, boundResolveBeat, boundDetectSpeech]
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
};
