// Pure state for the window: engine events (JSON lines from `python -m local_ocr read --jsonl`, passed through by
// the Rust side) -> per-image rows and overall progress. No DOM here, so it is tested on its own.

export type Status = "waiting" | "reading" | "done" | "loop" | "error" | "stopped";
export type TrStatus = "none" | "waiting" | "translating" | "done" | "check" | "skipped" | "error" | "stopped";

export interface Item {
  file: string;
  name: string;
  status: Status;
  model: string;
  direction: string;
  seconds: number;
  text: string;
  output: string;
  error: string;
  note: string;
  loopReason: string;
  fallbackLang: string;
  lang: string; // detected, or the one the translation used
  langHow: string; // how it was decided: 문자, 낱말, 추정, 모름, 직접 지정
  langChoice: string; // "auto" or a code the user picked
  trStatus: TrStatus;
  trChoice: string; // langChoice of the last translation
  translation: string;
  trOutput: string;
  trModel: string;
  trSeconds: number;
  trNote: string;
}

export interface Job {
  kind: "read" | "translate";
  thenTranslate: boolean; // translate right after reading
  phase: "idle" | "running" | "stopping" | "finished";
  done: number;
  total: number;
  message: string;
  summary: string;
  stopped: boolean;
  unloadFailed: string;
  problems: string[]; // not_ready
  error: string; // engine error or abnormal exit
  skipped: { path: string; reason: string }[];
}

export interface State {
  items: Item[];
  job: Job;
}

export type EngineEvent =
  | { type: "skipped"; path: string; reason: string }
  | { type: "not_ready"; problems: string[] }
  | { type: "error"; message: string }
  | { type: "progress"; done: number; total: number; message: string }
  | { type: "start"; file: string; model: string; direction: string }
  | ({ type: "result" } & EngineResult)
  | { type: "translate_start"; file: string; model: string; lang: string; lang_how: string }
  | ({ type: "translate_result" } & TranslateResult)
  | { type: "done"; summary: string; stopped: boolean; unload_failed: string; total: number; ok: number }
  // sent by the Rust side when the engine process has exited
  | { type: "ended"; code: number | null; killed: boolean; stderr_tail: string; unload?: UnloadResult };

/** What the window did after it had to kill the engine (`local_ocr unload`). */
export interface UnloadResult {
  unloaded: string[];
  failed: string[];
  error: string;
}

export interface EngineResult {
  file: string;
  output: string;
  direction: string;
  model: string;
  loop_replaced: boolean;
  loop_reason: string;
  fallback_lang: string;
  seconds: number;
  status: "done" | "error" | "stopped";
  note: string;
  error: string;
  text: string;
  lang?: string;
  lang_how?: string;
}

export interface TranslateResult {
  file: string;
  lang: string;
  lang_how: string;
  translation: string;
  translation_output: string;
  translate_model: string;
  translate_seconds: number;
  translate_status: "done" | "check" | "skipped" | "error" | "stopped";
  translate_note: string;
}

/** Languages the engine knows (local_ocr/lang.py LANGS). */
export const LANG_LABEL: Record<string, string> = {
  en: "영어", ja: "일본어", zh: "중국어", fr: "프랑스어", pt: "포르투갈어", it: "이탈리아어", es: "스페인어", de: "독일어",
  el: "그리스어", ru: "러시아어", ar: "아랍어", th: "태국어", hi: "힌디어", und: "그 밖의 언어", ko: "한국어",
};

