// The start screen: runs the engine's check and draws its rows (which rows: check.ts).
import { invoke } from "@tauri-apps/api/core";
import { type CheckReport, type CheckRow, checkRows } from "./check";
import { $, copy } from "./dom";
import { showModels } from "./model-view";
import { DEFAULT_MODEL } from "./models";
import { engineSettings, prefs } from "./prefs";

let lastCheck: CheckReport | null = null;
let checkSeq = 0;
export async function runCheck() {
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
  showModels(rep.installed, rep.memory);
  const pill = $("ready-pill");
  pill.className = `pill ${rep.ready ? "ok" : "bad"}`;
  pill.textContent = rep.ready ? "준비됨" : "준비 안 됨";
  $("check-lede").textContent = rep.ready
    ? "모두 준비됐습니다. 이미지를 넣고 읽기 시작을 누르세요."
    : "아래 항목을 먼저 갖춰야 읽을 수 있습니다. 설치 명령은 직접 실행하세요(이 앱은 아무것도 내려받지 않습니다).";
  $("check-list").replaceChildren(...checkRows(rep, prefs.translateModelFast || DEFAULT_MODEL.translateModelFast).map((r) => {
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
