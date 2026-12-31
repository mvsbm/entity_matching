// One file comes out, nayose/gui.html, so that a PC needs no Node and the page loads nothing from elsewhere.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

const sample = {
  // the page that needs no server starts from sample.ts
  name: "sample",
  transformIndexHtml: {
    order: "pre" as const,
    handler: (page: string) => (process.env.VITE_SAMPLE ? page.replace("main.tsx", "sample.ts") : page),
  },
};
export default defineConfig({
  plugins: [sample, react(), viteSingleFile()],
  build: { emptyOutDir: true, chunkSizeWarningLimit: 5000 },
});
