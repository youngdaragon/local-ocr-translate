// Entry point of the window: connects the page's controls and the engine's events to the state.
import "./styles.css";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { open } from "@tauri-apps/plugin-dialog";
import { defaultOutDir } from "./check";
import { runCheck } from "./check-view";
import { $, copy, toast } from "./dom";
import { engineSettings, prefs, savePrefs } from "./prefs";
import {
  LANG_LABEL, addFiles, applyEvent, chooseLanguage, counts, idleJob, needsTranslation, readsVertical, requestStop, startJob,
  startTranslate, type EngineEvent,
} from "./state";
import { busy, ui } from "./ui";
import { render, renderStage, trCounts } from "./view";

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

// ---- inputs ----
async function addPaths(paths: string[]) {
  if (busy()) return toast("작업 중에는 목록을 바꿀 수 없습니다");
  const r = await invoke<{ files: string[]; skipped: { path: string; reason: string }[] }>("expand_paths", { paths });
  ui.state = addFiles(ui.state, r.files);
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

$("recheck").addEventListener("click", runCheck);
$("ready-pill").addEventListener("click", () => { ui.selected = ""; render(); runCheck(); });

// ---- run ----
$("start").addEventListener("click", async () => {
  if (busy()) return;
  if (!ui.state.items.length) return toast("먼저 이미지나 폴더를 넣으세요");
  if (!prefs.outDir) return toast("결과를 저장할 폴더를 고르세요");
  ui.state = startJob(ui.state, prefs.thenTranslate);
  ui.flowOverride = {};
  render();
  try {
    await invoke("start_job", { files: ui.state.items.map((i) => i.file), settings: engineSettings() });
  } catch (e) {
    ui.state = { ...ui.state, job: { ...ui.state.job, phase: "finished", error: String(e) } };
    render();
  }
});
async function translate(files: string[]) {
  if (busy() || !files.length) return;
  if (!prefs.outDir) return toast("결과를 저장할 폴더를 고르세요");
  const items = ui.state.items.filter((i) => files.includes(i.file)).map((i) => ({ file: i.file, output: i.output, lang: i.langChoice }));
  ui.state = startTranslate(ui.state, files);
  render();
  try {
    await invoke("start_translate", { items, settings: engineSettings() });
  } catch (e) {
    ui.state = applyEvent(ui.state, { type: "error", message: String(e) });
    ui.state = applyEvent(ui.state, { type: "ended", code: null, killed: false, stderr_tail: "" });
    render();
  }
}
$("translate").addEventListener("click", () => translate(ui.state.items.filter(needsTranslation).map((i) => i.file)));
$("stop").addEventListener("click", async () => {
  ui.state = requestStop(ui.state);
  render();
  await invoke("stop_job");
});
$("clear").addEventListener("click", () => {
  if (busy()) return;
  ui.state = { items: [], job: idleJob() };
  ui.selected = "";
  ui.images.clear();
  render();
});
$("open-out").addEventListener("click", () => invoke("reveal", { path: prefs.outDir }).catch((e) => toast(String(e))));

listen<EngineEvent>("engine", (e) => {
  const before = ui.state.job.phase;
  ui.state = applyEvent(ui.state, e.payload);
  if (e.payload.type === "result" && !ui.selected) ui.selected = e.payload.file;
  if (e.payload.type === "ended") {
    if (ui.state.job.problems.length) { ui.selected = ""; runCheck(); }
    if (before !== "finished") finishedToast();
  }
  render();
});
listen("closing", () => ($("closing").hidden = false));
listen<string[]>("open-paths", (e) => addPaths(e.payload)); // the app was started again with files

function finishedToast() {
  const c = counts(ui.state.items);
  if (ui.state.job.error) toast("끝나지 못했습니다: 아래 내용을 확인하세요");
  else if (ui.state.job.problems.length) toast("준비가 안 돼 시작하지 않았습니다");
  else if (ui.state.job.kind === "translate") toast(`번역 ${ui.state.job.stopped ? "중단" : "끝"}: ${trCounts()}`);
  else toast(`${ui.state.job.stopped ? "중단" : "끝"}: 완료 ${c.done + c.loop}, 오류 ${c.error}`);
}

$("r-lang").addEventListener("change", () => {
  ui.state = chooseLanguage(ui.state, ui.selected, $<HTMLSelectElement>("r-lang").value);
  render();
});
$("t-run").addEventListener("click", () => translate([ui.selected]));
$("t-copy").addEventListener("click", () => {
  const item = ui.state.items.find((i) => i.file === ui.selected);
  if (item?.translation) copy(item.translation, "번역을");
});

$("r-flow").addEventListener("click", () => {
  const item = ui.state.items.find((i) => i.file === ui.selected);
  if (!item) return;
  ui.flowOverride[item.file] = !(ui.flowOverride[item.file] ?? readsVertical(item));
  renderStage();
});
$("r-copy").addEventListener("click", () => {
  const item = ui.state.items.find((i) => i.file === ui.selected);
  if (item?.text) copy(item.text, "원문을");
});
$("r-reveal").addEventListener("click", () => {
  const item = ui.state.items.find((i) => i.file === ui.selected);
  if (item?.output) invoke("reveal", { path: item.output }).catch((e) => toast(String(e)));
});
$("r-back").addEventListener("click", () => { ui.selected = ""; render(); });

// keyboard: up/down through the list
document.addEventListener("keydown", (e) => {
  if (!(e.key === "ArrowDown" || e.key === "ArrowUp") || !ui.state.items.length) return;
  if ((e.target as HTMLElement).closest("input, select, textarea, pre")) return;
  const idx = ui.state.items.findIndex((i) => i.file === ui.selected);
  const next = Math.max(0, Math.min(ui.state.items.length - 1, idx + (e.key === "ArrowDown" ? 1 : -1)));
  ui.selected = ui.state.items[next].file;
  e.preventDefault();
  render();
});

applyTheme();
render();
runCheck();
invoke<string[]>("initial_paths").then((p) => { if (p.length) addPaths(p); });
