// The picture's zoom: pure numbers (the DOM side is zoom-view.ts).
import { MAX_SCALE, MIN_SCALE, fitScale, percent, stepScale, wheelScale, zoomAt } from "./zoom";

describe("fitting the picture in its box", () => {
  test("a big picture shrinks to the tighter side", () => {
    expect(fitScale({ w: 2000, h: 1000 }, { w: 500, h: 500 })).toBe(0.25);
    expect(fitScale({ w: 1000, h: 2000 }, { w: 500, h: 500 })).toBe(0.25);
  });

  test("a small picture is not blown up", () => {
    expect(fitScale({ w: 100, h: 50 }, { w: 500, h: 500 })).toBe(1);
  });

  test("no size yet (picture or box not laid out): 1", () => {
    expect(fitScale({ w: 0, h: 0 }, { w: 500, h: 500 })).toBe(1);
    expect(fitScale({ w: 100, h: 100 }, { w: 0, h: 0 })).toBe(1);
  });
});

describe("the −/+ buttons and keys", () => {
  test("go to the next step up or down from any scale", () => {
    expect(stepScale(1, 1)).toBe(1.25);
    expect(stepScale(1, -1)).toBe(0.75);
    expect(stepScale(0.4, 1)).toBe(0.5);
    expect(stepScale(0.4, -1)).toBe(0.33);
  });

  test("stop at the ends", () => {
    expect(stepScale(MAX_SCALE, 1)).toBe(MAX_SCALE);
    expect(stepScale(MIN_SCALE, -1)).toBe(MIN_SCALE);
  });
});

describe("Ctrl+wheel", () => {
  test("wheel up zooms in, wheel down zooms out, within the limits", () => {
    expect(wheelScale(1, -100)).toBeGreaterThan(1);
    expect(wheelScale(1, 100)).toBeLessThan(1);
    expect(wheelScale(MAX_SCALE, -1000)).toBe(MAX_SCALE);
    expect(wheelScale(MIN_SCALE, 1000)).toBe(MIN_SCALE);
  });

  test("one notch up and one down come back to the same scale", () => {
    expect(wheelScale(wheelScale(1, -100), 100)).toBeCloseTo(1);
  });
});

describe("zooming keeps the point under the cursor in place", () => {
  const img = { w: 1000, h: 1000 }, box = { w: 400, h: 400 };

  test("zoomed picture: the same picture point stays under the cursor", () => {
    const v = zoomAt({ scale: 1, x: 100, y: 200 }, img, box, 2, { x: 50, y: 80 });
    // picture point under the cursor before: (150, 280); after: 150*2 - 50 = 250, 280*2 - 80 = 480
    expect(v).toEqual({ scale: 2, x: 250, y: 480 });
  });

  test("picture smaller than the box (centred) to bigger: measured from where it sits", () => {
    // at 0.2 the picture is 200px, centred with 100px on each side; the cursor at 200 is its middle (500)
    const v = zoomAt({ scale: 0.2, x: 0, y: 0 }, img, box, 1, { x: 200, y: 200 });
    expect(v).toEqual({ scale: 1, x: 300, y: 300 });
  });

  test("never scrolls past the edges", () => {
    const v = zoomAt({ scale: 2, x: 1600, y: 0 }, img, box, 0.5, { x: 390, y: 10 });
    expect(v).toEqual({ scale: 0.5, x: 100, y: 0 });
  });
});

test("the scale shown as a whole percent", () => {
  expect(percent(0.3333)).toBe("33%");
  expect(percent(1)).toBe("100%");
});

describe("a picture fitted below the usual smallest scale", () => {
  test("− and Ctrl+wheel down never zoom it in: the lower limit is the fit scale", () => {
    expect(stepScale(0.025, -1, 0.025)).toBe(0.025);
    expect(wheelScale(0.025, 100, 0.025)).toBe(0.025);
    expect(stepScale(0.025, 1, 0.025)).toBe(0.05);
  });
});

test("a scrollbar that appears while zooming (narrower box after) is taken into account", () => {
  // after: picture 397 wide in a box 385 wide (a vertical scrollbar took 15px): it can scroll 12px sideways
  const v = zoomAt({ scale: 0.09, x: 0, y: 0 }, { w: 3970, h: 8000 }, { w: 400, h: 400 }, 0.1, { x: 300, y: 10 }, { w: 385, h: 400 });
  expect(v.x).toBeGreaterThan(0);
  expect(v.x).toBeLessThanOrEqual(12);
});

test("− at the smallest step with a bigger fit stays there, never jumps up to the fit", () => {
  expect(stepScale(0.05, -1, 0.4)).toBe(0.05);
});
