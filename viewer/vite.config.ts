import { defineConfig } from "vite";

// Dev: `npm run dev` serves the app on :5173 and forwards the API to the Python server (python -m cadview).
export default defineConfig({
  base: "/",
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 4000, sourcemap: false },
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8765", changeOrigin: false } },
  },
});
