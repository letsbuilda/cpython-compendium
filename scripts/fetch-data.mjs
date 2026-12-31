// Fetches the data files the build reads from the R2 bucket into data/.
import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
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
mkdirSync("data", { recursive: true });
for (const name of FILES) {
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
      join("data", name),
    ],
    { stdio: "inherit" },
  );
}
const seconds = ((performance.now() - started) / 1000).toFixed(1);
console.log(
  `${FILES.length} data files from R2 bucket ${BUCKET} in ${seconds}s`,
);
