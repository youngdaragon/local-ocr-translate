// Draws the list, the progress and the reader (image, text, translation) from ui.
import { invoke } from "@tauri-apps/api/core";
import { $ } from "./dom";
import { prefs } from "./prefs";
import {
  STATUS_LABEL, counts, directionLabel, fraction, isRead, languageLabel, needsTranslation, readsVertical, shortModel,
  statusLabel, translationLabel, type Item, type Status,
} from "./state";
import { busy, ui } from "./ui";

export function trCounts() {
  const n = new Map<string, number>();
  for (const i of ui.state.items) if (i.trStatus !== "none") n.set(translationLabel(i), (n.get(translationLabel(i)) ?? 0) + 1);
  return [...n].map(([k, v]) => `${k} ${v}`).join("   ");
}

const MARK: Record<Status, string> = { waiting: "대", reading: "읽", done: "완", loop: "바", error: "오", stopped: "멈" };

export function render() {
  const job = ui.state.job;
  const running = busy();
  $<HTMLButtonElement>("start").disabled = running;
  $<HTMLButtonElement>("stop").disabled = job.phase !== "running";
  const todo = ui.state.items.filter(needsTranslation).length;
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
    ? (ui.state.items.length ? `이미지 ${ui.state.items.length}장. 읽기 시작을 누르세요` : "이미지를 넣으면 여기에 쌓입니다")
    : job.message;
  if (job.phase === "finished") {
    msg = job.error || (job.problems.length ? "준비가 안 돼 시작하지 않았습니다 (점검 화면 참고)" : `${job.stopped ? "중단했습니다" : "끝났습니다"}${job.unloadFailed ? `. 모델을 내리지 못했습니다: ollama stop ${job.unloadFailed}` : ""}`);
  }
  const pt = $("progress-text");
  pt.textContent = msg;
  pt.classList.toggle("err", !!job.error || !!job.unloadFailed);
  const c = counts(ui.state.items);
  $("counts").textContent = ui.state.items.length
    ? (["done", "loop", "error", "reading", "waiting", "stopped"] as Status[]).filter((s) => c[s]).map((s) => `${STATUS_LABEL[s]} ${c[s]}`).join("   ")
      + (trCounts() ? `\n${trCounts()}` : "")
    : "";

  const list = $("list");
  list.replaceChildren(...ui.state.items.map(renderRow));
  if (!ui.state.items.length) {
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
  b.className = `row s-${i.status}${i.file === ui.selected ? " sel" : ""}`;
  b.setAttribute("aria-current", String(i.file === ui.selected));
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
  b.addEventListener("click", () => { ui.selected = i.file; render(); });
  li.append(b);
  return li;
}

export async function renderStage() {
  const item = ui.state.items.find((i) => i.file === ui.selected);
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
  const vertical = ui.flowOverride[item.file] ?? readsVertical(item);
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
  if (!ui.images.has(item.file)) {
    ui.images.set(item.file, "");
    try {
      ui.images.set(item.file, await invoke<string>("read_image", { path: item.file }));
    } catch (e) {
      cap.textContent = String(e);
    }
  }
  if (ui.selected !== item.file) return;
  const src = ui.images.get(item.file) || "";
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
