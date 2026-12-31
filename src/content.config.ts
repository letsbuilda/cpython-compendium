import { defineCollection } from "astro:content";
import { existsSync, readFileSync } from "node:fs";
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

const lines = (file: string) =>
  readFileSync(file, "utf8")
    .split("\n")
    .filter(Boolean)
    .map((line) => JSON.parse(line));

// Every name of the standard library, from the nightly run's symbols.jsonl.
const symbols = defineCollection({
  loader: {
    name: "symbols",
    load: async ({ store }) => {
      store.clear();
      lines("data/symbols.jsonl").forEach((data, order) => {
        store.set({ id: data.name, data: { ...data, order } });
      });
    },
  },
});

// The typed signatures typeshed has for those names, from signatures.jsonl.
const signatures = defineCollection({
  loader: {
    name: "signatures",
    load: async ({ store }) => {
      store.clear();
      const file = "data/signatures.jsonl";
      for (const data of existsSync(file) ? lines(file) : []) {
        store.set({ id: data.name, data });
      }
    },
  },
});

export const collections = { notes, guides, tasks, symbols, signatures };
