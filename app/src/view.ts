// Draws the window from ui: the list of pages, the picture area (setup, drop area or one page), the text with its
// translation, the start button and the status line.
import { invoke } from "@tauri-apps/api/core";
import { renderSetup } from "./check-view";
import { $ } from "./dom";
import { prefs } from "./prefs";
import { modelName, pairParagraphs, stageMode, startBlock } from "./screen";
import {
  STATUS_LABEL, counts, directionLabel, fraction, isRead, languageLabel, needsTranslation, readsVertical, statusLabel,
  translationLabel, type Item, type Status,
} from "./state";
import { busy, ui } from "./ui";
import { applyZoom, forgetZoom, zoomForPage } from "./zoom-view";

export function trCounts() {
  const n = new Map<string, number>();
  for (const i of ui.state.items) if (i.trStatus !== "none") n.set(translationLabel(i), (n.get(translationLabel(i)) ?? 0) + 1);
  return [...n].map(([k, v]) => `${k} ${v}`).join(", ");
}

const baseName = (p: string) => p.split(/[\\/]/).pop() || p;

/** Why the start button is off, or "". */
export function startReason() {
  return startBlock({ ready: ui.ready, items: ui.state.items.length, busy: busy(), missing: ui.missing });
}

export function render() {
  const job = ui.state.job;
  const running = busy();
  if (ui.state.items.length && !ui.state.items.some((i) => i.file === ui.selected)) ui.selected = ui.state.items[0].file;
  if (!ui.state.items.length) ui.selected = "";

  const why = startReason();
  const start = $<HTMLButtonElement>("start");
  start.disabled = !!why;
  start.title = why;
  const stop = $<HTMLButtonElement>("stop");
  stop.hidden = !running;
  stop.disabled = job.phase !== "running";
  stop.textContent = job.phase === "stopping" ? "중단하는 중" : "중단";
  const todo = ui.state.items.filter(needsTranslation).length;
  const tr = $<HTMLButtonElement>("translate");
  tr.hidden = running || !todo;
  tr.textContent = `남은 ${todo}장 번역`;
  for (const id of ["pick-files", "pick-folder", "drop-files", "drop-folder", "pick-out"]) $<HTMLButtonElement>(id).disabled = running;
  $<HTMLButtonElement>("clear").disabled = running || !ui.state.items.length;
  $<HTMLButtonElement>("open-out").disabled = !prefs.outDir;
  const out = $("out-link");
  out.textContent = prefs.outDir ? `저장: ${baseName(prefs.outDir)}` : "저장 폴더 정하기";
  out.title = prefs.outDir ? `${prefs.outDir} 열기` : "";
  document.body.classList.toggle("is-running", running);

  renderStatus(why);
  renderList();
  renderStage();
}

function renderStatus(why: string) {
  const job = ui.state.job;
  const running = busy();
  const pct = Math.round(fraction(job) * 100);
  const bar = $("progress");
  bar.setAttribute("aria-valuenow", String(pct));
  (bar.firstElementChild as HTMLElement).style.width = `${pct}%`;
  bar.classList.toggle("indeterminate", running && job.done === 0);
  const c = counts(ui.state.items);
  let msg: string;
  let err = false;
  if (job.phase === "idle") {
    msg = why && ui.state.items.length ? why
      : ui.state.items.length ? `${ui.state.items.length}장을 넣었습니다. ${prefs.translate === "off" ? "읽기 시작을 누르세요." : `읽기 시작을 누르면 읽은 뒤 ${prefs.translate === "fast" ? "빠르게" : "정확하게"} 번역합니다.`}`
        : why;
  } else if (job.phase === "finished") {
    err = !!job.error || !!job.unloadFailed || job.problems.length > 0;
    msg = job.error || (job.problems.length ? `준비가 안 돼 시작하지 않았습니다: ${why && ui.state.items.length ? why : job.problems.join(", ")}`
      : `${job.stopped ? "중단했습니다" : "끝났습니다"}: ${summary(c)}${trCounts() ? `. ${trCounts()}` : ""}${job.unloadFailed ? `. 모델을 내리지 못했습니다: ollama stop ${job.unloadFailed}` : ""}`);
    if (why && ui.state.items.length && !job.problems.length) msg = `${msg}. ${why}`; // changed since: why it cannot start again
  } else {
    msg = job.message;
  }
  const m = $("progress-text");
  m.textContent = msg;
  m.title = err ? "눌러서 전체 내용 보기" : msg;
  m.className = `msg${err ? " err" : ""}${!running && why ? " blocked" : ""}`;
  const status = $("status");
  status.classList.toggle("err", err);
  if (!err) ui.expanded = false;
  status.classList.toggle("expanded", err && ui.expanded);
  m.setAttribute("aria-expanded", String(err && ui.expanded));
  $("counts").textContent = ui.state.items.length ? `${ui.state.items.length}장${c.done + c.loop ? ` · 완료 ${c.done + c.loop}` : ""}${c.error ? ` · 오류 ${c.error}` : ""}` : "";
}

