// Zoom of the big picture, as numbers only: the fit scale, the −/+ steps, Ctrl+wheel, and where to scroll so the point
// under the cursor stays put. The DOM side is zoom-view.ts.
type Size = { w: number; h: number };
/** scale = shown size / real size; x, y = how far the box is scrolled */
export type View = { scale: number; x: number; y: number };

export const MIN_SCALE = 0.05;
export const MAX_SCALE = 8;
const STEPS = [0.05, 0.1, 0.25, 0.33, 0.5, 0.67, 0.75, 1, 1.25, 1.5, 2, 3, 4, 6, 8];
const clamp = (s: number) => Math.min(MAX_SCALE, Math.max(MIN_SCALE, s));

/** The whole picture in the box, never bigger than its real size. */
export function fitScale(img: Size, box: Size) {
  if (!img.w || !img.h || !box.w || !box.h) return 1;
  return Math.min(1, box.w / img.w, box.h / img.h);
}

/** The next step up (dir 1) or down (-1) from any scale. */
export function stepScale(s: number, dir: 1 | -1) {
  const next = dir > 0 ? STEPS.find((x) => x > s + 1e-6) : [...STEPS].reverse().find((x) => x < s - 1e-6);
  return next ?? (dir > 0 ? MAX_SCALE : MIN_SCALE);
}

/** Ctrl+wheel: smooth, so a touchpad and a wheel both feel right; up zooms in. */
export function wheelScale(s: number, deltaY: number) {
  return clamp(s * Math.exp(-deltaY * 0.002));
}

/** Zoom to `scale`, keeping the picture point under `at` (box coordinates) under it. A picture smaller than the box
 * sits centred, so its offset counts. */
export function zoomAt(v: View, img: Size, box: Size, scale: number, at: { x: number; y: number }): View {
  const axis = (scroll: number, len: number, boxLen: number, c: number) => {
    const before = Math.max(0, (boxLen - len * v.scale) / 2);
    const p = (scroll + c - before) / v.scale; // picture point under the cursor
    const after = Math.max(0, (boxLen - len * scale) / 2);
    const max = Math.max(0, len * scale - boxLen);
    return Math.min(max, Math.max(0, p * scale + after - c));
  };
  return { scale, x: axis(v.x, img.w, box.w, at.x), y: axis(v.y, img.h, box.h, at.y) };
}

export const percent = (s: number) => `${Math.round(s * 100)}%`;
