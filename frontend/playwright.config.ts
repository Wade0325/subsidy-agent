import path from "node:path";
import { defineConfig, devices } from "@playwright/test";
import { findPython } from "./recordings/lib/python.js";

const REPO_ROOT = path.resolve(import.meta.dirname, "..");
const PORT = 5179;
const BACKEND_PORT = 8179;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: "list",
  expect: { timeout: 10_000 },
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    timezoneId: "Asia/Taipei",
    locale: "zh-TW",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  // 兩個都不用 url 等：另一份 checkout 先占了埠也會有回應，測到的會是那邊的程式
  webServer: [
    {
      // 真的後端，LLM 是假的，法規索引建在 test-results/（每次開跑時 Playwright 會先清空它）
      command: `"${findPython(REPO_ROOT)}" -m tools.recording_app --port ${BACKEND_PORT} --data frontend/test-results/app-${Date.now()}`,
      cwd: REPO_ROOT,
      wait: { stderr: /Uvicorn running on/ },
      timeout: 120_000,
      env: { PYTHONIOENCODING: "utf-8" },
    },
    {
      command: `node node_modules/vite/bin/vite.js --host 127.0.0.1 --port ${PORT} --strictPort`,
      wait: { stdout: /ready in/ },
      timeout: 120_000,
      env: { VITE_PROXY_TARGET: `http://127.0.0.1:${BACKEND_PORT}` },
    },
  ],
});