export function baseName(path: string): string {
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

const NO_TRANSLATION = {
  trStatus: "none" as TrStatus, trChoice: "auto", translation: "", trOutput: "", trModel: "", trSeconds: 0, trNote: "",
};

export function newItem(file: string): Item {
  return {
    file, name: baseName(file), status: "waiting", model: "", direction: "", seconds: 0, text: "", output: "",
    error: "", note: "", loopReason: "", fallbackLang: "", lang: "", langHow: "", langChoice: "auto", ...NO_TRANSLATION,
  };
}

export function idleJob(): Job {
  return { kind: "read", thenTranslate: false, phase: "idle", done: 0, total: 0, message: "", summary: "", stopped: false, unloadFailed: "", problems: [],
    error: "", skipped: [] };
}

/** Windows paths are the same file whatever the case; Linux paths (starting with /) are not. */
const fileKey = (f: string) => (f.startsWith("/") ? f : f.toLowerCase());

/** Add files (already expanded to images by the Rust side), keeping order and dropping duplicates. */
export function addFiles(state: State, files: string[]): State {
  const seen = new Set(state.items.map((i) => fileKey(i.file)));
  const items = [...state.items];
  for (const f of files) {
    const k = fileKey(f);
    if (!seen.has(k)) {
      seen.add(k);
      items.push(newItem(f));
    }
  }
  return { ...state, items };
}

/** Before a run: every row back to waiting, job running. */
export function startJob(state: State, thenTranslate = false): State {
  return {
    items: state.items.map((i) => ({ ...newItem(i.file) })),
    job: { ...idleJob(), thenTranslate, phase: "running", total: state.items.length, message: "엔진을 시작하는 중" },
  };
}

/** Before a translate-only run on `files` (already read): their old translation is cleared, the reading stays. */
export function startTranslate(state: State, files: string[]): State {
  return {
    items: state.items.map((i) => (files.includes(i.file)
      ? { ...i, ...NO_TRANSLATION, trStatus: "waiting", trChoice: i.langChoice } : i)),
    job: { ...idleJob(), kind: "translate", phase: "running", message: "번역을 시작하는 중" },
  };
}

export function chooseLanguage(state: State, file: string, choice: string): State {
  return { ...state, items: patch(state.items, file, (i) => ({ ...i, langChoice: choice })) };
}

export const isRead = (i: Item) => (i.status === "done" || i.status === "loop") && !!i.output;

/** Read, and not translated yet (or the user picked another language since). */
export function needsTranslation(i: Item): boolean {
  return isRead(i) && (["none", "error", "stopped"].includes(i.trStatus) || i.langChoice !== i.trChoice);
}

function patch(items: Item[], file: string, f: (i: Item) => Item): Item[] {
  return items.map((i) => (i.file === file ? f(i) : i));
}

/** The detected language, unless this one was given by hand. */
function detected(i: Item, ev: { lang: string; lang_how: string }) {
  return ev.lang && ev.lang_how !== "직접 지정" ? { lang: ev.lang, langHow: ev.lang_how } : { lang: i.lang, langHow: i.langHow };
}

export function applyEvent(state: State, ev: EngineEvent): State {
  const job = state.job;
  switch (ev.type) {
    case "skipped":
      // a listed image the engine could not use (deleted, moved): that row is an error, not "not read"
      return {
        items: patch(state.items, ev.path, (i) => ({ ...i, status: "error", error: ev.reason })),
        job: { ...job, skipped: [...job.skipped, { path: ev.path, reason: ev.reason }] },
      };
    case "not_ready":
      return { ...state, job: { ...job, problems: ev.problems } };
    case "error":
      return { ...state, job: { ...job, error: ev.message } };
    case "progress":
      return { ...state, job: { ...job, done: ev.done, total: ev.total, message: ev.message } };
    case "start":
      return {
        ...state,
        items: patch(state.items, ev.file, (i) => ({ ...i, status: "reading", model: ev.model, direction: ev.direction })),
      };
    case "result": {
      const status: Status = ev.status === "error" ? "error" : ev.status === "stopped" ? "stopped"
        : ev.loop_replaced ? "loop" : "done";
      return {
        ...state,
        items: patch(state.items, ev.file, (i) => ({
          ...i, status, model: ev.model, direction: ev.direction, seconds: ev.seconds, text: ev.text,
          output: ev.output, error: ev.error, note: ev.note, loopReason: ev.loop_reason, fallbackLang: ev.fallback_lang,
          lang: ev.lang ?? "", langHow: ev.lang_how ?? "",
          trStatus: job.thenTranslate && ev.status === "done" ? "waiting" : i.trStatus,
        })),
      };
    }
    case "translate_start":
      return {
        ...state,
        items: patch(state.items, ev.file, (i) => ({ ...i, trStatus: "translating", trModel: ev.model, ...detected(i, ev) })),
      };
    case "translate_result":
      return {
        ...state,
        items: patch(state.items, ev.file, (i) => ({
          ...i, trStatus: ev.translate_status, translation: ev.translation, trOutput: ev.translation_output,
          trModel: ev.translate_model, trSeconds: ev.translate_seconds, trNote: ev.translate_note,
          ...detected(i, ev),
        })),
      };
    case "done":
      return {
        ...state,
        job: { ...job, summary: ev.summary, stopped: ev.stopped, unloadFailed: ev.unload_failed },
      };
    case "ended": {
      // rows still waiting/reading when the engine is gone were not read
      const items = state.items.map((i) => ({
        ...i,
        status: i.status === "reading" || (i.status === "waiting" && job.kind === "read") ? "stopped" as Status : i.status,
        trStatus: i.trStatus === "waiting" || i.trStatus === "translating" ? "stopped" as TrStatus : i.trStatus,
      }));
      let error = job.error;
      const clean = job.summary !== "" || job.problems.length > 0 || error !== "";
      if (!clean) {
        error = ev.killed ? killedMessage(ev.unload) : `엔진이 비정상 종료했다 (코드 ${ev.code ?? "없음"}). ${ev.stderr_tail}`.trim();
      }
      return { items, job: { ...job, phase: "finished", error } };
    }
  }
}

function killedMessage(u?: UnloadResult): string {
  const head = "엔진이 중단에 응답하지 않아 강제로 끝냈다.";
  if (u && !u.error && u.failed.length === 0) {
    return `${head} ${u.unloaded.length ? `남은 모델을 내렸다: ${u.unloaded.join(", ")}` : "GPU 에 남은 모델은 없었다."}`;
  }
  const left = u?.failed.length ? u.failed.map((m) => `ollama stop ${m}`).join(", ") : "ollama ps 로 확인";
  return `${head} 모델이 GPU 에 남았을 수 있다: ${left}${u?.error ? ` (${u.error})` : ""}`;
}

export function requestStop(state: State): State {
  return state.job.phase === "running" ? { ...state, job: { ...state.job, phase: "stopping", message: "중단하는 중 (하던 일을 끊고 모델을 내리는 중)" } } : state;
}

/** 0..1 for the bar. */
export function fraction(job: Job): number {
  return job.total > 0 ? Math.min(1, job.done / job.total) : 0;
}

export const STATUS_LABEL: Record<Status, string> = {
  waiting: "대기", reading: "읽는 중", done: "완료", loop: "루프 대체", error: "오류", stopped: "읽지 않음",
};

/** A repetition loop the engine could not replace (no PP-OCRv5 model, or it failed): the engine's error says so first. */
export const statusLabel = (i: Item) =>
  (i.status === "error" && i.error.startsWith("루프, 대체 불가") ? "루프, 대체 불가" : STATUS_LABEL[i.status]);

const TR_LABEL: Record<TrStatus, string> = {
  none: "", waiting: "번역 대기", translating: "번역 중", done: "번역됨", check: "번역 확인 필요", skipped: "번역 안 함",
  error: "번역 오류", stopped: "번역 중단",
};

export function translationLabel(i: Item): string {
  return i.trStatus === "skipped" && i.lang === "ko" ? "한국어라 건너뜀" : TR_LABEL[i.trStatus];
}

/** The language in words, with how sure it is when that matters: '프랑스어', '영어 추정', '포르투갈어 직접 지정'. */
export function languageLabel(i: Item): string {
  if (i.langChoice !== "auto") return `${LANG_LABEL[i.langChoice] ?? i.langChoice} 직접 지정`;
  if (!i.lang || i.lang === "none") return "";
  const name = LANG_LABEL[i.lang] ?? i.lang;
  return i.langHow === "추정" ? `${name} 추정` : name;
}

/** Engine direction label -> Korean. 'horizontal(지정)' is a forced mode. */
export function directionLabel(d: string): string {
  if (!d) return "";
  const forced = d.endsWith("(지정)");
  const base = forced ? d.slice(0, -"(지정)".length) : d;
  const k = { horizontal: "가로", vertical: "세로", mixed: "섞임", unknown: "모름" }[base] ?? base;
  return forced ? `${k} (직접 지정)` : `${k} (자동 판별)`;
}

/** Vertical pages are shown in vertical writing by default: the models write one column per line, so vertical-rl
 * puts the columns back right-to-left. Mixed/unknown pages too (they were read as vertical). */
export function readsVertical(item: Item): boolean {
  return /^(vertical|mixed|unknown)/.test(item.direction);
}

export function shortModel(m: string): string {
  if (m.includes("PaddleOCR-VL")) return "PaddleOCR-VL 1.5";
  return m;
}

export function counts(items: Item[]): Record<Status, number> {
  const c: Record<Status, number> = { waiting: 0, reading: 0, done: 0, loop: 0, error: 0, stopped: 0 };
  for (const i of items) c[i.status]++;
  return c;
}
