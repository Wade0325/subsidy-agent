import { defineConfig } from "@playwright/test";

// 自動啟動後端(8000)與前端(5174)，跑完自動關閉；已在跑則沿用。
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  // 真模型 RAG（嵌入+重排走遠端 GPU ≈7~10s）＋ qwen3.7-plus 生成 ≈10~17s，
  // 單輪 /api/chat 總延遲 20~27s；agentic 多步檢索（如「65歲以上」題會跑
  // 3~4 次工具呼叫）實測可達 40~45s，斷言逾時需留餘裕
  expect: { timeout: 60_000 },
  use: {
    baseURL: "http://127.0.0.1:5174",
    trace: "on-first-retry",
    screenshot: "only-on-failure",
    launchOptions: { args: ["--no-sandbox", "--disable-dev-shm-usage"] },
  },
  reporter: [["list"]],
  webServer: [
    {
      // RENT_RATE_LIMIT 放寬：整套 e2e 的問答請求會超過預設 10 則/5 分鐘，
      // 連跑兩輪必觸發限流罐頭回覆、引用斷言全滅（限流本身無測試依賴）
      command:
        "cd ../backend && RENT_RATE_LIMIT=1000 ../.venv/bin/uvicorn app.main:app --port 8000 --log-level info",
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
