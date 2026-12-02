import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  // 统一入口按 /video-analysis/ 前缀提供服务；直连 18080 时由 nginx 转到该前缀
  base: process.env.VITE_BASE || "/",
  plugins: [vue()],
  server: {
    port: 15173,
    proxy: {
      "/api": {
        target: process.env.VITE_API_PROXY || "http://127.0.0.1:18000",
        changeOrigin: true,
      },
    },
  },
  build: {
    chunkSizeWarningLimit: 1200,
  },
});
