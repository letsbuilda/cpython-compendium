// Puts the data files the build reads into .data/: from COMPENDIUM_DATA when it names a
// folder, otherwise from the R2 bucket.
import { execFileSync } from "node:child_process";
import { cpSync, mkdirSync } from "node:fs";
import { join } from "node:path";

const BUCKET = "cpython-compendium";
const FILES = [
  "manifest.json",
  "symbols.jsonl",
  "removed.json",
  "docs-only.json",
  "coverage.json",
];

const started = performance.now();
mkdirSync(".data", { recursive: true });
const local = process.env.COMPENDIUM_DATA;
for (const name of FILES) {
  if (local) {
    cpSync(join(local, name), join(".data", name));
  } else {
    execFileSync(
      "npx",
      [
        "wrangler",
        "r2",
        "object",
        "get",
        `${BUCKET}/${name}`,
        "--remote",
        "--file",
        join(".data", name),
      ],
      { stdio: "inherit" },
    );
  }
}
const seconds = ((performance.now() - started) / 1000).toFixed(1);
console.log(
  `${FILES.length} data files from ${local ?? `R2 bucket ${BUCKET}`} in ${seconds}s`,
);
