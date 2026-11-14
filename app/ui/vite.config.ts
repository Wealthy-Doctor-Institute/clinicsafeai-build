import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The engine serves dist/ at "/" (python -m app.engine --ui). In development, `npm run dev`
// proxies /v1 to an engine started separately: set ENGINE_PORT to the port it printed.
export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
    modulePreload: { polyfill: false },
  },
  server: {
    host: "127.0.0.1",
    proxy: { "/v1": `http://127.0.0.1:${process.env.ENGINE_PORT ?? "8765"}` },
  },
});
