import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [tailwindcss()],
  server: {
    // 本機開發：/api 轉發到 FastAPI，避免跨域
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
