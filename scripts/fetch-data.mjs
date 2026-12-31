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

// Files a bucket may not hold yet. The site is built without them.
const OPTIONAL = ["signatures.jsonl"];

const get = (name, stderr) =>
  execFileSync(
    "npx",
    ["cf", "r2", "objects", "get", name, "--bucket-name", BUCKET, "--text"],
    { maxBuffer: 256 * 1024 * 1024, stdio: ["ignore", "pipe", stderr] },
  );

const started = performance.now();
mkdirSync("data", { recursive: true });
for (const name of FILES) {
  writeFileSync(join("data", name), get(name, "inherit"));
}
for (const name of OPTIONAL) {
  try {
    writeFileSync(join("data", name), get(name, "ignore"));
  } catch {
    console.log(`${name} is not in the bucket yet`);
  }
}
const seconds = ((performance.now() - started) / 1000).toFixed(1);
console.log(
  `${FILES.length} data files from R2 bucket ${BUCKET} in ${seconds}s`,
);
