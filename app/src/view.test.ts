/// <reference types="vite/client" />
// The window as drawn from ui: the start button and what the picture area shows (pure rules: screen.ts).
import page from "../index.html?raw";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn().mockResolvedValue("") }));

async function openWindow() {
  vi.resetModules();
  document.body.innerHTML = new DOMParser().parseFromString(page, "text/html").body.innerHTML;
  const { ui } = await import("./ui");
  const { addFiles } = await import("./state");
  const { render } = await import("./view");
  return { ui, render, add: (files: string[]) => (ui.state = addFiles(ui.state, files)) };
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
