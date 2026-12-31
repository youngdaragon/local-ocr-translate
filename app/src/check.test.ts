import { checkRows, defaultOutDir, type CheckReport } from "./check";

const V = "hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF:latest";

function rep(over: Partial<CheckReport> = {}): CheckReport {
  return {
    ready: false, problems: ["x"],
    ollama: { url: "http://127.0.0.1:11434", running: true, error: "" },
    models: [
      { name: V, role: "vertical", present: true, cloud: false, install: `ollama pull ${V}` },
      { name: "qwen2.5vl:7b", role: "horizontal", present: false, cloud: false, install: "ollama pull qwen2.5vl:7b" },
    ],
    translate_models: [], installed: [], memory: { ram: 32 * 2 ** 30, vram: 8 * 2 ** 30 },
    ppocr: { root: "C:\\Users\\me\\.paddlex\\official_models", missing: ["korean_PP-OCRv5_mobile_rec"], available: ["ch"], install_korean: "python -c \"korean\"",
      install: "python -c \"...\"" },
    ...over,
  };
}

test("missing model shows its install command, present model none", () => {
  const rows = checkRows(rep());
  expect(rows[0]).toMatchObject({ kind: "ok", title: "Ollama" });
  expect(rows[1]).toMatchObject({ kind: "ok", commands: [] });
  expect(rows[2].kind).toBe("bad");
  expect(rows[2].commands[0].cmd).toBe("ollama pull qwen2.5vl:7b");
});

test("no Korean PP-OCRv5 model: the loop fallback is there, Korean is optional with its command folded away", () => {
  const rows = checkRows(rep());
  const [fb, ko] = rows.slice(-2);
  expect(fb).toMatchObject({ kind: "ok", title: "PP-OCRv5 (반복 루프 대체용, CPU)" });
  expect(ko.kind).toBe("opt");
  expect(ko.title).toBe("PP-OCRv5 한국어 인식 (선택, 한국어 글 루프 대체용)");
  expect(ko.detail).toContain("없어도 읽기는 됩니다");
  expect(ko.fold).toBe(true);
  expect(ko.commands[0].cmd.startsWith(".venv\\Scripts\\python -c")).toBe(true);
  expect(ko.pickPpocr).toBe(true);
  expect(rows.some((r) => r.kind === "bad" && r.title.includes("PP-OCRv5"))).toBe(false);
});

test("no PP-OCRv5 model at all: a warning (reading works, a looping image is marked), not a blocker", () => {
  const rows = checkRows(rep({ ppocr: { root: "D:\\m", missing: ["PP-OCRv5_server_det", "PP-OCRv5_server_rec", "korean_PP-OCRv5_mobile_rec"],
    available: [], install: "python -c \"ch\"", install_korean: "python -c \"korean\"" } }));
  const [r, ko] = rows.slice(-2);
  expect(r).toMatchObject({ kind: "warn", title: "PP-OCRv5 (반복 루프 대체용, CPU)", fold: true, pickPpocr: true });
  expect(r.detail).toContain("루프, 대체 불가");
  expect(r.detail).toContain("읽기는 됩니다");
  expect(r.detail).not.toContain("korean_");
  expect(r.commands[0].cmd).toBe(".venv\\Scripts\\python -c \"ch\"");
  expect(ko).toMatchObject({ kind: "opt", title: "PP-OCRv5 한국어 인식 (선택, 한국어 글 루프 대체용)", fold: true });
  expect(ko.commands[0].cmd).toBe(".venv\\Scripts\\python -c \"korean\"");
  expect(ko.detail).toContain("한국어 글을 대체할 때");
  expect(ko.detail).toContain("자동");
});

test("fallback language Korean with its recogniser but no detector: the warning still carries a command", () => {
  const rows = checkRows(rep({ ppocr: { root: "D:\\m", missing: ["PP-OCRv5_server_det"], available: [], install: "",
    install_korean: "python -c \"korean\"" } }));
  expect(rows.at(-1)).toMatchObject({ kind: "warn", commands: [{ cmd: ".venv\\Scripts\\python -c \"korean\"" }] });
  const both = checkRows(rep({ ppocr: { root: "D:\\m", missing: ["PP-OCRv5_server_det", "korean_PP-OCRv5_mobile_rec"],
    available: [], install: "", install_korean: "python -c \"korean\"" } }));
  expect(both.flatMap((r) => r.commands).filter((c) => c.cmd.includes("korean"))).toHaveLength(1); // shown once
});

test("all PP-OCRv5 models present: one ok row", () => {
  const rows = checkRows(rep({ ppocr: { root: "D:\\m", missing: [], available: ["ch", "korean"], install: "", install_korean: "" } }));
  expect(rows.at(-1)).toMatchObject({ kind: "ok", title: "PP-OCRv5 (반복 루프 대체용, CPU)", commands: [] });
  expect(rows.filter((r) => r.title.includes("PP-OCRv5"))).toHaveLength(1);
});

