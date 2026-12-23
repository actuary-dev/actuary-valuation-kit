import { fileURLToPath, URL } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";
import { mockAssistant } from "./mock/assistant";

const studio = process.env.AVK_STUDIO ?? "http://127.0.0.1:8765";

// The build goes into the Python package, which serves it with the API.
export default defineConfig(({ mode }) => ({
  plugins: [react(), tailwindcss(), ...(mode === "mock" ? [mockAssistant(studio)] : [])],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: {
    outDir: "../src/avk/ui/studio/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 900,
  },
  // The plain names come from the engine's vocabulary, outside this folder.
  server: { port: 5173, fs: { allow: [".."] }, proxy: { "/api": studio } },
  test: { environment: "jsdom" },
}) as never);
