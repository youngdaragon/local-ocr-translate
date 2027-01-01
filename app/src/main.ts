// Entry point of the window: connects the page's controls and the engine's events to the state.
import "./styles.css";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { open } from "@tauri-apps/plugin-dialog";
import { defaultOutDir } from "./check";
import { onChecked, runCheck } from "./check-view";
import { $, copy, toast } from "./dom";
import { initModels } from "./model-view";
import { directionHint, speedHint } from "./models";
import { engineSettings, prefs, savePrefs } from "./prefs";
import { chooseTranslate, translateChoices, translateSettings, type TranslateMode } from "./screen";
import {
  LANG_LABEL, addFiles, applyEvent, chooseLanguage, counts, idleJob, needsTranslation, readsVertical, requestStop, startJob,
  startTranslate, type EngineEvent,
} from "./state";
import { busy, ui } from "./ui";
import { initZoom } from "./zoom-view";
import { clearPictures, pictureBroken, render, renderStage, startReason, trCounts } from "./view";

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

// ---- side sheet: readiness, models, settings ----
type Tab = "check" | "models" | "settings";
let sheetOpener: HTMLElement | null = null;
const BEHIND = [".top", ".work", ".status"];
function openSheet(tab: Tab, opener?: HTMLElement) {
  if ($("sheet").hidden) sheetOpener = opener ?? document.activeElement as HTMLElement | null;
  for (const s of BEHIND) document.querySelector(s)?.toggleAttribute("inert", true); // keyboard stays in the sheet
  $("sheet").hidden = false;
  $("scrim").hidden = false;
  for (const t of ["check", "models", "settings"] as Tab[]) {
    $(`tab-${t}`).setAttribute("aria-selected", String(t === tab));
    $(`panel-${t}`).hidden = t !== tab;
  }
  $(`tab-${tab}`).focus();
}
function closeSheet() {
  for (const s of BEHIND) document.querySelector(s)?.toggleAttribute("inert", false);
  $("sheet").hidden = true;
  $("scrim").hidden = true;
  sheetOpener?.focus();
}
const TABS: Tab[] = ["check", "models", "settings"];
for (const t of TABS) {
  $(`tab-${t}`).addEventListener("click", () => openSheet(t));
  $(`tab-${t}`).addEventListener("keydown", (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    openSheet(TABS[(TABS.indexOf(t) + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length]);
  });
}
$("sheet-close").addEventListener("click", closeSheet);
$("scrim").addEventListener("click", closeSheet);
$("open-settings").addEventListener("click", () => openSheet("models"));
$("ready-pill").addEventListener("click", () => { openSheet("check"); runCheck(); });
$("setup-more").addEventListener("click", () => openSheet("check"));
$("setup-recheck").addEventListener("click", runCheck);
$("recheck").addEventListener("click", runCheck);
$("out-link").addEventListener("click", () => {
  if (prefs.outDir) invoke("reveal", { path: prefs.outDir }).catch((e) => toast(String(e)));
  else openSheet("settings");
});

// ---- translation menu ----
function drawTranslate() {
  const choices = translateChoices(prefs, null);
  $("tr-current").textContent = choices.find((c) => c.value === prefs.translate)!.title.replace("번역 ", "");
  $("tr-choices").replaceChildren(...choices.map((c) => {
    const label = document.createElement("label");
    label.className = "choice";
    const input = document.createElement("input");
    input.type = "radio";
    input.name = "translate";
    input.value = c.value;
    input.checked = c.value === prefs.translate;
    input.addEventListener("change", () => {
      Object.assign(prefs, chooseTranslate(prefs, c.value as TranslateMode));
      savePrefs();
      drawTranslate();
      document.querySelector<HTMLInputElement>("#tr-choices input:checked")?.focus(); // redrawn: keep the keyboard place
      render();
      runCheck();
    });
    const dot = document.createElement("i");
    dot.setAttribute("aria-hidden", "true");
    const text = document.createElement("span");
    const b = document.createElement("b");
    b.textContent = c.title;
    const small = document.createElement("small");
    small.textContent = c.detail;
    text.append(b, small);
    label.append(input, dot, text);
    return label;
  }));
  $("speed-hint").textContent = prefs.translate === "off"
    ? `'이 장 번역'과 '남은 장 번역'은 ${prefs.lastSpeed === "fast" ? "빠르게" : "정확하게"} 번역합니다.`
    : speedHint(translateSettings(prefs.translate, prefs.lastSpeed).translate_fast, prefs);
}
function toggleMenu(show = $("tr-menu").hidden) {
  $("tr-menu").hidden = !show;
  $("tr-button").setAttribute("aria-expanded", String(show));
  if (show) document.querySelector<HTMLInputElement>("#tr-choices input:checked")?.focus();
}
$("tr-button").addEventListener("click", () => toggleMenu());
$("tr-models").addEventListener("click", () => { toggleMenu(false); openSheet("models", $("tr-button")); });
document.addEventListener("click", (e) => {
  if (!$("tr-menu").hidden && !(e.target as HTMLElement).closest(".menu-wrap")) toggleMenu(false);
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (!$("tr-menu").hidden) { toggleMenu(false); $("tr-button").focus(); } else if (!$("sheet").hidden) closeSheet();
});

// ---- inputs ----
async function addPaths(paths: string[]) {
  if (busy()) return toast("작업 중에는 목록을 바꿀 수 없습니다");
  const r = await invoke<{ files: string[]; skipped: { path: string; reason: string }[] }>("expand_paths", { paths });
  ui.state = addFiles(ui.state, r.files);
  if (!prefs.outDir && r.files.length) {
    prefs.outDir = defaultOutDir(r.files[0]);
    $<HTMLInputElement>("out-dir").value = prefs.outDir;
    savePrefs();
    runCheck(); // the check also looks at the save folder
  }
  if (r.skipped.length) toast(`${r.skipped.length}개는 건너뜀: ${r.skipped[0].reason}`);
  else if (r.files.length) toast(`이미지 ${r.files.length}장을 넣었습니다`);
  render();
}

async function pickFiles() {
  const r = await open({ multiple: true, directory: false, filters: [{ name: "이미지", extensions: ["png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif"] }] });
  if (r) addPaths(Array.isArray(r) ? r : [r]);
}
async function pickFolder() {
  const r = await open({ directory: true, multiple: true });
  if (r) addPaths(Array.isArray(r) ? r : [r]);
}
$("pick-files").addEventListener("click", pickFiles);
$("drop-files").addEventListener("click", pickFiles);
$("pick-folder").addEventListener("click", pickFolder);
$("drop-folder").addEventListener("click", pickFolder);
$("pick-out").addEventListener("click", async () => {
  const r = await open({ directory: true, multiple: false, defaultPath: prefs.outDir || undefined });
  if (typeof r === "string") setPref("outDir", r, "out-dir", true);
});
$("pick-ppocr").addEventListener("click", async () => {
  const r = await open({ directory: true, multiple: false });
  if (typeof r === "string") setPref("ppocrDir", r, "ppocr-dir", true);
});

function setPref(key: "outDir" | "ollamaUrl" | "ppocrDir", value: string, inputId: string, recheck = false) {
  prefs[key] = value;
  $<HTMLInputElement>(inputId).value = value;
  savePrefs();
  render();
  if (recheck) runCheck();
}
for (const [id, key, recheck] of [["out-dir", "outDir", true], ["ollama-url", "ollamaUrl", true], ["ppocr-dir", "ppocrDir", true]] as const) {
  const el = $<HTMLInputElement>(id);
  el.value = prefs[key];
  el.addEventListener("change", () => setPref(key, el.value.trim(), id, recheck));
}
const fl = $<HTMLSelectElement>("fallback-lang");
fl.value = prefs.fallbackLang;
fl.addEventListener("change", () => { prefs.fallbackLang = fl.value; savePrefs(); runCheck(); });

function showHints() {
  const hint = directionHint(prefs.direction, prefs);
  $("direction").title = hint;
  $("dir-hint").textContent = `글 방향: ${hint}`;
  drawTranslate();
}
for (const r of document.querySelectorAll<HTMLInputElement>("input[name=dir]")) {
  r.checked = r.value === prefs.direction;
  r.addEventListener("change", () => {
    if (!r.checked) return;
    prefs.direction = r.value;
    savePrefs();
    showHints();
    runCheck();
  });
}
for (const r of document.querySelectorAll<HTMLInputElement>("input[name=tview]")) {
  r.checked = r.value === ui.textView;
  r.addEventListener("change", () => {
    if (!r.checked) return;
    ui.textView = r.value as typeof ui.textView;
    renderStage();
  });
}
showHints();
initModels(() => { showHints(); runCheck(); });
$("r-lang").append(...["auto", ...Object.keys(LANG_LABEL)].map((code) => {
  const o = document.createElement("option");
  o.value = code;
  o.textContent = code === "auto" ? "자동" : LANG_LABEL[code];
  return o;
}));

// drag and drop: Tauri gives real paths
getCurrentWebview().onDragDropEvent((e) => {
  const p = e.payload;
  document.body.classList.toggle("over", p.type === "enter" || p.type === "over");
  if (p.type === "drop" && p.paths.length) addPaths(p.paths);
});

// ---- run ----
$("start").addEventListener("click", async () => {
  const why = startReason();
  if (why) return toast(why);
  if (!prefs.outDir) { openSheet("settings"); return toast("결과를 저장할 폴더를 고르세요"); }
  ui.state = startJob(ui.state, prefs.translate !== "off");
  ui.flowOverride = {};
  ui.follow = true;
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
  if (!prefs.outDir) { openSheet("settings"); return toast("결과를 저장할 폴더를 고르세요"); }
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
  clearPictures();
  render();
});
$("open-out").addEventListener("click", () => invoke("reveal", { path: prefs.outDir }).catch((e) => toast(String(e))));
$("progress-text").addEventListener("click", () => {
  if (!$("status").classList.contains("err")) return;
  ui.expanded = !ui.expanded;
  render();
});

listen<EngineEvent>("engine", (e) => {
  const before = ui.state.job.phase;
  const shown = ui.selected;
  ui.state = applyEvent(ui.state, e.payload);
  if (ui.follow && (e.payload.type === "start" || e.payload.type === "translate_start")) ui.selected = e.payload.file;
  if (e.payload.type === "ended") {
    if (ui.state.job.problems.length) { openSheet("check"); runCheck(); }
    if (before !== "finished") finishedToast();
  }
  render();
  if (ui.follow && ui.selected !== shown) document.querySelector<HTMLElement>("#list [aria-current=true]")?.scrollIntoView({ block: "nearest" });
});
listen("closing", () => ($("closing").hidden = false));
listen<string[]>("open-paths", (e) => addPaths(e.payload)); // the app was started again with files

function finishedToast() {
  const c = counts(ui.state.items);
  if (ui.state.job.error) toast("끝나지 못했습니다: 아래 상태줄을 눌러 내용을 확인하세요");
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

// keyboard: up/down through the list
document.addEventListener("keydown", (e) => {
  if (!(e.key === "ArrowDown" || e.key === "ArrowUp") || !ui.state.items.length || !$("sheet").hidden) return;
  if ((e.target as HTMLElement).closest("input, select, textarea, .text-body, .menu")) return;
  const idx = ui.state.items.findIndex((i) => i.file === ui.selected);
  const next = Math.max(0, Math.min(ui.state.items.length - 1, idx + (e.key === "ArrowDown" ? 1 : -1)));
  ui.selected = ui.state.items[next].file;
  ui.follow = false;
  e.preventDefault();
  const inList = $("list").contains(document.activeElement);
  render();
  const cur = document.querySelector<HTMLElement>("#list [aria-current=true]");
  cur?.scrollIntoView({ block: "nearest" });
  if (inList) cur?.focus(); // Enter then opens the page moved to, not the one before
});

onChecked(render);
initZoom();
$("r-img").addEventListener("error", pictureBroken);
applyTheme();
render();
runCheck();
invoke<string[]>("initial_paths").then((p) => { if (p.length) addPaths(p); });
