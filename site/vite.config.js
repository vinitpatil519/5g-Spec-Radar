import { readFileSync } from "node:fs";
import { defineConfig } from "vite";

const facts = JSON.parse(readFileSync("src/data/facts.json", "utf8"));
const values = { ...facts, open: facts.real - facts.fixed };

export default defineConfig({
  base: "./", // works on github.io/<repository>/ and on any own domain
  build: { target: "es2022", chunkSizeWarningLimit: 700 },
  worker: { format: "es" },
  plugins: [
    {
      name: "numbers-from-results",
      transformIndexHtml: (html) =>
        html.replace(/\{\{(\w+)\}\}/g, (_, key) => {
          if (!(key in values)) throw new Error(`no measured value for ${key}`);
          return String(values[key]);
        }),
    },
  ],
});
