import { defineConfig } from "vite";

// During development (npm run dev) the page talks to the bridge (core/misplaced/server.py)
// through these proxies. After `npm run build`, the bridge serves web/dist itself.
const bridge = process.env.BRIDGE_URL || "http://localhost:8765";

export default defineConfig({
  server: {
    port: 5173,
    proxy: {
      "/api": bridge,
      "/data": bridge,
      "/ws": { target: bridge.replace(/^http/, "ws"), ws: true },
    },
  },
  // Spark ships its own WebAssembly and workers; let Vite serve them as they are
  optimizeDeps: { exclude: ["@sparkjsdev/spark"] },
  build: { target: "es2022", chunkSizeWarningLimit: 6000 },
});
