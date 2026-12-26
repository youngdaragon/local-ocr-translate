import "./styles.css";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { open } from "@tauri-apps/plugin-dialog";
import {
  LANG_LABEL, STATUS_LABEL, addFiles, applyEvent, chooseLanguage, counts, directionLabel, fraction, idleJob, isRead,
  languageLabel, needsTranslation, readsVertical, requestStop, shortModel, startJob, startTranslate, statusLabel, translationLabel,
  type EngineEvent, type Item, type State, type Status,
} from "./state";
import { defaultOutDir, type CheckReport, type CheckRow, checkRows } from "./check";

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;

// ---- settings (kept in this webview's local storage, nothing leaves the PC) ----
type Prefs = { outDir: string; direction: string; ollamaUrl: string; ppocrDir: string; fallbackLang: string; theme: string;
  thenTranslate: boolean; translateFast: boolean };
const PREFS_KEY = "local-ocr-prefs";
const prefs: Prefs = {
  outDir: "", direction: "auto", ollamaUrl: "http://127.0.0.1:11434", ppocrDir: "", fallbackLang: "auto", theme: "",
  thenTranslate: false, translateFast: false,
  ...JSON.parse(localStorage.getItem(PREFS_KEY) || "{}"),
};
const savePrefs = () => localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
const engineSettings = () => ({
  out_dir: prefs.outDir, direction: prefs.direction, ollama_url: prefs.ollamaUrl, ppocr_dir: prefs.ppocrDir,
  fallback_lang: prefs.fallbackLang, translate: prefs.thenTranslate, translate_fast: prefs.translateFast,
});

let state: State = { items: [], job: idleJob() };
let selected = "";
let flowOverride: Record<string, boolean> = {}; // file -> vertical display chosen by the user
const images = new Map<string, string>(); // file -> data URL or "" (no preview) — previews only

// ---- theme ----
function applyTheme() {
  const dark = prefs.theme ? prefs.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $("theme").textContent = dark ? "☀" : "☾";
}
$("theme").addEventListener("click", () => {
  prefs.theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  savePrefs();
  applyTheme();
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);

// ---- toast ----
let toastTimer = 0;
function toast(msg: string) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => (t.hidden = true), 2600);
}

