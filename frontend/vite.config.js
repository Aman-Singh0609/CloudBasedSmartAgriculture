import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The browser only ever talks to one origin. In development Vite serves the
// pages and forwards API calls to the Flask backend, so no CORS setup is
// needed and the session cookie behaves exactly as it does in production.
const BACKEND = process.env.VITE_BACKEND_URL || "http://127.0.0.1:5000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: BACKEND, changeOrigin: false },
      "/health": { target: BACKEND, changeOrigin: false },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    // Keep every script and stylesheet in external files so the backend's
    // strict Content-Security-Policy (no inline code) holds.
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
    target: "es2022",
    // three.js (WebGL renderer) is ~580 kB on its own; it is loaded lazily, only
    // on pages that show the 3D scene, so it never blocks the first paint.
    chunkSizeWarningLimit: 650,
    rolldownOptions: {
      output: {
        // React and the router change rarely: keep them in their own long-cached file.
        advancedChunks: {
          groups: [
            { name: "vendor", test: /node_modules[\\/](react|react-dom|react-router|react-router-dom|scheduler)[\\/]/ },
          ],
        },
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.js",
    css: false,
    restoreMocks: true,
  },
});
