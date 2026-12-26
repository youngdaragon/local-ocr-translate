// What the window shows right now. One object, so every module sees the current values.
import { idleJob, type State } from "./state";

export const ui = {
  state: { items: [], job: idleJob() } as State,
  selected: "", // file
  flowOverride: {} as Record<string, boolean>, // file -> vertical display chosen by the user
  images: new Map<string, string>(), // file -> data URL or "" (no preview) — previews only
};

export const busy = () => ui.state.job.phase === "running" || ui.state.job.phase === "stopping";