function summary(c: Record<Status, number>) {
  return (["done", "loop", "error", "stopped"] as Status[]).filter((s) => c[s]).map((s) => `${STATUS_LABEL[s]} ${c[s]}`).join(", ") || "읽은 장 없음";
}

// ---- list ----
const TAG: Record<Status, string> = { waiting: "", reading: "reading", done: "done", loop: "loop", error: "error", stopped: "" };

function renderList() {
  const list = $("list");
  if (!ui.state.items.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "넣은 이미지가 여기에 쌓입니다";
    list.replaceChildren(li);
    observer?.disconnect();
    return;
  }
  const focused = list.contains(document.activeElement) ? (document.activeElement as HTMLElement).title : "";
  list.replaceChildren(...ui.state.items.map(renderRow));
  if (focused) [...list.querySelectorAll<HTMLElement>(".thumb")].find((b) => b.title === focused)?.focus({ preventScroll: true }); // keep the keyboard place
  observeThumbs(list);
}

function renderRow(i: Item) {
  const li = document.createElement("li");
  const b = document.createElement("button");
  b.type = "button";
  b.className = `thumb s-${i.status}`;
  b.setAttribute("aria-current", String(i.file === ui.selected));
  b.title = i.file;
  const pic = document.createElement("span");
  pic.className = "pic";
  pic.dataset.file = i.file;
  const img = document.createElement("img");
  img.alt = "";
  const src = ui.thumbs.get(i.file);
  if (src) img.src = src;
  else img.hidden = true;
  pic.append(img);
  const cap = document.createElement("span");
  cap.className = "cap";
  const name = document.createElement("span");
  name.className = "name";
  name.textContent = i.name;
  const tag = document.createElement("span");
  const translating = i.trStatus === "translating";
  tag.className = `tag ${translating ? "translating" : TAG[i.status]}`;
  tag.textContent = translating ? "번역 중" : statusLabel(i);
  cap.append(name, tag);
  const sub = document.createElement("span");
  sub.className = "sub";
  sub.textContent = [translationLabel(i), languageLabel(i), i.seconds ? `${i.seconds.toFixed(1)}초` : ""].filter(Boolean).join(" · ");
  b.append(pic, cap, sub);
  b.addEventListener("click", () => {
    ui.selected = i.file;
    ui.follow = false;
    render();
  });
  li.append(b);
  return li;
}

// thumbnails: read only when the row is on screen, one at a time, and kept small
let observer: IntersectionObserver | null = null;
let queue = Promise.resolve();
let gen = 0; // bumped when the list is cleared, so a picture or thumbnail still on its way is dropped
const loading = new Set<string>(); // files whose full picture is on its way
const pictureErrors = new Map<string, string>(); // file -> why its picture cannot be shown

/** Forget every picture read so far (the list was cleared). */
export function clearPictures() {
  gen++;
  ui.images.clear();
  ui.thumbs.clear();
  loading.clear();
  pictureErrors.clear();
  forgetZoom();
}

/** The picture arrived but cannot be drawn (a damaged file): say so instead of an empty box. Kept for the file whose
 * picture failed, which may no longer be the page shown when the error arrives. */
export function pictureBroken() {
  const src = $<HTMLImageElement>("r-img").getAttribute("src");
  const file = [...ui.images].find(([, s]) => s && s === src)?.[0];
  if (!file) return;
  pictureErrors.set(file, "미리보기를 열 수 없습니다: 그림 파일을 읽지 못했습니다");
  const item = ui.state.items.find((i) => i.file === ui.selected);
  if (item?.file === file) showPicture(item);
}
function observeThumbs(list: HTMLElement) {
  if (typeof IntersectionObserver === "undefined") return;
  observer?.disconnect();
  const g = gen;
  observer = new IntersectionObserver((entries) => {
    if (g !== gen) return;
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      const pic = e.target as HTMLElement;
      observer?.unobserve(pic);
      const file = pic.dataset.file!;
      if (ui.thumbs.has(file)) continue;
      ui.thumbs.set(file, "");
      queue = queue.then(() => g === gen ? loadThumb(file, g) : undefined).catch(() => {});
    }
  }, { root: list, rootMargin: "200px" });
  for (const pic of list.querySelectorAll<HTMLElement>(".pic[data-file]")) if (!ui.thumbs.get(pic.dataset.file!)) observer.observe(pic);
}

