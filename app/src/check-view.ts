// Readiness: runs the engine's check (which rows: check.ts), fills the "준비 상태" sheet, the pill and the setup screen
// that the picture area shows while nothing can be read.
import { invoke } from "@tauri-apps/api/core";
import { type CheckReport, type CheckRow, checkRows } from "./check";
import { $, copy } from "./dom";
import { showModels } from "./model-view";
import { DEFAULT_MODEL } from "./models";
import { engineSettings, prefs } from "./prefs";
import { missingReason, modelName, splitChecks } from "./screen";
import { ui } from "./ui";

let rows: CheckRow[] = [];
let problems: string[] = [];
let engineError = "";
let checkSeq = 0;
let changed = () => {};

/** called after every check, so the window can redraw what depends on it (start button, setup screen) */
export function onChecked(f: () => void) {
  changed = f;
}

export async function runCheck() {
  const seq = ++checkSeq;
  ui.ready = null;
  drawPill();
  changed();
  let rep: CheckReport;
  try {
    rep = await invoke<CheckReport>("check", { settings: engineSettings() });
  } catch (e) {
    if (seq !== checkSeq) return;
    engineError = String(e);
    rows = [{ kind: "bad", title: "OCR 엔진", detail: engineError, commands: [] }];
    problems = [];
    ui.ready = false;
    ui.missing = "OCR 엔진";
    draw();
    return;
  }
  if (seq !== checkSeq) return;
  engineError = "";
  showModels(rep.installed, rep.memory);
  rows = checkRows(rep, prefs.translateModelFast || DEFAULT_MODEL.translateModelFast);
  problems = rep.problems;
  ui.ready = rep.ready;
  ui.missing = rep.ready ? "" : missingReason(rows, problems);
  draw();
}

function draw() {
  drawPill();
  drawSheet();
  changed();
}

function drawPill() {
  const pill = $("ready-pill");
  const need = splitChecks(rows).need.filter((r) => r.kind === "bad").length;
  if (ui.ready === null) {
    pill.className = "pill checking";
    pill.textContent = "확인 중";
  } else if (engineError) {
    pill.className = "pill bad";
    pill.textContent = "엔진 오류";
  } else {
    pill.className = `pill ${ui.ready ? "ok" : "bad"}`;
    pill.textContent = ui.ready ? "준비됨" : `${need || 1}개 필요`;
  }
  pill.title = ui.ready ? "준비 상태 보기" : "무엇이 필요한지 보기";
  const tab = $("tab-check");
  tab.querySelector(".count")?.remove();
  if (ui.ready === false) {
    const c = document.createElement("span");
    c.className = "count";
    c.textContent = String(need || 1);
    tab.append(c);
  }
}

function commandRow(c: { label: string; cmd: string }) {
  const wrap = document.createElement("div");
  wrap.className = "cmd";
  const code = document.createElement("code");
  code.textContent = c.cmd;
  const b = document.createElement("button");
  b.className = "btn";
  b.type = "button";
  b.textContent = "복사";
  b.addEventListener("click", () => copy(c.cmd, c.label));
  wrap.append(code, b);
  return wrap;
}

const KIND_TAG: Record<CheckRow["kind"], string> = { bad: "꼭 필요", warn: "주의", off: "확인 못 함", opt: "선택", ok: "준비됨" };

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, text = "") {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text) e.textContent = text;
  return e;
}

/** one row to act on: what it is for, the model, why, and the commands */
function needRow(r: CheckRow) {
  const li = el("li", `check ${r.kind}`);
  const top = el("div", "check-top");
  top.append(el("h3", "", r.title));
  if (r.model) {
    const s = el("small", "", modelName(r.model));
    s.title = r.model;
    top.append(s);
  }
  top.append(el("span", `tag k-${r.kind}`, KIND_TAG[r.kind]));
  li.append(top, el("p", "", r.detail));
  let where: HTMLElement = li;
  if (r.fold && r.commands.length) {
    const d = el("details", "");
    d.append(el("summary", "", "설치 명령 보기"));
    li.append(d);
    where = d;
  }
  for (const c of r.commands) where.append(commandRow(c));
  if (r.pickPpocr) {
    const b = el("button", "btn", "다른 폴더 고르기");
    b.type = "button";
    b.addEventListener("click", () => $("pick-ppocr").click());
    li.append(b);
  }
  return li;
}

