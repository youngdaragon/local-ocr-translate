/// <reference types="vite/client" />
// The window as drawn from ui: the start button and what the picture area shows (pure rules: screen.ts).
import page from "../index.html?raw";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn().mockResolvedValue("") }));

async function openWindow() {
  vi.resetModules();
  document.body.innerHTML = new DOMParser().parseFromString(page, "text/html").body.innerHTML;
  const { ui } = await import("./ui");
  const { addFiles } = await import("./state");
  const { render, clearPictures } = await import("./view");
  const { invoke } = await import("@tauri-apps/api/core");
  return { ui, render, clearPictures, invoke: vi.mocked(invoke), add: (files: string[]) => (ui.state = addFiles(ui.state, files)) };
}
const el = (id: string) => document.getElementById(id) as HTMLButtonElement;
beforeEach(() => localStorage.clear());

test("not ready, nothing added: the setup screen, and the start button is off with the reason", async () => {
  const w = await openWindow();
  w.ui.ready = false;
  w.ui.missing = "가로 글 읽기";
  w.render();
  expect(el("setup").hidden).toBe(false);
  expect(el("drop").hidden).toBe(true);
  expect(el("start").disabled).toBe(true);
  expect(el("start").title).toContain("가로 글 읽기");
});

test("not ready with images: the pages show, the status line says why reading cannot start", async () => {
  const w = await openWindow();
  w.ui.ready = false;
  w.ui.missing = "가로 글 읽기";
  w.add(["C:\\a\\p1.png"]);
  w.render();
  expect(el("setup").hidden).toBe(true);
  expect(el("page").hidden).toBe(false);
  expect(el("start").disabled).toBe(true);
  expect(el("progress-text").textContent).toContain("가로 글 읽기");
});

test("ready with images: the first page is shown and the start button is on", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  w.add(["C:\\a\\p1.png", "C:\\a\\p2.png"]);
  w.render();
  expect(el("start").disabled).toBe(false);
  expect(w.ui.selected).toBe("C:\\a\\p1.png");
  expect(document.querySelectorAll("#list .thumb")).toHaveLength(2);
});

test("ready, nothing added: the drop area with the three-step guide", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  w.render();
  expect(el("drop").hidden).toBe(false);
  expect(document.querySelectorAll(".guide li")).toHaveLength(3);
  expect(el("start").title).toBe("먼저 이미지를 넣으세요");
});

test("after a run, a new reason not to start shows in the status line, not only in the button's title", async () => {
  const w = await openWindow();
  w.ui.ready = false;
  w.ui.missing = "가로 글 읽기";
  w.add(["C:\\a\\p1.png"]);
  w.ui.state = { ...w.ui.state, job: { ...w.ui.state.job, phase: "finished" } };
  w.render();
  expect(el("progress-text").textContent).toContain("가로 글 읽기");
});

test("a page read to no text still offers its saved file", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  w.add(["C:\\a\\p1.png"]);
  w.ui.state.items[0] = { ...w.ui.state.items[0], status: "done", output: "C:\\out\\p1.txt", text: "" };
  w.render();
  expect(el("r-reveal").disabled).toBe(false);
});

test("moving to a page whose picture is still loading does not leave the previous page's picture", async () => {
  const w = await openWindow();
  const { invoke } = await import("@tauri-apps/api/core");
  w.ui.ready = true;
  w.add(["C:\\a\\p1.png", "C:\\a\\p2.png"]);
  w.ui.images.set("C:\\a\\p1.png", "data:image/png;base64,AAAA");
  w.render();
  expect(el("r-img").hidden).toBe(false);
  vi.mocked(invoke).mockReturnValueOnce(new Promise(() => {}));
  w.ui.selected = "C:\\a\\p2.png";
  w.render();
  expect(el("r-img").hidden).toBe(true);
});

test("a picture that fails late does not put its error under the page shown by then", async () => {
  const w = await openWindow();
  const { invoke } = await import("@tauri-apps/api/core");
  w.ui.ready = true;
  w.add(["C:\\a\\p1.png", "C:\\a\\p2.png"]);
  w.ui.images.set("C:\\a\\p1.png", "data:image/png;base64,AAAA");
  let fail = (_: Error) => {};
  vi.mocked(invoke).mockReturnValueOnce(new Promise((_, rej) => (fail = rej)));
  w.ui.selected = "C:\\a\\p2.png";
  w.render();
  w.ui.selected = "C:\\a\\p1.png";
  w.render();
  fail(new Error("gone"));
  await new Promise((r) => setTimeout(r, 0));
  expect(el("r-img-note").textContent).toBe("");
});

// a picture request the test answers later
function later() {
  let ok = (_: string) => {}, fail = (_: Error) => {};
  const p = new Promise<string>((res, rej) => ((ok = res), (fail = rej)));
  return { p, ok, fail };
}
const tick = () => new Promise((r) => setTimeout(r, 0));
const show = (w: Awaited<ReturnType<typeof openWindow>>, file: string) => { w.ui.selected = file; w.render(); };
const pages = (n: number) => Array.from({ length: n }, (_, i) => `C:\\a\\p${i + 1}.png`);

