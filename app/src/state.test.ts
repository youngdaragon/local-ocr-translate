import {
  addFiles, applyEvent, chooseLanguage, counts, directionLabel, fraction, idleJob, languageLabel, needsTranslation,
  readsVertical, requestStop, startJob, startTranslate, statusLabel, translationLabel, type EngineEvent, type State,
} from "./state";

const A = "C:\\자료\\가로 글.png";
const B = "C:\\자료\\세로 글.png";

function base(): State {
  return addFiles({ items: [], job: idleJob() }, [A, B, A.toUpperCase()]);
}

function result(file: string, over: Partial<Extract<EngineEvent, { type: "result" }>> = {}): EngineEvent {
  return {
    type: "result", file, output: file + ".txt", direction: "vertical", model: "m", loop_replaced: false,
    loop_reason: "", fallback_lang: "", seconds: 1.5, status: "done", note: "", error: "", text: "글", ...over,
  };
}

test("addFiles keeps order and drops duplicates (case-insensitive like Windows paths)", () => {
  const s = base();
  expect(s.items.map((i) => i.name)).toEqual(["가로 글.png", "세로 글.png"]);
  expect(s.items.every((i) => i.status === "waiting")).toBe(true);
});

test("a run moves rows waiting -> reading -> done / loop / error", () => {
  let s = startJob(base());
  expect(s.job.phase).toBe("running");
  expect(s.job.total).toBe(2);
  s = applyEvent(s, { type: "start", file: B, model: "PaddleOCR-VL", direction: "vertical" });
  expect(s.items[1].status).toBe("reading");
  s = applyEvent(s, result(B, { loop_replaced: true, loop_reason: "length", fallback_lang: "korean" }));
  expect(s.items[1].status).toBe("loop");
  expect(s.items[1].fallbackLang).toBe("korean");
  s = applyEvent(s, result(A, { status: "error", error: "모델 오류", text: "" }));
  expect(s.items[0].status).toBe("error");
  s = applyEvent(s, { type: "progress", done: 2, total: 2, message: "끝" });
  expect(fraction(s.job)).toBe(1);
  s = applyEvent(s, { type: "done", summary: "C:\\o\\summary.csv", stopped: false, unload_failed: "", total: 2, ok: 1 });
  s = applyEvent(s, { type: "ended", code: 1, killed: false, stderr_tail: "" });
  expect(s.job.phase).toBe("finished");
  expect(s.job.error).toBe(""); // exit code 1 with a summary = some images failed, not a crash
});

test("a loop with no PP-OCRv5 model to replace it is shown as such, other errors as errors", () => {
  let s = startJob(base());
  s = applyEvent(s, result(B, { status: "error", loop_reason: "pattern", text: "", output: "",
    error: "루프, 대체 불가: 반복 루프(pattern)인데 쓸 수 있는 PP-OCRv5 모델이 없다." }));
  s = applyEvent(s, result(A, { status: "error", error: "PermissionError: 저장 못 함", loop_reason: "pattern", text: "", output: "" }));
  expect(statusLabel(s.items[1])).toBe("루프, 대체 불가");
  expect(statusLabel(s.items[0])).toBe("오류"); // replaced, then the file could not be written: not a loop problem
  expect(statusLabel({ ...s.items[0], status: "done" })).toBe("완료");
});

test("stop: rows not read are marked, engine done(stopped) is kept", () => {
  let s = requestStop(startJob(base()));
  expect(s.job.phase).toBe("stopping");
  s = applyEvent(s, { type: "start", file: A, model: "m", direction: "horizontal" });
  s = applyEvent(s, { type: "done", summary: "x", stopped: true, unload_failed: "", total: 2, ok: 0 });
  s = applyEvent(s, { type: "ended", code: 1, killed: false, stderr_tail: "" });
  expect(s.items.map((i) => i.status)).toEqual(["stopped", "stopped"]);
  expect(s.job.stopped).toBe(true);
  expect(s.job.error).toBe("");
});

test("engine killed or crashed without a summary is an error the user sees", () => {
  let s = applyEvent(startJob(base()), { type: "ended", code: null, killed: true, stderr_tail: "" });
  expect(s.job.error).toMatch(/강제로.*ollama ps/);
  s = applyEvent(startJob(base()), { type: "ended", code: null, killed: true, stderr_tail: "",
    unload: { unloaded: ["qwen2.5vl:7b"], failed: [], error: "" } });
  expect(s.job.error).toMatch(/내렸다: qwen2.5vl:7b/);
  s = applyEvent(startJob(base()), { type: "ended", code: null, killed: true, stderr_tail: "",
    unload: { unloaded: [], failed: ["qwen2.5vl:7b"], error: "" } });
  expect(s.job.error).toMatch(/ollama stop qwen2.5vl:7b/);
  s = applyEvent(startJob(base()), { type: "ended", code: 3, killed: false, stderr_tail: "Traceback ..." });
  expect(s.job.error).toMatch(/코드 3.*Traceback/);
});

test("an image the engine skipped (deleted meanwhile) is shown as an error row", () => {
  let s = applyEvent(startJob(base()), { type: "skipped", path: B, reason: "파일이 없다" });
  s = applyEvent(s, result(A));
  s = applyEvent(s, { type: "done", summary: "x", stopped: false, unload_failed: "", total: 1, ok: 1 });
  s = applyEvent(s, { type: "ended", code: 0, killed: false, stderr_tail: "" });
  expect(s.items[1]).toMatchObject({ status: "error", error: "파일이 없다" });
});

