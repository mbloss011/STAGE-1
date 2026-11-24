import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = process.env.STAGE1_API ?? "http://127.0.0.1:8770";

export default defineConfig({
  plugins: [react()],
  test: { environment: "jsdom", setupFiles: ["./src/test-setup.ts"], include: ["src/**/*.test.{ts,tsx}"] },
  build: { outDir: "../backend/stage1/web/static", emptyOutDir: true, chunkSizeWarningLimit: 1200 },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: api, changeOrigin: true },
      "/ws": { target: api.replace(/^http/, "ws"), ws: true, changeOrigin: true },
    },
  },
});
