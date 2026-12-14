import { defineConfig } from "vite";
export default defineConfig({
  publicDir: "../assets/brand",
  build: {
    outDir: "../backend/snowfoxcut/static",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    rollupOptions: {
      output: { entryFileNames: "app.js", assetFileNames: "style[extname]" },
    },
  },
});
