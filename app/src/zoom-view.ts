// The big picture's zoom on screen: the −, %, +, 맞춤, 100% buttons, Ctrl+wheel at the cursor, dragging to move, and
// the keys +, −, 0. The numbers are in zoom.ts.
import { $ } from "./dom";
import { ui } from "./ui";
import { MAX_SCALE, MIN_SCALE, fitScale, percent, stepScale, wheelScale, zoomAt } from "./zoom";

const box = () => $("page-img");
const img = () => $<HTMLImageElement>("r-img");
const natural = () => ({ w: img().naturalWidth, h: img().naturalHeight });
const boxSize = () => ({ w: box().clientWidth, h: box().clientHeight });
const shownScale = () => (ui.zoom.fit ? fitScale(natural(), boxSize()) : ui.zoom.scale);

/** Called whenever a page is drawn: another page starts fitted in the box. */
export function zoomForPage(file: string) {
  if (ui.zoom.file !== file) {
    ui.zoom = { file, fit: true, scale: 1 };
    box().scrollTo?.(0, 0);
  }
  applyZoom();
}

/** Size the picture for the current zoom and update the buttons; optionally scroll to (x, y). */
export function applyZoom(scroll?: { x: number; y: number }) {
  const s = shownScale();
  const n = natural();
  const i = img();
  i.style.width = n.w ? `${Math.floor(n.w * s)}px` : ""; // whole pixels: a fitted picture never brings up scrollbars
  i.style.height = n.h ? `${Math.floor(n.h * s)}px` : "";
  i.style.visibility = n.w ? "" : "hidden"; // not at its real size for a moment before it is measured
  const b = box();
  if (scroll) {
    b.scrollLeft = scroll.x;
    b.scrollTop = scroll.y;
  }
  b.classList.toggle("pannable", b.scrollWidth > b.clientWidth + 1 || b.scrollHeight > b.clientHeight + 1);
  $("zoom-pct").textContent = n.w ? percent(s) : "";
  $("zoom-fit").setAttribute("aria-pressed", String(ui.zoom.fit));
  $("zoom-100").setAttribute("aria-pressed", String(!ui.zoom.fit && ui.zoom.scale === 1));
  $<HTMLButtonElement>("zoom-out").disabled = s <= MIN_SCALE;
  $<HTMLButtonElement>("zoom-in").disabled = s >= MAX_SCALE;
}

function setScale(scale: number, at?: { x: number; y: number }) {
  const b = box();
  const v = zoomAt({ scale: shownScale(), x: b.scrollLeft, y: b.scrollTop }, natural(), boxSize(), scale,
    at ?? { x: b.clientWidth / 2, y: b.clientHeight / 2 });
  ui.zoom = { ...ui.zoom, fit: false, scale };
  applyZoom(v);
}

function fit() {
  ui.zoom = { ...ui.zoom, fit: true };
  applyZoom({ x: 0, y: 0 });
}

export function initZoom() {
  $("zoom-out").addEventListener("click", () => setScale(stepScale(shownScale(), -1)));
  $("zoom-in").addEventListener("click", () => setScale(stepScale(shownScale(), 1)));
  $("zoom-fit").addEventListener("click", fit);
  $("zoom-100").addEventListener("click", () => setScale(1));
  img().addEventListener("load", () => applyZoom());
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => ui.zoom.fit && applyZoom()).observe(box());

  // Ctrl+wheel zooms at the cursor; a plain wheel scrolls as usual
  box().addEventListener("wheel", (e) => {
    if (!e.ctrlKey) return;
    e.preventDefault();
    const r = box().getBoundingClientRect();
    setScale(wheelScale(shownScale(), e.deltaY * (e.deltaMode === 1 ? 33 : 1)), { x: e.clientX - r.left, y: e.clientY - r.top });
  }, { passive: false });

  // drag to move a picture bigger than the box
  let drag: { id: number; x: number; y: number; left: number; top: number } | null = null;
  box().addEventListener("pointerdown", (e) => {
    const b = box();
    if (e.button !== 0 || !b.classList.contains("pannable")) return;
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY, left: b.scrollLeft, top: b.scrollTop };
    b.setPointerCapture(e.pointerId);
    b.classList.add("panning");
    e.preventDefault();
  });
  box().addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    box().scrollLeft = drag.left - (e.clientX - drag.x);
    box().scrollTop = drag.top - (e.clientY - drag.y);
  });
  const end = (e: PointerEvent) => {
    if (!drag || e.pointerId !== drag.id) return;
    drag = null;
    box().classList.remove("panning");
  };
  box().addEventListener("pointerup", end);
  box().addEventListener("pointercancel", end);

  // keys: + and − step, 0 fits (not while typing, nor with the sheet open)
  document.addEventListener("keydown", (e) => {
    if (e.altKey || e.metaKey || $("page").hidden || !$("sheet").hidden) return;
    if ((e.target as HTMLElement).closest("input, select, textarea")) return;
    if (e.key === "+" || e.key === "=") setScale(stepScale(shownScale(), 1));
    else if (e.key === "-" || e.key === "_") setScale(stepScale(shownScale(), -1));
    else if (e.key === "0") fit();
    else return;
    e.preventDefault();
  });
}
