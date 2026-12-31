"""Set the union against the docs.python.org inventories, version by version.

Every name in a version's surface is either covered (the inventory lists it, under
its own name or an alias) or missing. Inventory names with no entity are docs-only.
The missing names of the target version are written out as the gap.
"""

import argparse
import functools
import json
import os
import re
import sys
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

lazy import niquests

from .common import Record, append_summary, format_version, parse_version, read_records, write_records

DOCS_URL = "https://docs.python.org/{version}/"
INVENTORY_URL = DOCS_URL + "objects.inv"
INVENTORY_HEADER_LINES = 4
INVENTORY_ENTRY = re.compile(r"(?P<name>.+?)\s+(?P<domain>[^\s:]+):\S+\s+-?\d+\s+(?P<location>\S+)\s+.+")
NOT_FOUND = 404
TOP_MODULES = 15

# The docs list posix and nt as os, the path modules as os.path, and builtins bare.
MODULE_ALIASES = {
    "posixpath": "os.path",
    "ntpath": "os.path",
    "genericpath": "os.path",
    "posix": "os",
    "nt": "os",
}
PREFIX_ALIASES = {"builtins.": ""} | {f"{module}.": f"{alias}." for module, alias in MODULE_ALIASES.items()}


def docs_name(qualname: str) -> str:
    """Return the name the docs use for an introspected qualname."""
    if qualname in MODULE_ALIASES:
        return MODULE_ALIASES[qualname]
    for prefix, replacement in PREFIX_ALIASES.items():
        if qualname.startswith(prefix):
            return replacement + qualname.removeprefix(prefix)
    return qualname


def docs_names(qualname: str, aliases: dict[str, list[str]]) -> set[str]:
    """Return every name the docs could list one entity under.

    Its own name, its aliases, and the names it gets through an aliased ancestor:
    ``asyncio.futures.Future.result`` is also ``asyncio.Future.result``.
    """
    names = {qualname, *aliases.get(qualname, [])}
    ancestor = qualname.rpartition(".")[0]
    while ancestor:
        names.update(alias + qualname.removeprefix(ancestor) for alias in aliases.get(ancestor, []))
        ancestor = ancestor.rpartition(".")[0]
    return {docs_name(name) for name in names}


@functools.cache
def cell_version(cell: str) -> str:
    """Return the ``X.Y`` of a cell name such as ``linux-py3.14``."""
    return format_version(parse_version(cell.rpartition("-py")[2]))


def percent(part: int, whole: int) -> float:
    """Return ``part`` of ``whole`` as a percentage with one decimal."""
    return round(100 * part / whole, 1) if whole else 0.0


def python_names(inventory: bytes) -> dict[str, str]:
    """Return name -> page location for the ``py`` domain of a Sphinx ``objects.inv``."""
    compressed = inventory.split(b"\n", INVENTORY_HEADER_LINES)[INVENTORY_HEADER_LINES]
    entries = (INVENTORY_ENTRY.fullmatch(line) for line in zlib.decompress(compressed).decode().splitlines())
    # A location ending in $ ends in the name itself.
    return {
        entry["name"]: entry["location"].removesuffix("$") + entry["name"] * entry["location"].endswith("$")
        for entry in entries
        if entry and entry["domain"] == "py"
    }


