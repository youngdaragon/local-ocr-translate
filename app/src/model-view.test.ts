/// <reference types="vite/client" />
import page from "../index.html?raw";
import type { Installed } from "./models";

const LIST: Installed[] = [
  { name: "qwen2.5vl:7b", size: 6e9, vision: true }, { name: "eye:7b", size: 6e9, vision: true },
  { name: "text:4b", size: 3e9, vision: false },
];
const PC = { ram: 32 * 2 ** 30, vram: 8 * 2 ** 30 };
const select = (id: string) => document.getElementById(id) as HTMLSelectElement;
function pick(id: string, value: string) {
  select(id).value = value;
  select(id).dispatchEvent(new Event("change"));
}

/** The page as after starting the app: modules loaded anew, local storage kept. */
async function openWindow(changed = () => {}) {
  vi.resetModules();
  document.body.innerHTML = new DOMParser().parseFromString(page, "text/html").body.innerHTML;
  const prefs = await import("./prefs");
  const view = await import("./model-view");
  view.initModels(changed);
  return { ...prefs, ...view };
}
beforeEach(() => localStorage.clear());

test("first start: the defaults are selected and the engine gets no model option", async () => {
  const w = await openWindow();
  w.showModels(LIST, PC);
  expect(["model-horizontal", "model-translate", "model-fast", "model-other"].map((id) => select(id).value)).toEqual(["", "", "", ""]);
  expect(w.engineSettings()).toMatchObject({ horizontal_model: "", translate_model: "", translate_model_fast: "", translate_model_other: "" });
  expect((document.getElementById("models-reset") as HTMLButtonElement).disabled).toBe(true);
});

test("picked models reach the engine and are still picked after a restart", async () => {
  const changed = vi.fn();
  let w = await openWindow(changed);
  w.showModels(LIST, PC);
  pick("model-horizontal", "eye:7b");
  pick("model-translate", "text:4b");
  pick("model-fast", "eye:7b");
  pick("model-other", "qwen2.5vl:7b");
  expect(changed).toHaveBeenCalledTimes(4);
  w = await openWindow();
  expect(select("model-horizontal").value).toBe("eye:7b"); // before the list is there
  w.showModels(LIST, PC);
  expect(select("model-horizontal").value).toBe("eye:7b");
  expect(w.engineSettings()).toMatchObject({
    horizontal_model: "eye:7b", translate_model: "text:4b", translate_model_fast: "eye:7b", translate_model_other: "qwen2.5vl:7b",
  });
});

test("back to the defaults: only the models change, and that is kept too", async () => {
  const changed = vi.fn();
  let w = await openWindow(changed);
  w.prefs.outDir = "D:\\결과";
  w.showModels(LIST, PC);
  pick("model-horizontal", "eye:7b");
  pick("model-other", "text:4b");
  document.getElementById("models-reset")!.click();
  expect(changed).toHaveBeenCalledTimes(3);
  expect(select("model-horizontal").value).toBe("");
  w = await openWindow();
  expect(w.engineSettings()).toMatchObject({ horizontal_model: "", translate_model_other: "", out_dir: "D:\\결과" });
});

test("a warning shows under the model as soon as it is picked", async () => {
  const w = await openWindow();
  w.showModels(LIST, PC);
  const note = document.getElementById("model-horizontal-note")!;
  expect(note.textContent).toBe("");
  pick("model-horizontal", "text:4b");
  expect(note.textContent).toContain("비전 기능이 없");
  expect(note.classList.contains("warn")).toBe(true);
});

test("Ollama off: the picked models stay and the page says why there is no list", async () => {
  localStorage.setItem("local-ocr-prefs", JSON.stringify({ horizontalModel: "eye:7b" }));
  const w = await openWindow();
  w.showModels(null, PC);
  expect(select("model-horizontal").value).toBe("eye:7b");
  expect(document.getElementById("models-lede")!.textContent).toContain("Ollama 를 켜고");
  w.showModels(LIST, PC);
  expect(document.getElementById("models-lede")!.textContent).not.toContain("Ollama 를 켜고");
});
