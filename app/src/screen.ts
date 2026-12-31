// Decisions of the window that do not need the page: the translation choice, the start button, what the picture area
// shows, the order of the check rows, text paired with its translation. Pure, tested in screen.test.ts.
import { type CheckRow } from "./check";
import { DEFAULT_MODEL, type Installed, type ModelPicks } from "./models";

export type TranslateMode = "off" | "accurate" | "fast";
export type Speed = "accurate" | "fast";

/** What the engine gets: translate right after reading, and the model size for any translation (a page by hand too). */
export function translateSettings(mode: TranslateMode, lastSpeed: Speed) {
  return { translate: mode !== "off", translate_fast: (mode === "off" ? lastSpeed : mode) === "fast" };
}

/** Picking a speed also makes it the one for translating a page by hand while the choice is off. */
export function chooseTranslate(cur: { translate: TranslateMode; lastSpeed: Speed }, mode: TranslateMode) {
  return { translate: mode, lastSpeed: mode === "off" ? cur.lastSpeed : mode };
}

/** A model id in a few words: no hf.co owner, no GGUF tag, no ':latest'. */
export function modelName(id: string): string {
  if (id.includes("PaddleOCR-VL")) return "PaddleOCR-VL 1.5";
  return id.replace(/^hf\.co\/[^/]+\//, "").replace(/-GGUF.*$/, "").replace(/:latest$/, "");
}

function sized(id: string, installed: Installed[] | null) {
  const m = installed?.find((x) => x.name === id);
  return m?.size ? ` · ${(m.size / 1e9).toFixed(1)}GB` : "";
}

/** The three choices of the translation menu, each with what it does and the model it uses. */
export function translateChoices(picks: ModelPicks, installed: Installed[] | null) {
  const main = picks.translateModel, small = picks.translateModelFast;
  return [
    { value: "off" as const, title: "번역 안 함", detail: "글만 읽어 저장합니다" },
    {
      value: "accurate" as const, title: "정확하게",
      detail: main ? `${modelName(main)}${sized(main, installed)}` : "Hy-MT3 30B · 번역 전용, 크고 느림 (메모리 약 20GB)",
    },
    {
      value: "fast" as const, title: "빠르게",
      detail: small ? `${modelName(small)}${sized(small, installed)}` : `${modelName(DEFAULT_MODEL.translateModelFast)} · 빠르지만 뜻이 틀리는 곳이 더 많음`,
    },
  ];
}

/** Why the start button is off, or "" when it can be pressed. ready null: the check has not answered yet. */
export function startBlock(s: { ready: boolean | null; items: number; busy: boolean; missing?: string }): string {
  if (s.busy) return "작업이 끝난 뒤에 시작할 수 있습니다";
  if (s.ready === null) return "준비 상태를 확인하는 중입니다";
  if (!s.ready) return `준비되지 않은 것이 있어 읽을 수 없습니다 (${s.missing || "준비 상태 참고"}). 오른쪽 위 준비 상태를 확인하세요`;
  if (!s.items) return "먼저 이미지를 넣으세요";
  return "";
}

/** setup: what is missing, big (not ready, nothing added). empty: the drop area with the short guide. page: the pages. */
export function stageMode(ready: boolean | null, items: number): "setup" | "empty" | "page" {
  if (items) return "page";
  return ready === false ? "setup" : "empty";
}

const ORDER: Record<CheckRow["kind"], number> = { bad: 0, warn: 1, off: 2, opt: 3, ok: 4 };

/** Rows to act on (worst first) and ready rows; must = the first row that blocks reading. */
export function splitChecks(rows: CheckRow[]) {
  const need = rows.filter((r) => r.kind !== "ok").sort((a, b) => ORDER[a.kind] - ORDER[b.kind]);
  return { need, ok: rows.filter((r) => r.kind === "ok"), must: need.find((r) => r.kind === "bad") };
}

const paragraphs = (t: string) => t.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);

/** Each paragraph (or, for one block each, each line) of the text with its translation under it; null when they do not
 * line up. */
export function pairParagraphs(text: string, translation: string): { o: string; k: string }[] | null {
  const o = paragraphs(text);
  if (!translation) return o.map((p) => ({ o: p, k: "" }));
  const k = paragraphs(translation);
  if (o.length === 1 && k.length === 1) { // one block each (the models often write no blank lines): line by line
    const ol = o[0].split("\n").filter((l) => l.trim()), kl = k[0].split("\n").filter((l) => l.trim());
    return ol.length === kl.length ? ol.map((l, i) => ({ o: l, k: kl[i] })) : null;
  }
  return k.length === o.length ? o.map((p, i) => ({ o: p, k: k[i] })) : null;
}
