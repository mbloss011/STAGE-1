import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = process.env.AISTACK_API ?? "http://127.0.0.1:8770";

export default defineConfig({
  plugins: [react()],
  build: { outDir: "../backend/aistack/web/static", emptyOutDir: true, chunkSizeWarningLimit: 1200 },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: api, changeOrigin: true },
      "/ws": { target: api.replace(/^http/, "ws"), ws: true, changeOrigin: true },
    },
  },
});
