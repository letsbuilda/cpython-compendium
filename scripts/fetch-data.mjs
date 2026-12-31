// Fetches the data files the build reads from the R2 bucket into data/.
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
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
  const body = execFileSync(
    "npx",
    ["cf", "r2", "objects", "get", name, "--bucket-name", BUCKET, "--text"],
    { maxBuffer: 256 * 1024 * 1024, stdio: ["ignore", "pipe", "inherit"] },
  );
  writeFileSync(join("data", name), body);
}
const seconds = ((performance.now() - started) / 1000).toFixed(1);
console.log(
  `${FILES.length} data files from R2 bucket ${BUCKET} in ${seconds}s`,
);
