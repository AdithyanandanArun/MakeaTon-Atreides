/* Configure Vite and Tailwind; React business screens are added by feature owners. */
import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  esbuild: { jsx: "automatic" },
  plugins: [tailwindcss()],
});
