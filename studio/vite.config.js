import { defineConfig } from "vite";
import tailwind from "@tailwindcss/vite";
import { fileURLToPath } from "node:url";

const local = (path) => fileURLToPath(new URL(path, import.meta.url));

export default defineConfig(({ mode }) => ({
  root: "src",
  base: "./",
  plugins: [tailwind()],
  esbuild: { jsx: "automatic" },
  resolve: {
    alias: {
      "@": local("./src"),
      "studio-workspace": local(
        mode === "web" ? "./src/editor.jsx" : "./src/review.jsx",
      ),
    },
  },
  build: {
    outDir: local(
      mode === "web" ? "./dist" : "../kara-previwer/kara_previwer/web",
    ),
    assetsDir: "ui",
    emptyOutDir: true,
  },
}));