test("trimming the kept pictures never drops a page that is still loading", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  const f = pages(10);
  w.add(f);
  const b = later(), a = later();
  w.invoke.mockReturnValueOnce(b.p);
  show(w, f[1]); // p2 starts loading
  for (const x of f.slice(2)) w.ui.images.set(x, "data:image/png;base64,KEPT");
  w.invoke.mockReturnValueOnce(a.p);
  show(w, f[0]); // p1 starts loading
  show(w, f[1]); // back to p2, still loading
  a.ok("data:image/png;base64,P1");
  await tick();
  b.ok("data:image/png;base64,P2");
  await tick();
  expect(w.ui.images.get(f[1])).toBe("data:image/png;base64,P2");
  expect(el("r-img").hidden).toBe(false);
});

test("back on a page still loading: another page's picture error is not shown under it", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  const f = pages(2);
  w.add(f);
  const a = later();
  w.invoke.mockReturnValueOnce(a.p);
  show(w, f[0]);
  w.invoke.mockRejectedValueOnce(new Error("gone"));
  show(w, f[1]);
  await tick();
  expect(el("r-img-note").textContent).toContain("gone");
  show(w, f[0]);
  expect(el("r-img-note").textContent).toBe("");
});

test("a picture asked for before the list was cleared does not land on the same path added again", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  const f = pages(1);
  w.add(f);
  const old = later(), fresh = later();
  w.invoke.mockReturnValueOnce(old.p);
  w.render();
  w.ui.state = { items: [], job: w.ui.state.job };
  w.clearPictures();
  w.render();
  w.add(f);
  w.invoke.mockReturnValueOnce(fresh.p);
  w.render();
  fresh.ok("data:image/png;base64,NEW");
  await tick();
  old.ok("data:image/png;base64,OLD");
  await tick();
  expect(w.ui.images.get(f[0])).toBe("data:image/png;base64,NEW");
});

test("the kept pictures drop the one seen longest ago, not one just looked at again", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  const f = pages(9);
  w.add(f);
  for (const x of f.slice(0, 8)) w.ui.images.set(x, `data:image/png;base64,${x.length}`);
  show(w, f[0]); // seen again
  w.invoke.mockResolvedValueOnce("data:image/png;base64,P9");
  show(w, f[8]);
  await tick();
  expect(w.ui.images.has(f[0])).toBe(true);
  expect(w.ui.images.has(f[1])).toBe(false);
});

test("after a run that ended with an error, a new reason not to start still shows", async () => {
  const w = await openWindow();
  w.ui.ready = false;
  w.ui.missing = "출력 폴더는 이 PC 안이어야 한다";
  w.add(["C:\\a\\p1.png"]);
  w.ui.state = { ...w.ui.state, job: { ...w.ui.state.job, phase: "finished", unloadFailed: "qwen2.5vl:7b" } };
  w.render();
  expect(el("progress-text").textContent).toContain("출력 폴더는 이 PC 안이어야 한다");
});

test("redrawing the list keeps focus on the thumbnail that had it, not the page shown", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  const f = pages(2);
  w.add(f);
  w.render();
  (document.querySelectorAll<HTMLElement>("#list .thumb")[1]).focus();
  w.render();
  expect((document.activeElement as HTMLElement).title).toBe(f[1]);
});

test("pictures arriving late never push out the page being looked at", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  const f = pages(10);
  w.add(f);
  w.ui.images.set(f[0], "data:image/png;base64,P1");
  const waits = f.slice(1, 9).map(() => later());
  for (const [n, x] of f.slice(1, 9).entries()) { w.invoke.mockReturnValueOnce(waits[n].p); show(w, x); }
  show(w, f[0]);
  waits.forEach((d, n) => d.ok(`data:image/png;base64,L${n}`));
  await tick();
  expect(w.ui.images.has(f[0])).toBe(true);
});

test("after a run refused for not being ready, the current reason shows, not the old one", async () => {
  const w = await openWindow();
  w.ui.ready = false;
  w.ui.missing = "가로 글 읽기";
  w.add(["C:\\a\\p1.png"]);
  w.ui.state = { ...w.ui.state, job: { ...w.ui.state.job, phase: "finished", problems: ["Ollama 모델 없음: old"] } };
  w.render();
  expect(el("progress-text").textContent).toContain("가로 글 읽기");
});

test("moving to another page puts the picture back to fit in its box", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  const f = pages(2);
  w.add(f);
  w.render();
  w.ui.zoom = { file: f[0], fit: false, scale: 2 };
  w.render();
  expect(w.ui.zoom.fit).toBe(false);
  show(w, f[1]);
  expect(w.ui.zoom).toMatchObject({ file: f[1], fit: true });
  expect(el("zoom-fit").getAttribute("aria-pressed")).toBe("true");
});

test("clearing the list forgets the zoom, so the same file added again opens fitted", async () => {
  const w = await openWindow();
  w.ui.ready = true;
  const f = pages(1);
  w.add(f);
  w.render();
  w.ui.zoom = { file: f[0], fit: false, scale: 1.25 };
  w.ui.state = { items: [], job: w.ui.state.job };
  w.clearPictures();
  w.render();
  w.add(f);
  w.render();
  expect(w.ui.zoom).toMatchObject({ file: f[0], fit: true });
});

test("zoom buttons do nothing before the picture is measured (it would keep a scale chosen for nothing)", async () => {
  const w = await openWindow();
  const { initZoom } = await import("./zoom-view");
  initZoom();
  w.ui.ready = true;
  w.add(pages(1));
  w.render();
  el("zoom-in").click();
  expect(w.ui.zoom.fit).toBe(true);
});
