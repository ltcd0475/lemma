import { createContext, useContext } from "react";

export type AppLanguage = "vi" | "en";

export const APP_LANGUAGE_STORAGE_KEY = "omni_tutor_lang_v1";

const VI_DIACRITIC_RE =
  /[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]/i;

const ARCHETYPE_EN_LABELS: Record<string, string> = {
  intuition: "Intuition & Core Idea",
  definition_formula: "Definitions & Core Formulas",
  derivation_proof: "Formal Derivation & Proof",
  worked_example: "Worked Example",
  algorithm_trace: "Algorithm Trace & Steps",
  comparison: "Comparison & Trade-offs",
  synthesis: "Synthesis & Key Takeaways",
};

export function normalizeAppLang(
  raw: unknown,
  fallback: AppLanguage = "vi"
): AppLanguage {
  const val = String(raw || "")
    .trim()
    .toLowerCase();
  if (!val) return fallback;
  if (val.startsWith("en")) return "en";
  if (val.startsWith("vi")) return "vi";
  return fallback;
}

export function getStoredAppLanguage(): AppLanguage {
  if (typeof window === "undefined") return "vi";
  try {
    return normalizeAppLang(window.localStorage.getItem(APP_LANGUAGE_STORAGE_KEY), "vi");
  } catch {
    return "vi";
  }
}

export function hasVietnameseDiacritics(text: string): boolean {
  return VI_DIACRITIC_RE.test(String(text || ""));
}

export function detectSpeechLang(
  text: string,
  fallbackLang: AppLanguage = "vi"
): "vi-VN" | "en-US" {
  const clean = String(text || "").trim();
  if (clean) {
    if (hasVietnameseDiacritics(clean)) {
      return "vi-VN";
    }
    const alphaWords = clean.match(/[a-zA-Z]{2,}/g) || [];
    if (alphaWords.length >= 4) {
      return "en-US";
    }
  }
  return fallbackLang === "en" ? "en-US" : "vi-VN";
}

export function resolveConceptLabel(
  node: {
    id?: string;
    label?: string;
    canonical_name?: string;
    display_label?: string;
  },
  lang: AppLanguage
): string {
  const displayLbl = String(node.display_label || node.label || "").trim();
  const canonicalLbl = String(node.canonical_name || "").trim();
  const idLbl = String(node.id || "").trim();
  if (lang === "en") {
    return canonicalLbl || displayLbl || idLbl;
  }
  return displayLbl || canonicalLbl || idLbl;
}

export function resolveBeatTitle(
  beat: {
    title?: string;
    title_en?: string;
    archetype?: string;
  },
  lang: AppLanguage,
  beatNum: number = 1
): string {
  const viTitle = String(beat.title || "").trim();
  const enTitle = String(beat.title_en || "").trim();
  if (lang === "en") {
    if (enTitle) return enTitle;
    if (viTitle && !hasVietnameseDiacritics(viTitle)) return viTitle;
    const archKey = String(beat.archetype || "").trim();
    return ARCHETYPE_EN_LABELS[archKey] || `Beat ${beatNum}`;
  }
  return viTitle || enTitle || `Chặng ${beatNum}`;
}

export interface I18nContextValue {
  lang: AppLanguage;
  setLang: (next: AppLanguage) => void;
  tx: (viText: string, enText: string) => string;
  resolveConceptLabel: (node: {
    id?: string;
    label?: string;
    canonical_name?: string;
    display_label?: string;
  }) => string;
  resolveBeatTitle: (
    beat: { title?: string; title_en?: string; archetype?: string },
    beatNum?: number
  ) => string;
  detectSpeechLang: (text: string) => "vi-VN" | "en-US";
}

export const I18nContext = createContext<I18nContextValue | null>(null);

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    const fallbackLang = getStoredAppLanguage();
    return {
      lang: fallbackLang,
      setLang: () => undefined,
      tx: (viText: string, enText: string) => (fallbackLang === "en" ? enText : viText),
      resolveConceptLabel: (node) => resolveConceptLabel(node, fallbackLang),
      resolveBeatTitle: (beat, beatNum = 1) => resolveBeatTitle(beat, fallbackLang, beatNum),
      detectSpeechLang: (text) => detectSpeechLang(text, fallbackLang),
    };
  }
  return ctx;
}