function drawSheet() {
  const { need, ok } = splitChecks(rows);
  $("check-lede").textContent = engineError
    ? "OCR 엔진을 실행하지 못했습니다. 아래 내용을 확인하세요."
    : ui.ready
      ? "읽을 준비가 됐습니다. 이 앱은 아무것도 내려받지 않습니다."
      : "아래 '꼭 필요'를 먼저 갖춰야 읽을 수 있습니다. 명령은 터미널에서 직접 실행하세요(이 앱은 아무것도 내려받지 않습니다).";
  $("check-need").replaceChildren(...need.map(needRow));
  const okBox = $<HTMLDetailsElement>("check-ok");
  okBox.hidden = ok.length === 0;
  okBox.open = need.length === 0;
  $("check-ok-sum").textContent = `준비된 것 ${ok.length}개`;
  $("check-ok-list").replaceChildren(...ok.map((r) => {
    const li = el("li", "");
    li.append(el("b", "", r.title));
    const s = el("small", "", r.model ? modelName(r.model) : "");
    if (r.model) s.title = r.model;
    li.append(s, el("p", "", r.detail));
    return li;
  }));
  const pb = $("check-problems");
  pb.hidden = problems.length === 0 || !!ui.ready;
  const ul = el("ul", "");
  ul.append(...problems.map((x) => el("li", "", x)));
  pb.replaceChildren(el("h3", "", "엔진이 알려 준 문제"), ul);
}

/** The setup screen: the first row that blocks reading, big, with its commands. */
export function renderSetup() {
  const { need, ok, must } = splitChecks(rows);
  const first = must ?? need[0];
  const setting = !must && problems.length > 0 && !engineError; // blocked by something with no row (a folder on another PC)
  $("setup-title").textContent = engineError ? "OCR 엔진을 실행하지 못했습니다" : "읽기 전에 준비할 것이 있습니다";
  $("setup-lede").textContent = engineError
    ? "앱을 다시 설치하거나, 개발 환경이면 .venv 를 확인하세요. 아래는 엔진이 남긴 내용입니다."
    : setting || (first && !first.commands.length) ? "아래 내용을 고친 뒤 다시 확인을 누르세요. 모델, 저장 폴더, Ollama 주소는 오른쪽 위 설정에서 바꿀 수 있습니다."
    : "아래 것이 없으면 이미지를 읽을 수 없습니다. 명령을 복사해 터미널에서 실행한 뒤 다시 확인을 누르세요. 이 앱은 아무것도 내려받지 않습니다.";
  const box = $("setup-must");
  box.replaceChildren();
  if (setting) { // blocked by something with no row of its own (a save folder on another PC)
    const card = el("section", "must");
    const top = el("div", "must-top");
    top.append(el("h2", "", "고쳐야 할 설정"));
    card.append(top, el("p", "", problems[0]));
    box.append(card);
  } else if (first) {
    const card = el("section", "must");
    const top = el("div", "must-top");
    top.append(el("h2", "", first.title));
    if (first.model) {
      const s = el("small", "", modelName(first.model));
      s.title = first.model;
      top.append(s);
    }
    card.append(top, el("p", "", first.detail));
    for (const c of first.commands) card.append(commandRow(c));
    box.append(card);
  }
  const more = need.length - (first && !setting ? 1 : 0);
  $("setup-more").textContent = more > 0 ? `그 밖에 확인할 것 ${more}개 보기` : "준비 상태 자세히";
  $("setup-ok").replaceChildren(...ok.map((r) => el("li", "", `✓ ${r.title}`)));
}
