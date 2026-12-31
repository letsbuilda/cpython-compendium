import { readFileSync } from "node:fs";
import { join } from "node:path";

export interface Entity {
  name: string;
  kind: string;
  module: string;
  page: string;
  signature: string | null;
  doc: string;
  added_in: string | null;
  only: string[] | null;
  documented_as: string | null;
  docs_url: string | null;
}

export interface Removed {
  name: string;
  is_module: boolean;
  removed_in: string;
  docs_url: string;
  peps: string[];
  notice: string | null;
}

export interface DataFile {
  name: string;
  description: string;
  bytes: number;
}

export interface Manifest {
  version: string;
  floor: string;
  families: string[];
  run_url: string | null;
  files: DataFile[];
}

export interface VersionSummary {
  surface: number;
  covered: number;
  backlog: number;
  docs_only: number;
  coverage_pct: number;
}

export interface DocsOnlyName {
  name: string;
  docs_url: string;
}

const read = (name: string) => readFileSync(join(".data", name), "utf8");

export const manifest: Manifest = JSON.parse(read("manifest.json"));
export const removed: Removed[] = JSON.parse(read("removed.json"));
export const docsOnly: Record<string, DocsOnlyName[]> = JSON.parse(
  read("docs-only.json"),
);
export const versions: Record<string, VersionSummary> = JSON.parse(
  read("coverage.json"),
).versions;
export const symbols: Entity[] = read("symbols.jsonl")
  .split("\n")
  .filter(Boolean)
  .map((line) => JSON.parse(line));

export const pages = Map.groupBy(symbols, (symbol) => symbol.page);
export const removedModules = removed.filter(
  (entry) => entry.is_module && !entry.name.includes("."),
);

export const KINDS = [
  "module",
  "class",
  "exception",
  "function",
  "method",
  "property",
  "descriptor",
  "data",
];

export const shortName = (symbol: Entity) =>
  symbol.name === symbol.module
    ? symbol.name
    : symbol.name.slice(symbol.module.length + 1) || symbol.name;

export const firstLine = (symbol: Entity) => symbol.doc.split("\n", 1)[0] ?? "";

export const percent = (part: number, whole: number) =>
  whole ? Math.round((1000 * part) / whole) / 10 : 0;

export const count = (value: number) => value.toLocaleString("en-US");
