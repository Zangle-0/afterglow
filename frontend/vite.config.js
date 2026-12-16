import { defineConfig } from "vite";

// Same-origin in production: FastAPI serves the built files from
// afterglow/static. During development Vite proxies API/media traffic
// to the local backend so frontend code only ever uses relative paths.
// JSX is transformed by Vite's built-in esbuild (automatic runtime),
// so no Babel/plugin chain is needed in the build.
export default defineConfig({
  esbuild: {
    jsx: "automatic",
  },
  build: {
    outDir: "../afterglow/static",
    emptyOutDir: true,
    assetsDir: "assets",
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/media": "http://127.0.0.1:8000",
      "/healthz": "http://127.0.0.1:8000",
    },
  },
});
