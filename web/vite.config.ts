import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "../src/ja/web/static", emptyOutDir: true,
    // Bit82 F4: framework code in its own cacheable chunks; the app
    // chunk stays the part that changes between Visaly builds.
    rollupOptions: { output: { manualChunks: {
      "vendor-react": ["react", "react-dom", "react-router-dom"],
      "vendor-motion": ["motion"],
    } } },
  },
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8765", ws: true, changeOrigin: false } },
  },
});
