// The start screen: `python -m local_ocr check` JSON -> rows to show. Pure, tested in check.test.ts.
import { DEFAULT_MODEL, modelNotes, type Installed, type Memory } from "./models";

interface ModelState { name: string; role: string; present: boolean | null; cloud: boolean; install: string }

export interface CheckReport {
  ready: boolean;
  problems: string[];
  ollama: { url: string; running: boolean; error: string };
  models: ModelState[];
  translate_models: ModelState[]; // not needed for reading, so not part of ready
  installed: Installed[] | null; // null: no answer from Ollama
  memory: Memory;
  // optional: never blocks reading. install = the needed models (not Korean), install_korean = the optional Korean one
  ppocr: { root: string; missing: string[]; available: string[]; install: string; install_korean: string };
}

export interface CheckRow {
  kind: "ok" | "bad" | "warn" | "off" | "opt";
  title: string;
  detail: string;
  commands: { label: string; cmd: string }[];
  pickPpocr?: boolean;
  fold?: boolean; // commands behind a "설치 명령 보기" toggle
  model?: string; // the model id of a model row (the title says what it is for)
}

const ROLE: Record<string, string> = { vertical: "세로 글 읽기", horizontal: "가로 글 읽기", both: "세로·가로 글 읽기" };
const TRANSLATE_ROLE: Record<string, string> = {
  translate: "번역 · 정확하게 (모든 언어)", translate_main: "번역 · 정확하게 (영어·일본어·중국어)",
  translate_other: "번역 · 그 밖의 언어", translate_fast: "번역 · 빠르게",
};

/** The row of an installed model: "있음", or "주의" when it cannot see images (reading) or is too big for this PC. */
function installedRow(rep: CheckReport, title: string, name: string, reads: boolean): CheckRow {
  const notes = modelNotes(name, reads, rep.installed, rep.memory);
  return {
    kind: notes.some((n) => n.warn) ? "warn" : "ok", title, model: name,
    detail: ["설치되어 있습니다", ...notes.map((n) => n.text)].join(". "), commands: [],
  };
}

/** fastModel: the model of "빠르게", offered when the main translation model is missing. */
export function checkRows(rep: CheckReport, fastModel = DEFAULT_MODEL.translateModelFast): CheckRow[] {
  const rows: CheckRow[] = [];
  const o = rep.ollama;
  rows.push(o.running
    ? { kind: "ok", title: "Ollama", detail: `켜져 있습니다 (${o.url})`, commands: [] }
    : {
      kind: "bad", title: "Ollama",
      detail: o.error.includes("거부") ? o.error : `꺼져 있거나 응답하지 않습니다 (${o.url}). Ollama 를 켠 뒤 다시 점검하세요.`,
      commands: o.error.includes("거부") ? [] : [{ label: "명령을", cmd: "ollama serve" }],
    });
  for (const m of rep.models) {
    const title = ROLE[m.role] ?? "읽기 모델";
    if (m.present === null) rows.push({ kind: "off", title, model: m.name, detail: "Ollama 가 켜져야 확인할 수 있습니다", commands: [] });
    else if (m.cloud) rows.push({ kind: "bad", title, model: m.name, detail: "클라우드 모델이라 쓰지 않습니다(이미지가 이 PC 밖으로 나갑니다)", commands: [] });
    else if (m.present) rows.push(installedRow(rep, title, m.name, m.role !== "vertical"));
    else rows.push({ kind: "bad", title, model: m.name, detail: "설치되어 있지 않습니다. 아래 명령으로 받으세요(인터넷 사용).", commands: [{ label: "설치 명령을", cmd: m.install }] });
  }
  const p = rep.ppocr;
  const title = "PP-OCRv5 (반복 루프 대체용, CPU)";
  const bin = p.root.startsWith("/") ? ".venv/bin/" : ".venv\\Scripts\\"; // a Linux path or a Windows one
  const cmd = (install: string) => (install ? [{ label: "설치 명령을", cmd: bin + install }] : []);
  const isKorean = (n: string) => n.startsWith("korean_");
  const needed = p.missing.filter((n) => !isKorean(n));
  const koreanInWarning = p.available.length === 0 && !p.install; // fallback language Korean: the warning has its command
  if (p.available.length === 0) {
    rows.push({
      kind: "warn", title,
      detail: `${p.root} 에 쓸 수 있는 모델이 없습니다${needed.length ? `(${needed.join(", ")} 없음)` : ""}. 읽기는 됩니다. `
        + "반복 루프가 생긴 이미지만 대체하지 못하고 '루프, 대체 불가'로 표시합니다. "
        + "받으려면 접힌 명령을 프로젝트의 .venv 파이썬으로 한 번 실행하세요(인터넷 사용). 이미 다른 폴더에 있으면 그 폴더를 고르세요.",
      commands: cmd(p.install || p.install_korean), pickPpocr: true, fold: true, // fallback language Korean: only that command
    });
  } else {
    rows.push({ kind: "ok", title, detail: `모델 폴더: ${p.root}`, commands: [] });
    if (needed.length > 0) {
      rows.push({
        kind: "opt", title: "PP-OCRv5 인식 모델 (선택)",
        detail: `${needed.join(", ")} 이(가) 없습니다. 없어도 읽기는 됩니다. 있는 인식 모델로만 루프를 대체합니다.`,
        commands: cmd(p.install), pickPpocr: true, fold: true,
      });
    }
  }
  if (p.missing.some(isKorean)) {
    rows.push({
      kind: "opt", title: "PP-OCRv5 한국어 인식 (선택, 한국어 글 루프 대체용)",
      detail: `${p.missing.filter(isKorean).join(", ")} 이(가) 없습니다. 없어도 읽기는 됩니다. 한국어 글을 대체할 때 필요합니다(루프 대체 언어가 '자동'이면 루프가 생길 때마다 함께 읽어 CPU 시간이 늘어납니다).`,
      commands: koreanInWarning ? [] : cmd(p.install_korean), pickPpocr: !koreanInWarning, fold: true,
    });
  }
  for (const m of rep.translate_models) {
    const title = TRANSLATE_ROLE[m.role] ?? "번역";
    if (m.present === null) rows.push({ kind: "off", title, model: m.name, detail: "Ollama 가 켜져야 확인할 수 있습니다", commands: [] });
    else if (m.cloud) rows.push({ kind: "warn", title, model: m.name, detail: "클라우드 모델이라 번역에 쓰지 않습니다. 읽기는 됩니다.", commands: [] });
    else if (m.present) rows.push(installedRow(rep, title, m.name, false));
    else {
      rows.push({
        kind: "warn", title, model: m.name,
        detail: "설치되어 있지 않아 이 언어는 번역할 수 없습니다. 읽기는 됩니다."
          + (m.role === "translate_fast" || m.name === fastModel ? "" : ` 번역에서 '빠르게'를 고르면 이 모델 대신 ${fastModel === DEFAULT_MODEL.translateModelFast ? `작은 모델(${fastModel})로` : `${fastModel} 로`} 번역합니다(그 모델이 설치되어 있어야 합니다).`),
        commands: [{ label: "설치 명령을", cmd: m.install }],
      });
    }
  }
  return rows;
}

/** Default output folder: "OCR 결과" next to the first image. */
export function defaultOutDir(firstFile: string): string {
  const i = Math.max(firstFile.lastIndexOf("\\"), firstFile.lastIndexOf("/"));
  return (i > 0 ? firstFile.slice(0, i) : firstFile) + (firstFile.startsWith("/") ? "/" : "\\") + "OCR 결과";
}
