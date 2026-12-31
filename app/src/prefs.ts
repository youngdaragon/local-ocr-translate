// Settings, kept in this webview's local storage (nothing leaves the PC).
import { NO_PICKS, type ModelPicks } from "./models";
import { translateSettings, type Speed, type TranslateMode } from "./screen";

type Prefs = { outDir: string; direction: string; ollamaUrl: string; ppocrDir: string; fallbackLang: string; theme: string;
  translate: TranslateMode; lastSpeed: Speed } & ModelPicks;
const PREFS_KEY = "local-ocr-prefs";

/** Settings saved by 0.6 and before had a "translate after reading" box and a separate speed: one choice now. */
export function migratePrefs(saved: Record<string, unknown>): Record<string, unknown> {
  const { thenTranslate, translateFast, ...rest } = saved;
  if (thenTranslate === undefined && translateFast === undefined) return rest;
  const speed: Speed = translateFast ? "fast" : "accurate";
  return { translate: thenTranslate ? speed : "off", lastSpeed: speed, ...rest };
}

export const prefs: Prefs = {
  outDir: "", direction: "auto", ollamaUrl: "http://127.0.0.1:11434", ppocrDir: "", fallbackLang: "auto", theme: "",
  translate: "off", lastSpeed: "accurate", ...NO_PICKS,
  ...migratePrefs(JSON.parse(localStorage.getItem(PREFS_KEY) || "{}")),
};
export const savePrefs = () => localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
export const engineSettings = () => ({
  out_dir: prefs.outDir, direction: prefs.direction, ollama_url: prefs.ollamaUrl, ppocr_dir: prefs.ppocrDir,
  fallback_lang: prefs.fallbackLang, ...translateSettings(prefs.translate, prefs.lastSpeed),
  horizontal_model: prefs.horizontalModel, translate_model: prefs.translateModel,
  translate_model_fast: prefs.translateModelFast, translate_model_other: prefs.translateModelOther,
});
