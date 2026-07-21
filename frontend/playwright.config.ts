import { defineConfig } from "@playwright/test";

// 自動啟動後端(8000)與前端(5174)，跑完自動關閉；已在跑則沿用。
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  // 真模型 RAG（嵌入+重排走遠端 GPU ≈7~10s）＋ qwen3.7-plus 生成 ≈10~17s，
  // /api/chat 實測總延遲 20~27s，斷言逾時需大於此
  expect: { timeout: 45_000 },
  use: {
    baseURL: "http://127.0.0.1:5174",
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
      command: "vite --port 5174 --host 127.0.0.1",
      url: "http://127.0.0.1:5174",
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
});
