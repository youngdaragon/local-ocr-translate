// What the window shows right now. One object, so every module sees the current values.
import { idleJob, type State } from "./state";

export const ui = {
  state: { items: [], job: idleJob() } as State,
  selected: "", // file
  follow: true, // during a run, show the page being read until the user picks one
  textView: "pair" as "pair" | "orig" | "tr",
  flowOverride: {} as Record<string, boolean>, // file -> vertical display chosen by the user
  images: new Map<string, string>(), // file -> data URL or "" (no preview) — previews only
  thumbs: new Map<string, string>(), // file -> small data URL for the list, "" while loading or when it failed
  ready: null as boolean | null, // the last check: null while it runs
  missing: "", // what blocks reading, in words
  expanded: false, // the status line shows its whole message
  zoom: { file: "", fit: true, scale: 1 }, // the big picture: fitted in its box, or at scale (page it belongs to)
};

export const busy = () => ui.state.job.phase === "running" || ui.state.job.phase === "stopping";