async function copy(text: string, what: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.append(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
  toast(`${what} 복사했습니다`);
}

// ---- inputs ----
async function addPaths(paths: string[]) {
  if (busy()) return toast("작업 중에는 목록을 바꿀 수 없습니다");
  const r = await invoke<{ files: string[]; skipped: { path: string; reason: string }[] }>("expand_paths", { paths });
  state = addFiles(state, r.files);
  if (!prefs.outDir && r.files.length) {
    prefs.outDir = defaultOutDir(r.files[0]);
    $<HTMLInputElement>("out-dir").value = prefs.outDir;
    savePrefs();
  }
  if (r.skipped.length) toast(`${r.skipped.length}개는 건너뜀: ${r.skipped[0].reason}`);
  else if (r.files.length) toast(`이미지 ${r.files.length}장을 넣었습니다`);
  render();
}

$("pick-files").addEventListener("click", async () => {
  const r = await open({ multiple: true, directory: false, filters: [{ name: "이미지", extensions: ["png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif"] }] });
  if (r) addPaths(Array.isArray(r) ? r : [r]);
});
$("pick-folder").addEventListener("click", async () => {
  const r = await open({ directory: true, multiple: true });
  if (r) addPaths(Array.isArray(r) ? r : [r]);
});
$("pick-out").addEventListener("click", async () => {
  const r = await open({ directory: true, multiple: false, defaultPath: prefs.outDir || undefined });
  if (typeof r === "string") setPref("outDir", r, "out-dir");
});
$("pick-ppocr").addEventListener("click", async () => {
  const r = await open({ directory: true, multiple: false });
  if (typeof r === "string") setPref("ppocrDir", r, "ppocr-dir", true);
});

function setPref(key: "outDir" | "ollamaUrl" | "ppocrDir", value: string, inputId: string, recheck = false) {
  prefs[key] = value;
  $<HTMLInputElement>(inputId).value = value;
  savePrefs();
  if (recheck) runCheck();
}
for (const [id, key, recheck] of [["out-dir", "outDir", false], ["ollama-url", "ollamaUrl", true], ["ppocr-dir", "ppocrDir", true]] as const) {
  const el = $<HTMLInputElement>(id);
  el.value = prefs[key];
  el.addEventListener("change", () => setPref(key, el.value.trim(), id, recheck));
}
const fl = $<HTMLSelectElement>("fallback-lang");
fl.value = prefs.fallbackLang;
fl.addEventListener("change", () => { prefs.fallbackLang = fl.value; savePrefs(); runCheck(); });

const DIR_HINT: Record<string, string> = {
  auto: "이미지마다 방향을 먼저 가릅니다. 세로·섞임은 PaddleOCR-VL, 가로는 qwen2.5vl 로 읽습니다.",
  horizontal: "모두 가로 글로 보고 qwen2.5vl 로 읽습니다.",
  vertical: "모두 세로 글로 보고 PaddleOCR-VL 로 읽습니다.",
};
for (const r of document.querySelectorAll<HTMLInputElement>("input[name=dir]")) {
  r.checked = r.value === prefs.direction;
  r.addEventListener("change", () => {
    if (!r.checked) return;
    prefs.direction = r.value;
    savePrefs();
    $("dir-hint").textContent = DIR_HINT[r.value];
    runCheck();
  });
}
$("dir-hint").textContent = DIR_HINT[prefs.direction] ?? "";

const thenTr = $<HTMLInputElement>("then-translate");
thenTr.checked = prefs.thenTranslate;
thenTr.addEventListener("change", () => { prefs.thenTranslate = thenTr.checked; savePrefs(); });
function showSpeed() {
  $("speed-hint").textContent = prefs.translateFast
    ? "모든 언어를 작은 gemma4:latest 로 빠르게 번역합니다. 뜻이 틀리는 곳이 더 많습니다."
    : "모든 언어를 번역 전용 Hy-MT3-30B 로 번역합니다. 크고 느립니다(메모리 약 20 GB).";
}
for (const r of document.querySelectorAll<HTMLInputElement>("input[name=speed]")) {
  r.checked = (r.value === "fast") === prefs.translateFast;
  r.addEventListener("change", () => {
    if (!r.checked) return;
    prefs.translateFast = r.value === "fast";
    savePrefs();
    showSpeed();
    runCheck();
  });
}
showSpeed();
$("r-lang").append(...["auto", ...Object.keys(LANG_LABEL)].map((code) => {
  const o = document.createElement("option");
  o.value = code;
  o.textContent = code === "auto" ? "자동" : LANG_LABEL[code];
  return o;
}));

// drag and drop: Tauri gives real paths
const drop = $("drop");
getCurrentWebview().onDragDropEvent((e) => {
  const p = e.payload;
  if (p.type === "enter" || p.type === "over") drop.classList.add("over");
  else drop.classList.remove("over");
  if (p.type === "drop" && p.paths.length) addPaths(p.paths);
});

// ---- readiness ----
let lastCheck: CheckReport | null = null;
let checkSeq = 0;
async function runCheck() {
  const seq = ++checkSeq;
  const pill = $("ready-pill");
  pill.className = "pill checking";
  pill.textContent = "점검 중";
  try {
    const rep = await invoke<CheckReport>("check", { settings: engineSettings() });
    if (seq !== checkSeq) return;
    lastCheck = rep;
  } catch (e) {
    if (seq !== checkSeq) return;
    lastCheck = null;
    renderCheckError(String(e));
    return;
  }
  renderCheck();
}

function renderCheckError(msg: string) {
  const pill = $("ready-pill");
  pill.className = "pill bad";
  pill.textContent = "엔진 오류";
  const list = $("check-list");
  list.replaceChildren(row("bad", "OCR 엔진", msg, []));
  $("check-problems").hidden = true;
}

function row(kind: CheckRow["kind"], title: string, detail: string, commands: { label: string; cmd: string }[], extra?: HTMLElement, fold = false) {
  const li = document.createElement("li");
  li.className = `check ${kind}`;
  const mark = document.createElement("span");
  mark.className = "check-mark";
  mark.textContent = { ok: "있음", bad: "없음", warn: "주의", off: "모름", opt: "선택" }[kind];
  const body = document.createElement("div");
  body.className = "check-body";
  const h = document.createElement("h3");
  h.textContent = title;
  const p = document.createElement("p");
  p.textContent = detail;
  body.append(h, p);
  let where: HTMLElement = body;
  if (fold && commands.length) {
    const d = document.createElement("details");
    const s = document.createElement("summary");
    s.textContent = "설치 명령 보기";
    d.append(s);
    body.append(d);
    where = d;
  }
  for (const c of commands) {
    const wrap = document.createElement("div");
    wrap.className = "cmd";
    const code = document.createElement("code");
    code.textContent = c.cmd;
    const b = document.createElement("button");
    b.className = "btn small";
    b.type = "button";
    b.textContent = "복사";
    b.addEventListener("click", () => copy(c.cmd, c.label));
    wrap.append(code, b);
    where.append(wrap);
  }
  if (extra) body.append(extra);
  li.append(mark, body);
  return li;
}

function renderCheck() {
  const rep = lastCheck;
  if (!rep) return;
  const pill = $("ready-pill");
  pill.className = `pill ${rep.ready ? "ok" : "bad"}`;
  pill.textContent = rep.ready ? "준비됨" : "준비 안 됨";
  $("check-lede").textContent = rep.ready
    ? "모두 준비됐습니다. 이미지를 넣고 읽기 시작을 누르세요."
    : "아래 항목을 먼저 갖춰야 읽을 수 있습니다. 설치 명령은 직접 실행하세요(이 앱은 아무것도 내려받지 않습니다).";
  $("check-list").replaceChildren(...checkRows(rep).map((r) => {
    let extra: HTMLElement | undefined;
    if (r.pickPpocr) {
      extra = document.createElement("button");
      extra.className = "btn small";
      extra.textContent = "다른 폴더 고르기";
      extra.addEventListener("click", () => $("pick-ppocr").click());
    }
    return row(r.kind, r.title, r.detail, r.commands, extra, r.fold);
  }));
  const pb = $("check-problems");
  pb.hidden = rep.problems.length === 0;
  const h = document.createElement("h3");
  h.textContent = "엔진이 알려 준 문제";
  const ul = document.createElement("ul");
  for (const x of rep.problems) {
    const li = document.createElement("li");
    li.textContent = x;
    ul.append(li);
  }
  pb.replaceChildren(h, ul);
}
$("recheck").addEventListener("click", runCheck);
$("ready-pill").addEventListener("click", () => { selected = ""; render(); runCheck(); });

// ---- run ----
const busy = () => state.job.phase === "running" || state.job.phase === "stopping";

$("start").addEventListener("click", async () => {
  if (busy()) return;
  if (!state.items.length) return toast("먼저 이미지나 폴더를 넣으세요");
  if (!prefs.outDir) return toast("결과를 저장할 폴더를 고르세요");
  state = startJob(state, prefs.thenTranslate);
  flowOverride = {};
  render();
  try {
    await invoke("start_job", { files: state.items.map((i) => i.file), settings: engineSettings() });
  } catch (e) {
    state = { ...state, job: { ...state.job, phase: "finished", error: String(e) } };
    render();
  }
});
async function translate(files: string[]) {
  if (busy() || !files.length) return;
  if (!prefs.outDir) return toast("결과를 저장할 폴더를 고르세요");
  const items = state.items.filter((i) => files.includes(i.file)).map((i) => ({ file: i.file, output: i.output, lang: i.langChoice }));
  state = startTranslate(state, files);
  render();
  try {
    await invoke("start_translate", { items, settings: engineSettings() });
  } catch (e) {
    state = applyEvent(state, { type: "error", message: String(e) });
    state = applyEvent(state, { type: "ended", code: null, killed: false, stderr_tail: "" });
    render();
  }
}
$("translate").addEventListener("click", () => translate(state.items.filter(needsTranslation).map((i) => i.file)));
$("stop").addEventListener("click", async () => {
  state = requestStop(state);
  render();
  await invoke("stop_job");
});
$("clear").addEventListener("click", () => {
  if (busy()) return;
  state = { items: [], job: idleJob() };
  selected = "";
  images.clear();
  render();
});
$("open-out").addEventListener("click", () => invoke("reveal", { path: prefs.outDir }).catch((e) => toast(String(e))));

listen<EngineEvent>("engine", (e) => {
  const before = state.job.phase;
  state = applyEvent(state, e.payload);
  if (e.payload.type === "result" && !selected) selected = e.payload.file;
  if (e.payload.type === "ended") {
    if (state.job.problems.length) { selected = ""; runCheck(); }
    if (before !== "finished") finishedToast();
  }
  render();
});
listen("closing", () => ($("closing").hidden = false));
listen<string[]>("open-paths", (e) => addPaths(e.payload)); // the app was started again with files

function trCounts() {
  const n = new Map<string, number>();
  for (const i of state.items) if (i.trStatus !== "none") n.set(translationLabel(i), (n.get(translationLabel(i)) ?? 0) + 1);
  return [...n].map(([k, v]) => `${k} ${v}`).join("   ");
}

function finishedToast() {
  const c = counts(state.items);
  if (state.job.error) toast("끝나지 못했습니다: 아래 내용을 확인하세요");
  else if (state.job.problems.length) toast("준비가 안 돼 시작하지 않았습니다");
  else if (state.job.kind === "translate") toast(`번역 ${state.job.stopped ? "중단" : "끝"}: ${trCounts()}`);
  else toast(`${state.job.stopped ? "중단" : "끝"}: 완료 ${c.done + c.loop}, 오류 ${c.error}`);
}

// ---- render ----
const MARK: Record<Status, string> = { waiting: "대", reading: "읽", done: "완", loop: "바", error: "오", stopped: "멈" };

function render() {
  const job = state.job;
  const running = busy();
  $<HTMLButtonElement>("start").disabled = running;
  $<HTMLButtonElement>("stop").disabled = job.phase !== "running";
  const todo = state.items.filter(needsTranslation).length;
  $<HTMLButtonElement>("translate").disabled = running || !todo;
  $("translate").textContent = todo ? `읽은 글 번역 (${todo})` : "읽은 글 번역";
  $("stop").textContent = job.phase === "stopping" ? "중단하는 중" : "중단";
  for (const id of ["pick-files", "pick-folder", "pick-out", "clear"]) $<HTMLButtonElement>(id).disabled = running;
  $<HTMLButtonElement>("open-out").disabled = !prefs.outDir;
  document.body.classList.toggle("is-running", running);

  const pct = Math.round(fraction(job) * 100);
  const bar = $("progress");
  bar.setAttribute("aria-valuenow", String(pct));
  (bar.firstElementChild as HTMLElement).style.width = `${pct}%`;
  bar.classList.toggle("indeterminate", running && job.done === 0);
  let msg = job.phase === "idle"
    ? (state.items.length ? `이미지 ${state.items.length}장. 읽기 시작을 누르세요` : "이미지를 넣으면 여기에 쌓입니다")
    : job.message;
  if (job.phase === "finished") {
    msg = job.error || (job.problems.length ? "준비가 안 돼 시작하지 않았습니다 (점검 화면 참고)" : `${job.stopped ? "중단했습니다" : "끝났습니다"}${job.unloadFailed ? `. 모델을 내리지 못했습니다: ollama stop ${job.unloadFailed}` : ""}`);
  }
  const pt = $("progress-text");
  pt.textContent = msg;
  pt.classList.toggle("err", !!job.error || !!job.unloadFailed);
  const c = counts(state.items);
  $("counts").textContent = state.items.length
    ? (["done", "loop", "error", "reading", "waiting", "stopped"] as Status[]).filter((s) => c[s]).map((s) => `${STATUS_LABEL[s]} ${c[s]}`).join("   ")
      + (trCounts() ? `\n${trCounts()}` : "")
    : "";

  const list = $("list");
  list.replaceChildren(...state.items.map(renderRow));
  if (!state.items.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "아직 넣은 이미지가 없습니다";
    list.append(li);
  }
  renderStage();
}

function renderRow(i: Item) {
  const li = document.createElement("li");
  const b = document.createElement("button");
  b.type = "button";
  b.className = `row s-${i.status}${i.file === selected ? " sel" : ""}`;
  b.setAttribute("aria-current", String(i.file === selected));
  const mark = document.createElement("span");
  mark.className = "seal";
  mark.textContent = MARK[i.status];
  mark.setAttribute("aria-hidden", "true");
  const name = document.createElement("span");
  name.className = "row-name";
  name.textContent = i.name;
  name.title = i.file;
  const sub = document.createElement("span");
  sub.className = "row-sub";
  sub.textContent = [statusLabel(i), translationLabel(i), languageLabel(i), i.model ? shortModel(i.model) : "", i.seconds ? `${i.seconds.toFixed(1)}초` : ""].filter(Boolean).join(", ");
  b.append(mark, name, sub);
  b.addEventListener("click", () => { selected = i.file; render(); });
  li.append(b);
  return li;
}

async function renderStage() {
  const item = state.items.find((i) => i.file === selected);
  $("check-view").hidden = !!item;
  $("reader").hidden = !item;
  if (!item) return;
  $("r-name").textContent = item.name;
  const meta = [
    statusLabel(item),
    item.model ? `모델 ${shortModel(item.model)}` : "",
    item.direction ? `방향 ${directionLabel(item.direction)}` : "",
    item.seconds ? `${item.seconds.toFixed(1)}초` : "",
  ].filter(Boolean);
  $("r-meta").textContent = meta.join("   ");
  const note = $("r-note");
  const noteText = item.error || item.note;
  note.hidden = !noteText;
  note.textContent = noteText;
  note.className = `r-note ${item.error ? "err" : item.status === "loop" ? "loop" : ""}`;
  const text = $("r-text");
  const vertical = flowOverride[item.file] ?? readsVertical(item);
  text.classList.toggle("vertical", vertical);
  text.textContent = item.text || (item.status === "reading" ? "읽는 중입니다…" : item.status === "waiting" ? "아직 읽지 않았습니다"
    : item.status === "stopped" ? "중단해서 읽지 않았습니다" : item.error ? "" : "읽은 글이 없습니다");
  text.classList.toggle("placeholder", !item.text);
  renderTranslation(item);
  $("r-flow").textContent = vertical ? "가로로 보기" : "세로로 보기";
  $<HTMLButtonElement>("r-copy").disabled = !item.text;
  $<HTMLButtonElement>("r-reveal").disabled = !item.output;

  const img = $<HTMLImageElement>("r-img");
  const cap = $("r-img-note");
  if (!images.has(item.file)) {
    images.set(item.file, "");
    try {
      images.set(item.file, await invoke<string>("read_image", { path: item.file }));
    } catch (e) {
      cap.textContent = String(e);
    }
  }
  if (selected !== item.file) return;
  const src = images.get(item.file) || "";
  img.hidden = !src;
  if (src && img.src !== src) img.src = src;
  img.alt = item.name;
  if (src) cap.textContent = "";
}

function renderTranslation(item: Item) {
  const lang = $<HTMLSelectElement>("r-lang");
  lang.options[0].textContent = `자동${languageLabel({ ...item, langChoice: "auto" }) ? `: ${languageLabel({ ...item, langChoice: "auto" })}` : ""}`;
  lang.value = item.langChoice;
  lang.disabled = busy() || !isRead(item);
  $("t-meta").textContent = [translationLabel(item), item.trModel, item.trSeconds ? `${item.trSeconds.toFixed(1)}초` : ""].filter(Boolean).join("   ");
  const note = $("t-note");
  note.hidden = !item.trNote;
  note.textContent = item.trNote;
  note.className = `r-note ${item.trStatus === "error" ? "err" : item.trStatus === "check" ? "loop" : ""}`;
  const t = $("t-text");
  t.textContent = item.translation || {
    none: isRead(item) ? "아직 번역하지 않았습니다" : "읽은 뒤에 번역할 수 있습니다", waiting: "번역을 기다리는 중입니다",
    translating: "번역하는 중입니다…", stopped: "중단해서 번역하지 않았습니다", skipped: "번역하지 않았습니다", error: "", done: "", check: "",
  }[item.trStatus];
  t.classList.toggle("placeholder", !item.translation);
  const run = $<HTMLButtonElement>("t-run");
  run.disabled = busy() || !isRead(item);
  run.textContent = item.trStatus === "none" ? "이 글 번역" : "다시 번역";
  $<HTMLButtonElement>("t-copy").disabled = !item.translation;
}
$("r-lang").addEventListener("change", () => {
  state = chooseLanguage(state, selected, $<HTMLSelectElement>("r-lang").value);
  render();
});
$("t-run").addEventListener("click", () => translate([selected]));
$("t-copy").addEventListener("click", () => {
  const item = state.items.find((i) => i.file === selected);
  if (item?.translation) copy(item.translation, "번역을");
});

$("r-flow").addEventListener("click", () => {
  const item = state.items.find((i) => i.file === selected);
  if (!item) return;
  flowOverride[item.file] = !(flowOverride[item.file] ?? readsVertical(item));
  renderStage();
});
$("r-copy").addEventListener("click", () => {
  const item = state.items.find((i) => i.file === selected);
  if (item?.text) copy(item.text, "원문을");
});
$("r-reveal").addEventListener("click", () => {
  const item = state.items.find((i) => i.file === selected);
  if (item?.output) invoke("reveal", { path: item.output }).catch((e) => toast(String(e)));
});
$("r-back").addEventListener("click", () => { selected = ""; render(); });

// keyboard: up/down through the list
document.addEventListener("keydown", (e) => {
  if (!(e.key === "ArrowDown" || e.key === "ArrowUp") || !state.items.length) return;
  if ((e.target as HTMLElement).closest("input, select, textarea, pre")) return;
  const idx = state.items.findIndex((i) => i.file === selected);
  const next = Math.max(0, Math.min(state.items.length - 1, idx + (e.key === "ArrowDown" ? 1 : -1)));
  selected = state.items[next].file;
  e.preventDefault();
  render();
});

applyTheme();
render();
runCheck();
invoke<string[]>("initial_paths").then((p) => { if (p.length) addPaths(p); });