async function loadThumb(file: string, g: number) {
  const full = ui.images.get(file) || await invoke<string>("read_image", { path: file });
  const small = await shrink(full, 240);
  if (g !== gen) return;
  ui.thumbs.set(file, small);
  for (const pic of document.querySelectorAll<HTMLElement>("#list .pic[data-file]")) {
    const img = pic.querySelector("img");
    if (pic.dataset.file === file && img) {
      img.src = small;
      img.hidden = false;
    }
  }
}

function shrink(src: string, max: number): Promise<string> {
  return new Promise((resolve, reject) => {
    const im = new Image();
    im.onload = () => {
      const k = Math.min(1, max / Math.max(im.naturalWidth, im.naturalHeight));
      const c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(im.naturalWidth * k));
      c.height = Math.max(1, Math.round(im.naturalHeight * k));
      c.getContext("2d")!.drawImage(im, 0, 0, c.width, c.height);
      resolve(c.toDataURL("image/jpeg", 0.82));
    };
    im.onerror = () => reject(new Error("미리보기를 만들 수 없습니다"));
    im.src = src;
  });
}

// ---- picture area and text ----
const KEEP_IMAGES = 8;
export async function renderStage() {
  const mode = stageMode(ui.ready, ui.state.items.length);
  $("setup").hidden = mode !== "setup";
  $("drop").hidden = mode !== "empty";
  $("page").hidden = mode !== "page";
  if (mode === "setup") renderSetup();
  const item = ui.state.items.find((i) => i.file === ui.selected);
  renderText(item);
  if (!item) return;

  $("r-name").textContent = item.name;
  $("r-meta").textContent = [
    item.direction ? `${directionLabel(item.direction)} 글` : "",
    `${ui.state.items.indexOf(item) + 1} / ${ui.state.items.length}`,
  ].filter(Boolean).join(" · ");
  $("page").classList.toggle("reading", item.status === "reading");
  zoomForPage(item.file);

  showPicture(item);
  if (ui.images.has(item.file)) return keepPicture(item.file, ui.images.get(item.file)!); // seen again: kept longest
  if (loading.has(item.file) || pictureErrors.has(item.file)) return;
  loading.add(item.file);
  const g = gen;
  try {
    const src = await invoke<string>("read_image", { path: item.file });
    if (g === gen) keepPicture(item.file, src);
  } catch (e) {
    if (g === gen) pictureErrors.set(item.file, `미리보기를 열 수 없습니다: ${String(e)}`);
  } finally {
    if (g === gen) loading.delete(item.file);
  }
  if (ui.selected === item.file) showPicture(item);
}

/** The page's picture as far as it is known: kept, failed, or nothing yet (never another page's). */
function showPicture(item: Item) {
  const img = $<HTMLImageElement>("r-img");
  const src = ui.images.get(item.file) || "";
  img.hidden = !src;
  if (src && img.src !== src) {
    img.src = src;
    applyZoom(); // the new picture is measured when it loads
  }
  img.alt = item.name;
  $("r-img-note").textContent = pictureErrors.get(item.file) ?? "";
}

/** Keep a full picture, dropping the ones seen longest ago: a run shows every page in turn. */
function keepPicture(file: string, src: string) {
  ui.images.delete(file);
  ui.images.set(file, src);
  for (const k of ui.images.keys()) if (ui.images.size > KEEP_IMAGES && k !== ui.selected) ui.images.delete(k); // never the page shown
}

function para(cls: string, text: string, vertical = false) {
  const p = document.createElement("p");
  p.className = `${cls}${vertical ? " vertical" : ""}`;
  p.textContent = text;
  return p;
}

const TR_WAIT: Record<string, string> = {
  waiting: "번역을 기다리는 중입니다", translating: "번역하는 중입니다…", stopped: "중단해서 번역하지 않았습니다",
  skipped: "번역하지 않았습니다", error: "번역하지 못했습니다",
};

