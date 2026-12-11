import { fileURLToPath, URL } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vitest/config";
import { viteSingleFile } from "vite-plugin-singlefile";

const showcaseDescription = "An Agent Console demo for Actuary Valuation Kit. Explore recorded invented demo threads, evidence chips, approvals and waterfalls.";
const showcaseCsp = "default-src 'none'; connect-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; font-src data:; img-src data:; base-uri 'none'; form-action 'none'";

export default defineConfig(({ mode }) => ({
  base: "./",
  plugins: [react(), tailwindcss(), ...(mode === "showcase" ? [{
    name: "showcase-head",
    transformIndexHtml: (html: string) => html.replace("</title>", `</title>
    <meta name="claude:search" content="${showcaseDescription}">
    <meta http-equiv="Content-Security-Policy" content="${showcaseCsp}">`),
  }, viteSingleFile()] : [])],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: {
    outDir: mode === "showcase" ? "dist-showcase" : "../src/avk_agents/service/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 900,
    ...(mode === "showcase" ? { modulePreload: false } : {}),
  },
  server: { port: 5174, strictPort: true, proxy: { "/api": "http://127.0.0.1:8770" } },
  test: { include: ["src/**/*.test.{ts,tsx}"], environment: "node" },
}));
