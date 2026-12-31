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
