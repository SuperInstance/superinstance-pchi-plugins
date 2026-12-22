import { defineConfig } from "vite";

export default defineConfig({
  ssr: { noExternal: ["quilt-canvas"] }, // it is TypeScript source, so the tests bundle it too
  build: { target: "es2022", assetsInlineLimit: 0, outDir: "../pchi_quilt_companion/web", emptyOutDir: true },
  server: { proxy: { "/api": "http://127.0.0.1:3200" } },
});
