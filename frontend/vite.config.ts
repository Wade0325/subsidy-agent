import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";
import { configDefaults } from "vitest/config";

export default defineConfig({
  plugins: [tailwindcss()],
  server: {
    port: 5174,
    // 綁 0.0.0.0（含 IPv4），dev container 的 port forwarding 才轉得進來
    host: true,
    // 本機開發：/api 轉發到 FastAPI，避免跨域
    proxy: { "/api": process.env.VITE_PROXY_TARGET || "http://127.0.0.1:8000" },
  },
  test: {
    env: { TZ: "Asia/Taipei" },
    exclude: [...configDefaults.exclude, "e2e/**"],
  },
});
