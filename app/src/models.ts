// Which models the user can pick and what to say about them. Pure, tested in models.test.ts.

export interface Installed { name: string; size: number; vision: boolean | null } // bytes, 0: unknown; null: unknown
export interface Memory { ram: number; vram: number } // bytes, 0: unknown
export type ModelSlot = "horizontalModel" | "translateModel" | "translateModelFast" | "translateModelOther";
export type ModelPicks = Record<ModelSlot, string>; // "" = the default

/** The engine's defaults (local_ocr/settings.py; tests/test_models.py compares them). "Other" follows translateModel. */
export const DEFAULT_MODEL: ModelPicks = {
  horizontalModel: "qwen2.5vl:7b", translateModel: "hf.co/tencent/Hy-MT3-30B-A3B-GGUF:Q4_K_M",
  translateModelFast: "gemma4:latest", translateModelOther: "",
};
export const NO_PICKS: ModelPicks = { horizontalModel: "", translateModel: "", translateModelFast: "", translateModelOther: "" };

interface Option { value: string; label: string }

/** The menu of one slot: the default (and a picked model that is not in the list) on top, then the installed models. */
export function modelGroups(slot: ModelSlot, picked: string, installed: Installed[] | null): { label: string; options: Option[] }[] {
  const has = (name: string) => !installed || installed.some((m) => m.name === name);
  const standard = DEFAULT_MODEL[slot];
  const top = [{
    value: "",
    label: standard ? `${standard} (기본값${has(standard) ? "" : ", 설치 안 됨"})` : "'언어에 맞게' 모델과 같게 (기본값)",
  }];
  if (picked && !installed?.some((m) => m.name === picked)) {
    top.push({ value: picked, label: installed ? `${picked} (설치 안 됨)` : picked });
  }
  const options = (models: Installed[]) => models.filter((m) => m.name !== standard)
    .map((m) => ({ value: m.name, label: m.size ? `${m.name} (${(m.size / 1e9).toFixed(1)}GB)` : m.name }));
  const all = installed ?? [];
  const groups = slot === "horizontalModel"
    ? [{ label: "비전 모델", options: options(all.filter((m) => m.vision)) },
      { label: "비전 기능이 없거나 확인하지 못한 모델", options: options(all.filter((m) => !m.vision)) }]
    : [{ label: "설치된 모델", options: options(all) }];
  return [{ label: "", options: top }, ...groups.filter((g) => g.options.length)];
}

const gib = (bytes: number) => `${Math.round(bytes / 2 ** 30)}GB`;

/** What to know before using an installed model. Nothing here blocks a run. A model needs about 10% more memory than its
 * file, and about 30% of the RAM is taken by the system and other programs. */
export function modelNotes(name: string, reads: boolean, installed: Installed[] | null, pc: Memory): { warn: boolean; text: string }[] {
  const m = installed?.find((x) => x.name === name);
  if (!m) return [];
  const notes = [];
  if (reads && m.vision === false) notes.push({ warn: true, text: "비전 기능이 없는 모델이라 이미지를 읽지 못합니다. 다른 모델을 고르세요" });
  if (reads && m.vision === null) notes.push({ warn: true, text: "비전 기능이 있는지 확인하지 못했습니다. 없는 모델이면 이미지를 읽지 못합니다" });
  const need = m.size * 1.1;
  if (pc.ram && need > pc.vram + pc.ram * 0.7) {
    const have = [pc.vram ? `VRAM ${gib(pc.vram)}` : "", `RAM ${gib(pc.ram)}`].filter(Boolean).join(", ");
    notes.push({ warn: true, text: `모델(${(m.size / 1e9).toFixed(1)}GB)이 이 PC 의 메모리(${have})에 비해 너무 커서 올리지 못하거나 PC 가 크게 느려질 수 있습니다` });
  } else if (pc.vram && need > pc.vram) {
    notes.push({ warn: false, text: `VRAM(${gib(pc.vram)})에 다 들어가지 않아 CPU 도 함께 쓰므로 느립니다` });
  }
  return notes;
}

export function directionHint(direction: string, picks: ModelPicks): string {
  const model = picks.horizontalModel || DEFAULT_MODEL.horizontalModel;
  if (direction === "horizontal") return `모두 가로 글로 보고 ${model} 로 읽습니다.`;
  if (direction === "vertical") return "모두 세로 글로 보고 PaddleOCR-VL 로 읽습니다.";
  return `이미지마다 방향을 먼저 가릅니다. 세로·섞임은 PaddleOCR-VL, 가로는 ${model} 로 읽습니다.`;
}

export function speedHint(fast: boolean, picks: ModelPicks): string {
  const { translateModel: main, translateModelFast: small, translateModelOther: other } = picks;
  if (fast) return small ? `모든 언어를 ${small} 로 번역합니다.` : "모든 언어를 작은 gemma4:latest 로 빠르게 번역합니다. 뜻이 틀리는 곳이 더 많습니다.";
  if (other && other !== (main || DEFAULT_MODEL.translateModel)) {
    return `영어·일본어·중국어는 ${main || DEFAULT_MODEL.translateModel}, 그 밖의 언어는 ${other} 로 번역합니다.`;
  }
  return main ? `모든 언어를 ${main} 로 번역합니다.` : "모든 언어를 번역 전용 Hy-MT3-30B 로 번역합니다. 크고 느립니다(메모리 약 20 GB).";
}
