import { defineCollection } from "astro:content";
import { readFileSync } from "node:fs";
import { glob } from "astro/loaders";
import { z } from "astro/zod";

const fileName = ({ entry }: { entry: string }) =>
  entry.replace(/\.md$/, "").split("/").at(-1) ?? entry;

// One file per name, called after it: notes/json/json.dumps.md is shown under json.dumps.
const notes = defineCollection({
  loader: glob({
    pattern: "**/*.md",
    base: "./src/content/notes",
    generateId: fileName,
  }),
});

// One file per top-level module, shown above its reference: guides/json.md.
const guides = defineCollection({
  loader: glob({
    pattern: "*.md",
    base: "./src/content/guides",
    generateId: fileName,
  }),
});

// A page per task, which links into the reference for more.
const tasks = defineCollection({
  loader: glob({ pattern: "*.md", base: "./src/content/tasks" }),
  schema: z.object({
    title: z.string(),
    summary: z.string(),
  }),
});

// Every name of the standard library, from the nightly run's symbols.jsonl.
const symbols = defineCollection({
  loader: {
    name: "symbols",
    load: async ({ store }) => {
      store.clear();
      const lines = readFileSync("data/symbols.jsonl", "utf8").split("\n");
      lines.filter(Boolean).forEach((line, order) => {
        const data = JSON.parse(line);
        store.set({ id: data.name, data: { ...data, order } });
      });
    },
  },
});

export const collections = { notes, guides, tasks, symbols };
