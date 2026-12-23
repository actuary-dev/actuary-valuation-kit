import { fileURLToPath, URL } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";

// The build goes into the Python package, which serves it with the API.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: {
    outDir: "../src/avk/ui/studio/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 900,
  },
  // The plain names come from the engine's vocabulary, outside this folder.
  server: { port: 5173, fs: { allow: [".."] }, proxy: { "/api": "http://127.0.0.1:8765" } },
  test: { environment: "jsdom" },
} as never);
