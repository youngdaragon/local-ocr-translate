import { type CheckRow } from "./check";
import { migratePrefs } from "./prefs";
import {
  chooseTranslate, missingReason, pairParagraphs, splitChecks, stageMode, startBlock, translateChoices, translateSettings,
} from "./screen";

describe("translation choice: one setting for off / accurate / fast", () => {
  test("old settings move over: reading-then-translating with the speed it had", () => {
    expect(migratePrefs({ thenTranslate: true, translateFast: false })).toEqual({ translate: "accurate", lastSpeed: "accurate" });
    expect(migratePrefs({ thenTranslate: true, translateFast: true })).toEqual({ translate: "fast", lastSpeed: "fast" });
  });

  test("old settings without translating after reading: off, and the speed is remembered for single pages", () => {
    expect(migratePrefs({ thenTranslate: false, translateFast: true })).toEqual({ translate: "off", lastSpeed: "fast" });
  });

  test("new settings are kept as they are and the old keys go", () => {
    expect(migratePrefs({ translate: "fast", lastSpeed: "fast", thenTranslate: false, outDir: "D:\\x" }))
      .toEqual({ translate: "fast", lastSpeed: "fast", outDir: "D:\\x" });
  });

  test("first start: off, accurate for single pages", () => {
    expect(migratePrefs({})).toEqual({});
    expect(translateSettings("off", "accurate")).toEqual({ translate: false, translate_fast: false });
  });

  test("the engine translates after reading only when the choice is not off", () => {
    expect(translateSettings("accurate", "fast")).toEqual({ translate: true, translate_fast: false });
    expect(translateSettings("fast", "fast")).toEqual({ translate: true, translate_fast: true });
  });

  test("off: translating a page by hand uses the last speed picked", () => {
    expect(translateSettings("off", "fast")).toEqual({ translate: false, translate_fast: true });
  });

  test("picking a speed remembers it, picking off keeps the speed", () => {
    expect(chooseTranslate({ translate: "off", lastSpeed: "accurate" }, "fast")).toEqual({ translate: "fast", lastSpeed: "fast" });
    expect(chooseTranslate({ translate: "fast", lastSpeed: "fast" }, "off")).toEqual({ translate: "off", lastSpeed: "fast" });
  });

  test("each choice says what it does and with which model", () => {
    const none = { horizontalModel: "", translateModel: "", translateModelFast: "", translateModelOther: "" };
    const c = translateChoices(none, null);
    expect(c.map((x) => x.value)).toEqual(["off", "accurate", "fast"]);
    expect(c[0].detail).toBe("글만 읽어 저장합니다");
    expect(c[1].detail).toContain("Hy-MT3");
    expect(c[1].detail).toContain("20GB");
    expect(c[2].detail).toContain("gemma4");
    const picked = translateChoices({ ...none, translateModel: "qwen3:8b" }, [{ name: "qwen3:8b", size: 5.2e9, vision: false }]);
    expect(picked[1].detail).toContain("qwen3:8b");
    expect(picked[1].detail).toContain("5.2GB");
  });
});

describe("start button", () => {
  test("blocked while the check runs, with the reason", () => {
    expect(startBlock({ ready: null, items: 3, busy: false })).toBe("준비 상태를 확인하는 중입니다");
  });

  test("blocked when something needed is missing, naming it", () => {
    const why = startBlock({ ready: false, items: 3, busy: false, missing: "가로 글 읽기" });
    expect(why).toContain("가로 글 읽기");
  });

  test("blocked without images", () => {
    expect(startBlock({ ready: true, items: 0, busy: false })).toBe("먼저 이미지를 넣으세요");
  });

  test("open when ready with images", () => {
    expect(startBlock({ ready: true, items: 2, busy: false })).toBe("");
  });

  test("blocked during a run", () => {
    expect(startBlock({ ready: true, items: 2, busy: true })).toBe("작업이 끝난 뒤에 시작할 수 있습니다");
  });
});

describe("what the picture area shows", () => {
  test("the setup screen: not ready and no images", () => {
    expect(stageMode(false, 0)).toBe("setup");
  });

  test("not ready but images were added: the pages, the start button says why it is blocked", () => {
    expect(stageMode(false, 2)).toBe("page");
  });

  test("ready or still checking without images: the drop area with the short guide", () => {
    expect(stageMode(true, 0)).toBe("empty");
    expect(stageMode(null, 0)).toBe("empty");
  });
});

describe("check rows", () => {
  const row = (kind: CheckRow["kind"], title: string): CheckRow => ({ kind, title, detail: "", commands: [] });

  test("what needs doing comes first, worst first; ready rows are counted apart", () => {
    const s = splitChecks([row("ok", "Ollama"), row("opt", "c"), row("warn", "b"), row("bad", "a"), row("off", "d"), row("ok", "e")]);
    expect(s.need.map((r) => r.title)).toEqual(["a", "b", "d", "c"]);
    expect(s.ok.map((r) => r.title)).toEqual(["Ollama", "e"]);
    expect(s.must?.title).toBe("a");
  });

  test("nothing missing: no row to fix", () => {
    expect(splitChecks([row("ok", "Ollama")]).must).toBeUndefined();
  });

  test("what blocks reading: the first missing row, else what the engine said (a save folder on another PC has no row)", () => {
    expect(missingReason([row("ok", "Ollama"), row("bad", "가로 글 읽기")], ["x"])).toBe("가로 글 읽기");
    expect(missingReason([row("ok", "Ollama"), row("opt", "c")], ["출력 폴더는 이 PC 안이어야 한다: y"])).toBe("출력 폴더는 이 PC 안이어야 한다: y");
    expect(missingReason([row("ok", "Ollama")], [])).toBe("필요한 모델");
  });
});

describe("text under its translation", () => {
  test("paragraph by paragraph when both have the same number", () => {
    expect(pairParagraphs("A\nB\n\nC", "가\n\n다")).toEqual([{ o: "A\nB", k: "가" }, { o: "C", k: "다" }]);
  });

  test("different numbers of paragraphs: no pairing (the two are shown one after the other)", () => {
    expect(pairParagraphs("A\n\nB", "가나")).toBeNull();
  });

  test("one paragraph each: the whole paragraph under the whole translation, never line by line (the engine translates a paragraph as one piece, so its lines need not match)", () => {
    expect(pairParagraphs("A\nB", "나\n가")).toEqual([{ o: "A\nB", k: "나\n가" }]);
    expect(pairParagraphs("A\nB\nC", "가\n나")).toEqual([{ o: "A\nB\nC", k: "가\n나" }]);
  });

  test("no translation yet: the paragraphs alone", () => {
    expect(pairParagraphs("A\n\n\nB", "")).toEqual([{ o: "A", k: "" }, { o: "B", k: "" }]);
  });
});
