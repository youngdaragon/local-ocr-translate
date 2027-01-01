// The big picture's zoom on screen: the −, %, +, 맞춤, 100% buttons, Ctrl+wheel at the cursor, dragging to move, and
// the keys +, −, 0. The numbers are in zoom.ts.
import { $ } from "./dom";
import { ui } from "./ui";
import { MAX_SCALE, MIN_SCALE, fitScale, percent, stepScale, wheelScale, zoomAt } from "./zoom";

const box = () => $("page-img");
const img = () => $<HTMLImageElement>("r-img");
const natural = () => ({ w: img().naturalWidth, h: img().naturalHeight });
const boxSize = () => ({ w: box().clientWidth, h: box().clientHeight });
// the box as a fitted picture sees it: without scrollbars, in whole pixels (one measure for the fit and the lower limit)
const fullBox = () => { const r = box().getBoundingClientRect(); return { w: Math.floor(r.width), h: Math.floor(r.height) }; };
const fitted = () => fitScale(natural(), fullBox());
const shownScale = () => (ui.zoom.fit ? fitted() : ui.zoom.scale);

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
  $<HTMLButtonElement>("zoom-out").disabled = s <= lowest() + 1e-6;
  $<HTMLButtonElement>("zoom-in").disabled = s >= MAX_SCALE;
}

// zoom input before this page's picture is shown and measured would keep a scale chosen for nothing (the hidden <img>
// may still hold the previous page's picture while this one loads)
// (naturalWidth keeps the old picture's width until the new one has loaded, hence complete)
const measured = () => !img().hidden && img().complete && natural().w > 0;
const lowest = () => Math.min(MIN_SCALE, fitted()); // the fit, if below 5%
const step = (dir: 1 | -1) => setScale(stepScale(shownScale(), dir, lowest()));

function setScale(scale: number, at?: { x: number; y: number }) {
  if (!measured()) return;
  const f = fitted();
  if (f < MIN_SCALE && scale <= f + 1e-6) return fit(); // down to a fit below 5% (the lower limit): fitted, so it follows the box
  const b = box();
  const from = { scale: shownScale(), x: b.scrollLeft, y: b.scrollTop };
  const before = boxSize();
  const c = at ?? { x: b.clientWidth / 2, y: b.clientHeight / 2 };
  ui.zoom = { ...ui.zoom, fit: false, scale };
  applyZoom(); // size first: a scrollbar may come or go and change the box
  applyZoom(zoomAt(from, natural(), before, scale, c, boxSize()));
  if (drag) drag = { ...drag, x: drag.lastX, y: drag.lastY, left: b.scrollLeft, top: b.scrollTop }; // zoomed mid-drag: go on from here
}

// a drag in progress: where it started (pointer and scroll) and where the pointer is now
let drag: { id: number; x: number; y: number; left: number; top: number; lastX: number; lastY: number } | null = null;

function fit() {
  if (!measured()) return;
  ui.zoom = { ...ui.zoom, fit: true };
  applyZoom({ x: 0, y: 0 });
}

/** The list was cleared: the same file added again starts fitted. */
export function forgetZoom() {
  ui.zoom = { file: "", fit: true, scale: 1 };
}

export function initZoom() {
  $("zoom-out").addEventListener("click", () => step(-1));
  $("zoom-in").addEventListener("click", () => step(1));
  $("zoom-fit").addEventListener("click", fit);
  $("zoom-100").addEventListener("click", () => setScale(1));
  img().addEventListener("load", () => applyZoom());
  // a fitted picture follows the box, and a zoomed one may start or stop overflowing it (drag on or off); on the next
  // frame, only when the box really changed size (resizing inside the observer's own callback makes it report a loop)
  let seen = "";
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => requestAnimationFrame(() => {
    const size = `${box().clientWidth}x${box().clientHeight}`;
    if (size === seen) return;
    seen = size;
    applyZoom();
  })).observe(box());

  // Ctrl+wheel zooms at the cursor; a plain wheel scrolls as usual
  box().addEventListener("wheel", (e) => {
    if (!e.ctrlKey) return;
    e.preventDefault();
    const r = box().getBoundingClientRect();
    setScale(wheelScale(shownScale(), e.deltaY * (e.deltaMode === 1 ? 33 : 1), lowest()), { x: e.clientX - r.left, y: e.clientY - r.top });
  }, { passive: false });

  // drag to move a picture bigger than the box (measured from where it started: scroll positions are whole pixels)
  box().addEventListener("pointerdown", (e) => {
    const b = box();
    if (e.button !== 0 || !b.classList.contains("pannable")) return;
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY, left: b.scrollLeft, top: b.scrollTop, lastX: e.clientX, lastY: e.clientY };
    b.setPointerCapture(e.pointerId);
    b.classList.add("panning");
    e.preventDefault();
  });
  box().addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    drag.lastX = e.clientX;
    drag.lastY = e.clientY;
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
  box().addEventListener("lostpointercapture", end);

  // keys: + and − step, 0 fits (plain keys only; not while typing, nor with the translation menu or the sheet open)
  document.addEventListener("keydown", (e) => {
    if (e.altKey || e.metaKey || e.ctrlKey || $("page").hidden || !$("sheet").hidden || !$("tr-menu").hidden) return;
    if ((e.target as HTMLElement).closest("input, select, textarea, .menu")) return;
    if (e.key === "+" || e.key === "=") step(1);
    else if (e.key === "-" || e.key === "_") step(-1);
    else if (e.key === "0") fit();
    else return;
    e.preventDefault();
  });
}
