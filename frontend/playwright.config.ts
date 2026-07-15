import { defineConfig } from "@playwright/test";

// 自動啟動後端(8000)與前端(5173)，跑完自動關閉；已在跑則沿用。
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  // 真模型 RAG（嵌入+重排走遠端 GPU）單次問答約 7~10 秒，斷言逾時需大於此
  expect: { timeout: 20_000 },
  use: {
    baseURL: "http://127.0.0.1:5173",
    trace: "on-first-retry",
    screenshot: "only-on-failure",
    launchOptions: { args: ["--no-sandbox", "--disable-dev-shm-usage"] },
  },
  reporter: [["list"]],
  webServer: [
    {
      command:
        "cd ../backend && ../.venv/bin/uvicorn app.main:app --port 8000 --log-level info",
      url: "http://127.0.0.1:8000/api/health",
      reuseExistingServer: true,
      timeout: 60_000,
    },
    {
      command: "vite --port 5173 --host 127.0.0.1",
      url: "http://127.0.0.1:5173",
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
});
