import { defineConfig } from "vite";

// Tauri loads the built files from disk (frontendDist); the dev server is only for `tauri dev`.
// In dev the webview reads pages from this server, so the server sends the policy itself (Tauri's devCsp only
// covers files Tauri serves). Same rules as the build's CSP plus the dev server's websocket and Vite's injected styles.
const DEV_CSP = [
  "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", "img-src 'self' data:",
  "font-src 'self'", "connect-src ipc: http://ipc.localhost ws://127.0.0.1:5173", "object-src 'none'",
  "worker-src blob:", // Vite's reconnect worker
  "frame-src 'none'", "base-uri 'none'", "form-action 'none'",
].join("; ");

export default defineConfig({
  clearScreen: false,
  server: { port: 5173, strictPort: true, host: "127.0.0.1", headers: { "Content-Security-Policy": DEV_CSP } },
  build: { target: "es2022", outDir: "dist", emptyOutDir: true, assetsInlineLimit: 0 },
  test: { environment: "jsdom", globals: true },
});