@dataclass
class Inventories:
    """Reads each version's inventory from a directory, or else from docs.python.org."""

    directory: Path | None = None

    @functools.cached_property
    def session(self) -> niquests.Session:
        """Return a session that retries rate limits and server errors."""
        retries = niquests.RetryConfiguration(total=4, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
        return niquests.Session(retries=retries, timeout=30)

    def names(self, version: str) -> tuple[dict[str, str], bool]:
        """Return (documented names, whether the in-development docs stood in) for one version."""
        local = self.directory / f"{version}.inv" if self.directory else None
        if local and local.exists():
            return python_names(local.read_bytes()), False
        response = self.session.get(INVENTORY_URL.format(version=version))
        used_dev = response.status_code == NOT_FOUND
        if used_dev:
            response = self.session.get(INVENTORY_URL.format(version="dev"))
        response.raise_for_status()
        return python_names(response.content or b""), used_dev

    def page(self, address: str) -> str:
        """Return a docs page's HTML, or nothing when it cannot be had."""
        if self.directory:
            local = self.directory / address.removeprefix("https://").partition("#")[0]
            return local.read_text() if local.exists() else ""
        response = self.session.get(address)
        return (response.text or "") if response.ok else ""


@dataclass
class VersionCoverage:
    """One version's surface, split by whether the docs list each name."""

    version: str
    surface: dict[str, Record]
    documented: dict[str, str]
    used_dev_fallback: bool
    aliases: dict[str, list[str]]
    # Surface name -> the name the docs list it under.
    covered: dict[str, str] = field(default_factory=dict)
    docs_only: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        """Work out which names are covered and which exist only in the docs."""
        known: set[str] = set()
        for name, record in self.surface.items():
            names = docs_names(record["qualname"], self.aliases) | {name}
            known |= names
            listed = names & self.documented.keys()
            if listed:
                self.covered[name] = name if name in listed else min(listed)
        self.docs_only = self.documented.keys() - known

    def docs_url(self, documented_name: str) -> str:
        """Return the docs.python.org address of a documented name."""
        version = "dev" if self.used_dev_fallback else self.version
        return DOCS_URL.format(version=version) + self.documented[documented_name]

    @property
    def missing(self) -> set[str]:
        """Return the surface names the docs do not list."""
        return self.surface.keys() - self.covered.keys()

    def by_module(self) -> dict[str, Record]:
        """Return surface, covered and coverage percentage per module."""
        modules: dict[str, Record] = {}
        for name, record in self.surface.items():
            counts = modules.setdefault(docs_name(record["module"]), {"surface": 0, "covered": 0})
            counts["surface"] += 1
            counts["covered"] += name in self.covered
        for counts in modules.values():
            counts["coverage_pct"] = percent(counts["covered"], counts["surface"])
        return dict(sorted(modules.items()))

    def row(self, *, highlighted: bool) -> str:
        """Return this version's line of the coverage table."""
        label = f"**{self.version}**" if highlighted else self.version
        label += " (dev docs)" if self.used_dev_fallback else ""
        share = percent(len(self.covered), len(self.surface))
        counts = [len(self.surface), len(self.covered), len(self.missing), len(self.docs_only)]
        return f"| {label} | {' | '.join(map(str, counts))} | {share}% |"

    def summary(self) -> Record:
        """Return the counts written to the coverage file."""
        return {
            "surface": len(self.surface),
            "documented": len(self.documented),
            "covered": len(self.covered),
            "backlog": len(self.missing),
            "docs_only": len(self.docs_only),
            "coverage_pct": percent(len(self.covered), len(self.surface)),
            "used_dev_fallback": self.used_dev_fallback,
            "by_module": self.by_module(),
        }

    def gap(self) -> list[Record]:
        """Return a row for each missing name, sorted by module."""
        rows = [
            {
                "qualname": name,
                "kind": self.surface[name]["kind"],
                "module": docs_name(self.surface[name]["module"]),
                "signature": self.surface[name].get("signature"),
                "has_docstring": bool(self.surface[name].get("doc_resolved")),
                "is_data": self.surface[name]["kind"] == "data",
            }
            for name in self.missing
        ]
        return sorted(rows, key=lambda row: (row["module"], row["qualname"]))


def surface_of(union: list[Record], version: str) -> dict[str, Record]:
    """Return one version's records by docs name, any OS, without dunders."""
    surface: dict[str, Record] = {}
    for record in union:
        if record.get("is_dunder") or version not in {cell_version(cell) for cell in record.get("cells", [])}:
            continue
        name = docs_name(record["qualname"])
        # posix.open and nt.open both become os.open; a record already named that wins.
        if name not in surface or record["qualname"] == name:
            surface[name] = record
    return surface


@dataclass
class Coverage:
    """Coverage of every version in the union."""

    union: list[Record]
    inventories: Inventories
    versions: dict[str, VersionCoverage] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Diff each version against its inventory."""
        aliases = {record["qualname"]: record["aliases"] for record in self.union if record.get("aliases")}
        names = {cell_version(cell) for record in self.union for cell in record.get("cells", [])}
        for version in sorted(names, key=parse_version):
            documented, used_dev = self.inventories.names(version)
            self.versions[version] = VersionCoverage(
                version,
                surface_of(self.union, version),
                documented,
                used_dev,
                aliases,
            )

    def target(self, requested: str | None) -> VersionCoverage:
        """Return the requested version, or the second-highest, the highest being in development."""
        if not self.versions:
            sys.exit("the union has no versions, so there is nothing to diff")
        versions = list(self.versions)
        version = format_version(parse_version(requested)) if requested else (versions[:-1] or versions)[-1]
        if version not in self.versions:
            sys.exit(f"--target-version {version} is not in the union, which has {', '.join(versions)}")
        return self.versions[version]

    def write_summary(self, path: Path, target: VersionCoverage) -> None:
        """Write every version's counts as JSON."""
        summaries = {version: entry.summary() for version, entry in self.versions.items()}
        with path.open("w", newline="\n") as output_file:
            json.dump({"target_version": target.version, "versions": summaries}, output_file, indent=2)
            output_file.write("\n")

    def markdown(self, target: VersionCoverage) -> list[str]:
        """Render the report."""
        gap = target.gap()
        modules = target.by_module()
        data_entries = sum(1 for row in gap if row["is_data"])
        return [
            "# Standard library API missing from docs.python.org",
            "",
            "A version's surface is every name any OS exposes. A name is covered when the",
            "docs.python.org inventory lists it, under that name or one of its aliases.",
            "",
            "## Coverage by version",
            "",
            "| version | surface | covered | missing | docs-only | coverage |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
            *(entry.row(highlighted=entry is target) for entry in self.versions.values()),
            "",
            f"## Missing from the {target.version} docs: {len(gap)}",
            "",
            f"{len(gap) - data_entries} are callables, classes and modules; {data_entries} are data.",
            "",
            "| kind | missing |",
            "| --- | ---: |",
            *(f"| {kind} | {count} |" for kind, count in Counter(row["kind"] for row in gap).most_common()),
            "",
            f"## Modules with the most missing names ({target.version})",
            "",
            "| module | missing | surface | coverage |",
            "| --- | ---: | ---: | ---: |",
            *(
                f"| `{module}` | {count} | {modules[module]['surface']} | {modules[module]['coverage_pct']}% |"
                for module, count in Counter(row["module"] for row in gap).most_common(TOP_MODULES)
            ),
            "",
            f"## In the {target.version} docs only: {len(target.docs_only)}",
            "",
            "Names the inventory lists that no interpreter exposed: removed or renamed API",
            "the docs still carry, or names the introspection could not reach.",
            "",
        ]

    def print(self) -> None:
        """Print the console summary."""
        for version, entry in self.versions.items():
            print(
                f"  {version:6s} surface={len(entry.surface):6d} covered={len(entry.covered):6d} "
                f"missing={len(entry.missing):6d} docs-only={len(entry.docs_only):6d} "
                f"({percent(len(entry.covered), len(entry.surface))}%)"
                + ("  [dev docs]" if entry.used_dev_fallback else ""),
            )


def configure(parser: argparse.ArgumentParser) -> None:
    """Add the coverage command's arguments."""
    parser.add_argument("union", type=Path, help="stdlib_api_union.jsonl from the union command")
    parser.add_argument("--target-version", help="version to write the gap for (default: the second-highest)")
    parser.add_argument("-o", "--output", type=Path, default=Path("official_docs_coverage_by_version.json"))
    parser.add_argument("--gap-out", type=Path, metavar="PATH", help="default: official_docs_gap_<target>.jsonl")
    parser.add_argument(
        "--inventory-dir",
        type=Path,
        metavar="DIR",
        help="read <version>.inv from here instead of fetching it",
    )
    parser.add_argument(
        "--md-summary",
        metavar="PATH",
        default=os.environ.get("GITHUB_STEP_SUMMARY"),
        help="append the Markdown report here (default: $GITHUB_STEP_SUMMARY)",
    )


def run(options: argparse.Namespace) -> None:
    """Diff the union against the docs and write the coverage and gap files."""
    coverage = Coverage(list(read_records(options.union)), Inventories(options.inventory_dir))
    target = coverage.target(options.target_version)
    target_version = target.version

    coverage.write_summary(options.output, target)
    gap_path = options.gap_out or Path(f"official_docs_gap_{target_version}.jsonl")
    write_records(gap_path, target.gap())
    append_summary(options.md_summary, coverage.markdown(target))

    coverage.print()
    print(f"{target_version}: {len(target.missing)} names missing from the docs")
    print(f"wrote {options.output} and {gap_path}")
