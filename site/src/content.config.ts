import { defineCollection } from "astro:content";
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

export const collections = { notes, guides, tasks };
