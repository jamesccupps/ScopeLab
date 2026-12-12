import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: `npm run dev` proxies /api to the console container on 127.0.0.1:3090.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 1500 },
  server: {
    port: 5193,
    proxy: { "/api": { target: "http://localhost:3090", changeOrigin: true } },
  },
});
