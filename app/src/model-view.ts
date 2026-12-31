// The "읽기·번역 모델" part of the start screen: one menu per slot, filled from the engine's check.
import { $ } from "./dom";
import { DEFAULT_MODEL, NO_PICKS, modelGroups, modelNotes, type Installed, type Memory, type ModelSlot } from "./models";
import { prefs, savePrefs } from "./prefs";
import { modelName } from "./screen";

const MENU: Record<ModelSlot, string> = {
  horizontalModel: "model-horizontal", translateModel: "model-translate",
  translateModelFast: "model-fast", translateModelOther: "model-other",
};
const SLOTS = Object.keys(MENU) as ModelSlot[];
let list: Installed[] | null = null;
let pc: Memory = { ram: 0, vram: 0 };

/** After each check: the models installed now (null: Ollama did not answer) and this PC's memory. */
export function showModels(installed: Installed[] | null, memory: Memory) {
  list = installed;
  pc = memory;
  draw();
}

function draw() {
  $("models-lede").textContent = (list ? "이 PC 의 Ollama 에 설치된 모델 중에서 고릅니다. " : "Ollama 를 켜고 다시 점검하면 설치된 모델이 나옵니다. ")
    + "세로 글은 PaddleOCR-VL 1.5, 반복 루프 대체는 PP-OCRv5 로 고정입니다.";
  for (const slot of SLOTS) {
    const menu = $<HTMLSelectElement>(MENU[slot]);
    menu.replaceChildren(...modelGroups(slot, prefs[slot], list).flatMap((g) => {
      const options = g.options.map((o) => {
        const id = o.value || DEFAULT_MODEL[slot];
        const opt = new Option(id ? o.label.replace(id, modelName(id)) : o.label, o.value);
        if (id) opt.title = id;
        return opt;
      });
      if (!g.label) return options;
      const group = document.createElement("optgroup");
      group.label = g.label;
      group.append(...options);
      return [group];
    }));
    menu.value = prefs[slot];
    const notes = modelNotes(prefs[slot] || DEFAULT_MODEL[slot], slot === "horizontalModel", list, pc);
    const note = $(`${MENU[slot]}-note`);
    note.textContent = notes.map((n) => `${n.text}.`).join(" ");
    note.classList.toggle("warn", notes.some((n) => n.warn));
  }
  $<HTMLButtonElement>("models-reset").disabled = SLOTS.every((s) => !prefs[s]);
}

/** changed: called after a pick or a reset was saved. */
export function initModels(changed: () => void) {
  for (const slot of SLOTS) {
    const menu = $<HTMLSelectElement>(MENU[slot]);
    menu.addEventListener("change", () => { prefs[slot] = menu.value; done(); });
  }
  $("models-reset").addEventListener("click", () => { Object.assign(prefs, NO_PICKS); done(); });
  const done = () => { savePrefs(); draw(); changed(); };
  draw();
}
