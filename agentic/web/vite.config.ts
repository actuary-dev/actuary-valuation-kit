import { fileURLToPath, URL } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vitest/config";
import { viteSingleFile } from "vite-plugin-singlefile";

export default defineConfig(({ mode }) => ({
  base: "./",
  plugins: [react(), tailwindcss(), ...(mode === "showcase" ? [viteSingleFile()] : [])],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: {
    outDir: mode === "showcase" ? "dist-showcase" : "../src/avk_agents/service/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 900,
  },
  server: { port: 5174, strictPort: true, proxy: { "/api": "http://127.0.0.1:8770" } },
  test: { include: ["src/**/*.test.{ts,tsx}"], environment: "node" },
}));
