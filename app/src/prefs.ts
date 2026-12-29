// Settings, kept in this webview's local storage (nothing leaves the PC).
import { NO_PICKS, type ModelPicks } from "./models";

type Prefs = { outDir: string; direction: string; ollamaUrl: string; ppocrDir: string; fallbackLang: string; theme: string;
  thenTranslate: boolean; translateFast: boolean } & ModelPicks;
const PREFS_KEY = "local-ocr-prefs";
export const prefs: Prefs = {
  outDir: "", direction: "auto", ollamaUrl: "http://127.0.0.1:11434", ppocrDir: "", fallbackLang: "auto", theme: "",
  thenTranslate: false, translateFast: false, ...NO_PICKS,
  ...JSON.parse(localStorage.getItem(PREFS_KEY) || "{}"),
};
export const savePrefs = () => localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
export const engineSettings = () => ({
  out_dir: prefs.outDir, direction: prefs.direction, ollama_url: prefs.ollamaUrl, ppocr_dir: prefs.ppocrDir,
  fallback_lang: prefs.fallbackLang, translate: prefs.thenTranslate, translate_fast: prefs.translateFast,
  horizontal_model: prefs.horizontalModel, translate_model: prefs.translateModel,
  translate_model_fast: prefs.translateModelFast, translate_model_other: prefs.translateModelOther,
});