test("not_ready keeps the problems and is not reported as a crash", () => {
  let s = applyEvent(startJob(base()), { type: "not_ready", problems: ["Ollama 모델 없음: x"] });
  s = applyEvent(s, { type: "ended", code: 2, killed: false, stderr_tail: "" });
  expect(s.job.problems).toEqual(["Ollama 모델 없음: x"]);
  expect(s.job.error).toBe("");
});

test("direction labels and vertical display", () => {
  expect(directionLabel("horizontal(지정)")).toBe("가로 (직접 지정)");
  expect(directionLabel("mixed")).toBe("섞임 (자동 판별)");
  const s = applyEvent(startJob(base()), result(B, { direction: "unknown" }));
  expect(readsVertical(s.items[1])).toBe(true);
  const h = applyEvent(startJob(base()), result(A, { direction: "horizontal" }));
  expect(readsVertical(h.items[0])).toBe(false);
});

// ---- translation ----
function translated(file: string, over: Partial<Extract<EngineEvent, { type: "translate_result" }>> = {}): EngineEvent {
  return {
    type: "translate_result", file, lang: "fr", lang_how: "낱말", translation: "번역", translation_output: file + ".ko.txt",
    translate_model: "gemma4:latest", translate_seconds: 0.4, translate_status: "done", translate_note: "", ...over,
  };
}
const ended: EngineEvent = { type: "ended", code: 0, killed: false, stderr_tail: "" };

function readBoth(thenTranslate = false): State {
  let s = startJob(base(), thenTranslate);
  s = applyEvent(s, result(A, { lang: "fr", lang_how: "낱말" }));
  return applyEvent(s, result(B, { lang: "ko", lang_how: "문자" }));
}

test("reading shows the detected language and leaves the translation undone", () => {
  const s = applyEvent(readBoth(), ended);
  expect(s.items[0]).toMatchObject({ lang: "fr", trStatus: "none", translation: "" });
  expect(languageLabel(s.items[0])).toBe("프랑스어");
  expect(languageLabel({ ...s.items[0], lang: "en", langHow: "추정" })).toBe("영어 추정");
  expect(s.items.filter(needsTranslation).length).toBe(2);
});

test("read then translate: rows wait for the translation, then get it", () => {
  let s = readBoth(true);
  expect(s.items.map((i) => i.trStatus)).toEqual(["waiting", "waiting"]);
  s = applyEvent(s, { type: "translate_start", file: A, model: "gemma4:latest", lang: "fr", lang_how: "낱말" });
  expect(s.items[0].trStatus).toBe("translating");
  s = applyEvent(s, translated(A));
  s = applyEvent(s, translated(B, { translate_status: "skipped", translation: "", lang: "ko", translate_note: "한국어라 건너뜀" }));
  s = applyEvent(s, ended);
  expect(s.items[0]).toMatchObject({ status: "done", text: "글", translation: "번역", trStatus: "done" });
  expect(translationLabel(s.items[1])).toBe("한국어라 건너뜀");
  expect(s.items.filter(needsTranslation)).toEqual([]);
});

test("translating only keeps the read text and touches the chosen rows", () => {
  let s = applyEvent(readBoth(), ended);
  s = startTranslate(s, [A]);
  expect(s.job).toMatchObject({ phase: "running", kind: "translate" });
  expect(s.items[0]).toMatchObject({ status: "done", text: "글", trStatus: "waiting" });
  expect(s.items[1].trStatus).toBe("none");
  s = applyEvent(s, translated(A, { translate_status: "check", translate_note: "확인 필요 1/2곳: 빈 답" }));
  s = applyEvent(s, ended);
  expect(s.items[0].trStatus).toBe("check");
  expect(counts(s.items).done).toBe(2);
});

test("stopping a translation leaves the reading done and marks what was not translated", () => {
  let s = requestStop(startTranslate(applyEvent(readBoth(), ended), [A, B]));
  s = applyEvent(s, translated(A));
  s = applyEvent(s, { type: "done", summary: "x", stopped: true, unload_failed: "", total: 2, ok: 1 });
  s = applyEvent(s, { ...ended, code: 1 } as EngineEvent);
  expect(s.items.map((i) => [i.status, i.trStatus])).toEqual([["done", "done"], ["done", "stopped"]]);
});

test("choosing another language asks for the translation again", () => {
  let s = startTranslate(applyEvent(readBoth(), ended), [A]);
  s = applyEvent(applyEvent(s, translated(A)), ended);
  expect(needsTranslation(s.items[0])).toBe(false);
  s = chooseLanguage(s, A, "pt");
  expect(needsTranslation(s.items[0])).toBe(true);
  expect(languageLabel(s.items[0])).toBe("포르투갈어 직접 지정");
});

test("a language given by hand does not replace the detected one", () => {
  let s = chooseLanguage(applyEvent(readBoth(), ended), A, "pt");
  s = startTranslate(s, [A]);
  s = applyEvent(s, { type: "translate_start", file: A, model: "m", lang: "pt", lang_how: "직접 지정" });
  s = applyEvent(applyEvent(s, translated(A, { lang: "pt", lang_how: "직접 지정" })), ended);
  expect(languageLabel({ ...s.items[0], langChoice: "auto" })).toBe("프랑스어");
});
