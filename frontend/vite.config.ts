import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

export default defineConfig({
  plugins: [
    react(),
    {
      name: "release-desk",
      configResolved(config) {
        const python = process.env.WORKBENCH_PYTHON || (process.platform === "win32" ? "python" : "python3");
        execFileSync(python, [
          resolve(config.root, "../release-desk/build_public.py"),
          resolve(config.publicDir, "release-desk")
        ], { stdio: "inherit" });
      }
    }
  ],
  server: { proxy: { "/api": "http://127.0.0.1:8126" } },
  preview: { proxy: { "/api": "http://127.0.0.1:8126" } }
});
