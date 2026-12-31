import { getCollection } from "astro:content";
import coverageFile from "../../data/coverage.json";
import docsOnlyFile from "../../data/docs-only.json";
import manifestFile from "../../data/manifest.json";
import removedFile from "../../data/removed.json";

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
  typeshed: string | null;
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

export const manifest: Manifest = manifestFile;
export const removed: Removed[] = removedFile;
export const docsOnly: Record<string, DocsOnlyName[]> = docsOnlyFile;
export const versions: Record<string, VersionSummary> = coverageFile.versions;
export const symbols = (await getCollection("symbols"))
  .map((entry) => entry.data as Entity & { order: number })
  .sort((first, second) => first.order - second.order);

export interface Typed {
  name: string;
  signatures: string[];
  short: string;
}

/** The typed signatures typeshed has, by name. They are shown in place of our own. */
export const typed = new Map(
  (await getCollection("signatures")).map((entry) => [
    entry.id,
    entry.data as Typed,
  ]),
);

/** What follows a name in an index: parameter names, and the return type if there is one. */
export const shortSignature = (symbol: Entity) =>
  typed.get(symbol.name)?.short ?? symbol.signature;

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

/** The order kinds are listed in, in an index and in the entries under it. */
export const GROUPS = [
  { title: "Classes", kinds: ["class"] },
  { title: "Exceptions", kinds: ["exception"] },
  { title: "Functions", kinds: ["function"] },
  { title: "Properties", kinds: ["property", "descriptor"] },
  { title: "Methods", kinds: ["method"] },
  { title: "Data", kinds: ["data"] },
];

const byName = (first: Entity, second: Entity) => {
  const [left, right] = [first.name.toLowerCase(), second.name.toLowerCase()];
  if (left !== right) return left < right ? -1 : 1;
  return first.name < second.name ? -1 : first.name > second.name ? 1 : 0;
};

const grouped = (members: Entity[]) =>
  GROUPS.map(({ title, kinds }) => ({
    title,
    members: members
      .filter((member) => kinds.includes(member.kind))
      .sort(byName),
  })).filter((group) => group.members.length > 0);

/**
 * Put a submodule's members in the one order every page uses: by kind in the order of
 * GROUPS, then by name, with each class followed at once by its own members in that
 * same order. Returns the top-level groups, for the index, and the full order.
 */
export const arrange = (members: Entity[]) => {
  const names = new Set(members.map((member) => member.name));
  const parent = (member: Entity) =>
    member.name.slice(0, member.name.lastIndexOf("."));
  const children = Map.groupBy(
    members.filter((member) => names.has(parent(member))),
    parent,
  );
  const top = grouped(members.filter((member) => !names.has(parent(member))));
  const under = (member: Entity): Entity[] => [
    member,
    ...grouped(children.get(member.name) ?? []).flatMap((group) =>
      group.members.flatMap(under),
    ),
  ];
  return {
    index: top,
    ordered: top.flatMap((group) => group.members.flatMap(under)),
  };
};