test("Ollama down: models unknown, start command offered; refused address has no command", () => {
  const down = checkRows(rep({ ollama: { url: "u", running: false, error: "refused" },
    models: [{ name: V, role: "vertical", present: null, cloud: false, install: "" }] }));
  expect(down[0]).toMatchObject({ kind: "bad", commands: [{ cmd: "ollama serve" }] });
  expect(down[1].kind).toBe("off");
  const refused = checkRows(rep({ ollama: { url: "u", running: false, error: "모델 주소 거부: 이 PC 안의 주소만" } }));
  expect(refused[0].commands).toEqual([]);
  expect(refused[0].detail).toContain("거부");
});

test("cloud model is refused", () => {
  const rows = checkRows(rep({ models: [{ name: "x:cloud", role: "horizontal", present: true, cloud: true, install: "" }] }));
  expect(rows[1].kind).toBe("bad");
  expect(rows[1].detail).toContain("클라우드");
});

test("default output folder sits next to the first image", () => {
  expect(defaultOutDir("C:\\자료\\스캔 2024\\a.png")).toBe("C:\\자료\\스캔 2024\\OCR 결과");
  expect(defaultOutDir("/home/me/스캔 2024/a.png")).toBe("/home/me/스캔 2024/OCR 결과");
});

const HY = "hf.co/tencent/Hy-MT3-30B-A3B-GGUF:Q4_K_M";

test("a missing translation model is a warning with its install command: reading still works", () => {
  const [row] = checkRows(rep({ translate_models: [
    { name: HY, role: "translate", present: false, cloud: false, install: `ollama pull ${HY}` },
  ] })).slice(-1);
  expect(row).toMatchObject({ kind: "warn", title: "번역 · 정확하게 (모든 언어)", model: HY });
  expect(row.detail).toContain("읽기는 됩니다");
  expect(row.detail).toContain("'빠르게'를 고르면 이 모델 대신 작은 모델(gemma4:latest)로 번역합니다(그 모델이 설치되어 있어야 합니다)");
  expect(row.commands[0].cmd).toBe(`ollama pull ${HY}`);
});

test("the fast model and a split pair get their own labels", () => {
  const fast = checkRows(rep({ translate_models: [
    { name: "gemma4:latest", role: "translate_fast", present: false, cloud: false, install: "ollama pull gemma4:latest" },
  ] })).slice(-1)[0];
  expect(fast).toMatchObject({ title: "번역 · 빠르게", model: "gemma4:latest" });
  expect(fast.detail).not.toContain("빠르게");
  const [main, other] = checkRows(rep({ translate_models: [
    { name: "a:1b", role: "translate_main", present: true, cloud: false, install: "ollama pull a:1b" },
    { name: "b:1b", role: "translate_other", present: true, cloud: false, install: "ollama pull b:1b" },
  ] })).slice(-2);
  expect(main).toMatchObject({ title: "번역 · 정확하게 (영어·일본어·중국어)", model: "a:1b" });
  expect(other).toMatchObject({ title: "번역 · 그 밖의 언어", model: "b:1b" });
});

test("the model offered instead of a missing one is the picked fast model, and not that same model", () => {
  const missing = rep({ translate_models: [{ name: "a:1b", role: "translate", present: false, cloud: false, install: "" }] });
  expect(checkRows(missing, "f:1b").at(-1)!.detail).toContain("이 모델 대신 f:1b 로 번역합니다"); // picked: maybe not small
  expect(checkRows(missing, "a:1b").at(-1)!.detail).not.toContain("빠르게");
});

test("a picked model that is installed but cannot see images, or is too big, is a warning; a slow one is only noted", () => {
  const model = (name: string, role: string) => ({ name, role, present: true, cloud: false, install: "" });
  const rows = checkRows(rep({
    models: [model("text:4b", "horizontal")],
    translate_models: [model("huge:1t", "translate_main"), model("big:30b", "translate_other")],
    installed: [{ name: "text:4b", size: 3e9, vision: false }, { name: "huge:1t", size: 400e9, vision: false },
      { name: "big:30b", size: 19.5e9, vision: false }],
  }));
  expect(rows[1]).toMatchObject({ kind: "warn", title: "가로 글 읽기", model: "text:4b" });
  expect(rows[1].detail).toContain("비전 기능이 없");
  expect(rows.at(-2)).toMatchObject({ kind: "warn", detail: expect.stringContaining("메모리") });
  expect(rows.at(-1)).toMatchObject({ kind: "ok", detail: expect.stringContaining("느립니다") });
});

test("one model for both directions", () => {
  const rows = checkRows(rep({ models: [{ name: V, role: "both", present: true, cloud: false, install: "" }] }));
  expect(rows[1]).toMatchObject({ title: "세로·가로 글 읽기", model: V });
});
