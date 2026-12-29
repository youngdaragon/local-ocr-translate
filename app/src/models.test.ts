import {
  DEFAULT_MODEL, directionHint, modelGroups, modelNotes, speedHint, type Installed, type Memory,
} from "./models";

const GB = 1e9;
const Q = DEFAULT_MODEL.horizontalModel;
const LIST: Installed[] = [
  { name: "eye:7b", size: 6 * GB, vision: true }, { name: Q, size: 6 * GB, vision: true },
  { name: "text:4b", size: 3 * GB, vision: false }, { name: "old:1b", size: 0, vision: null },
];
const PC: Memory = { ram: 32 * 2 ** 30, vram: 8 * 2 ** 30 };
const PICKS = { horizontalModel: "", translateModel: "", translateModelFast: "", translateModelOther: "" };

test("reading: vision models first, the others in their own group, the default once and on top", () => {
  const g = modelGroups("horizontalModel", "", LIST);
  expect(g).toEqual([
    { label: "", options: [{ value: "", label: `${Q} (기본값)` }] },
    { label: "비전 모델", options: [{ value: "eye:7b", label: "eye:7b (6.0GB)" }] },
    { label: "비전 기능이 없거나 확인하지 못한 모델", options: [
      { value: "text:4b", label: "text:4b (3.0GB)" }, { value: "old:1b", label: "old:1b" }] },
  ]);
});

test("translation: every installed model in one group; 'other languages' follows the main model unless picked", () => {
  const g = modelGroups("translateModelOther", "", LIST);
  expect(g[0].options).toEqual([{ value: "", label: "'언어에 맞게' 모델과 같게 (기본값)" }]);
  expect(g[1]).toMatchObject({ label: "설치된 모델" });
  expect(g[1].options.map((o) => o.value)).toEqual(["eye:7b", Q, "text:4b", "old:1b"]);
});

test("a picked model that was removed since, and a default that is not installed, say so", () => {
  const [top] = modelGroups("translateModel", "gone:1b", LIST);
  expect(top.options).toEqual([
    { value: "", label: `${DEFAULT_MODEL.translateModel} (기본값, 설치 안 됨)` },
    { value: "gone:1b", label: "gone:1b (설치 안 됨)" },
  ]);
});

test("no list (Ollama is off): the picked model stays, nothing is said about being installed", () => {
  expect(modelGroups("horizontalModel", "eye:7b", null)).toEqual([
    { label: "", options: [{ value: "", label: `${Q} (기본값)` }, { value: "eye:7b", label: "eye:7b" }] },
  ]);
  expect(modelNotes("eye:7b", true, null, PC)).toEqual([]);
});

test("a model without vision is warned about for reading only", () => {
  expect(modelNotes("text:4b", true, LIST, PC)).toMatchObject([{ warn: true, text: expect.stringContaining("비전 기능이 없") }]);
  expect(modelNotes("old:1b", true, LIST, PC)).toMatchObject([{ warn: true, text: expect.stringContaining("확인하지 못했") }]);
  expect(modelNotes("text:4b", false, LIST, PC)).toEqual([]);
  expect(modelNotes("eye:7b", true, LIST, PC)).toEqual([]);
});

test("size is compared with this PC's memory: a note above the VRAM, a warning above VRAM and RAM together", () => {
  const notes = (size: number, pc: Memory) => modelNotes("m", false, [{ name: "m", size: size * GB, vision: false }], pc);
  expect(notes(6, PC)).toEqual([]);
  expect(notes(19.5, PC)).toMatchObject([{ warn: false, text: expect.stringContaining("느립니다") }]);
  expect(notes(40, PC)).toMatchObject([{ warn: true, text: expect.stringContaining("VRAM 8GB, RAM 32GB") }]);
  // the same 19.5GB model on other PCs
  expect(notes(19.5, { ram: 16 * 2 ** 30, vram: 8 * 2 ** 30 })[0].warn).toBe(true);
  expect(notes(19.5, { ram: 32 * 2 ** 30, vram: 24 * 2 ** 30 })).toEqual([]);
  // no graphics memory known: only the RAM counts; nothing known: nothing said
  expect(notes(6, { ram: 32 * 2 ** 30, vram: 0 })).toEqual([]);
  expect(notes(30, { ram: 32 * 2 ** 30, vram: 0 })[0].text).toContain("(RAM 32GB)");
  expect(notes(99, { ram: 0, vram: 0 })).toEqual([]);
  expect(notes(0, PC)).toEqual([]); // size unknown
});

test("the hints name the models in use", () => {
  expect(directionHint("auto", PICKS)).toContain(Q);
  expect(directionHint("horizontal", { ...PICKS, horizontalModel: "eye:7b" })).toBe("모두 가로 글로 보고 eye:7b 로 읽습니다.");
  expect(directionHint("vertical", PICKS)).toContain("PaddleOCR-VL");
  expect(speedHint(false, PICKS)).toContain("Hy-MT3-30B");
  expect(speedHint(true, PICKS)).toContain("gemma4:latest");
  expect(speedHint(true, { ...PICKS, translateModelFast: "f:1b" })).toBe("모든 언어를 f:1b 로 번역합니다.");
  expect(speedHint(false, { ...PICKS, translateModel: "a:1b" })).toBe("모든 언어를 a:1b 로 번역합니다.");
  expect(speedHint(false, { ...PICKS, translateModelOther: "b:1b" }))
    .toBe(`영어·일본어·중국어는 ${DEFAULT_MODEL.translateModel}, 그 밖의 언어는 b:1b 로 번역합니다.`);
});