function renderText(item: Item | undefined) {
  const body = $("text-body");
  const lang = $<HTMLSelectElement>("r-lang");
  const buttons = ["r-copy", "t-copy", "t-run", "r-reveal", "r-flow"].map((id) => $<HTMLButtonElement>(id));
  $("r-note").hidden = true;
  $("t-note").hidden = true;
  if (!item) {
    $("text-meta").textContent = "";
    body.replaceChildren(para("placeholder", ui.ready === false
      ? "준비가 끝나면 이미지를 넣어 읽을 수 있습니다."
      : "읽은 글과 번역이 여기에 나옵니다. 원문 아래에 번역을 붙여 보여 줍니다."));
    for (const b of buttons) b.disabled = true;
    $("r-reveal").textContent = "";
    $("r-flow").textContent = "세로로 보기";
    lang.disabled = true;
    return;
  }
  $("text-meta").textContent = [
    statusLabel(item),
    item.model ? modelName(item.model) : "",
    item.seconds ? `${item.seconds.toFixed(1)}초` : "",
    item.trModel ? `번역 ${modelName(item.trModel)}${item.trSeconds ? ` ${item.trSeconds.toFixed(1)}초` : ""}` : "",
  ].filter(Boolean).join(" · ");

  const note = $("r-note");
  const noteText = item.error || item.note;
  note.hidden = !noteText;
  note.className = `note ${item.error ? "err" : item.status === "loop" ? "loop" : ""}`;
  note.replaceChildren();
  if (item.error) {
    const b = document.createElement("b");
    b.textContent = "이 장을 읽지 못했습니다";
    note.append(b, document.createTextNode(item.error));
  } else {
    note.textContent = noteText;
  }
  const tnote = $("t-note");
  tnote.hidden = !item.trNote;
  tnote.textContent = item.trNote;
  tnote.className = `note ${item.trStatus === "error" ? "err" : item.trStatus === "check" ? "loop" : ""}`;

  if (lang.options[0]) lang.options[0].textContent = `자동${languageLabel({ ...item, langChoice: "auto" }) ? `: ${languageLabel({ ...item, langChoice: "auto" })}` : ""}`;
  lang.value = item.langChoice;
  lang.disabled = busy() || !isRead(item);

  const vertical = ui.flowOverride[item.file] ?? readsVertical(item);
  $("r-flow").textContent = vertical ? "가로로 보기" : "세로로 보기";
  const [rCopy, tCopy, tRun, reveal, flow] = buttons;
  rCopy.disabled = !item.text;
  tCopy.disabled = !item.translation;
  flow.disabled = !item.text;
  tRun.disabled = busy() || !isRead(item);
  tRun.textContent = item.trStatus === "none" ? "이 장 번역" : "다시 번역";
  const saved = isRead(item) ? item.output : ""; // a page read to no text is saved too, as an empty file
  reveal.disabled = !saved;
  reveal.textContent = saved ? `저장된 파일: ${baseName(saved)}` : "";
  reveal.title = saved ? `${saved} 위치 열기` : "";

  body.replaceChildren(...textBlocks(item, vertical));
}

function textBlocks(item: Item, vertical: boolean): HTMLElement[] {
  if (!item.text) {
    if (item.status === "reading") {
      const g = document.createElement("div");
      g.className = "ghost-lines";
      for (const w of [80, 55, 90, 45, 70]) {
        const i = document.createElement("i");
        i.style.width = `${w}%`;
        g.append(i);
      }
      return [para("placeholder", "읽는 중입니다…"), g];
    }
    return [para("placeholder", item.status === "waiting" ? "아직 읽지 않았습니다" : item.status === "stopped" ? "중단해서 읽지 않았습니다"
      : "읽은 글이 없습니다")];
  }
  const trWait = item.translation ? "" : (TR_WAIT[item.trStatus] ?? (isRead(item) ? "아직 번역하지 않았습니다" : ""));
  if (ui.textView === "orig") return [para("orig", item.text, vertical)];
  if (ui.textView === "tr") return [item.translation ? para("ko alone", item.translation) : para("placeholder", trWait)];
  // 대역: each paragraph with its translation under it; vertical text or paragraphs that do not line up: one after the other
  const pairs = vertical ? null : pairParagraphs(item.text, item.translation);
  if (pairs) {
    return pairs.map((p, n) => {
      const d = document.createElement("div");
      d.className = "pair";
      d.append(para("orig", p.o));
      if (p.k) d.append(para("ko", p.k));
      else if (n === 0 && trWait) d.append(para("ko placeholder", trWait));
      return d;
    });
  }
  const block = (title: string, child: HTMLElement) => {
    const d = document.createElement("section");
    d.className = "block";
    const h = document.createElement("h3");
    h.textContent = title;
    d.append(h, child);
    return d;
  };
  return [block("원문", para("orig", item.text, vertical)), block("번역", item.translation ? para("ko alone", item.translation) : para("placeholder", trWait))];
}
