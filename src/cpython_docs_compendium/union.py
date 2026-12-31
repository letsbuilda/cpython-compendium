"""Merge the per-interpreter dumps into one record per name across the matrix.

Each record gains the cells it appeared in and, from those, the version it was
added in, the version it was removed in, and any versions missing in between.
"""

import argparse
import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

from .common import Record, Version, append_summary, format_version, parse_version, write_records

# stdlib_api_ubuntu-latest_py3.14.jsonl
CELL_FILE = re.compile(r"^stdlib_api_(?P<os>.+?)_py(?P<version>[^_]+)\.jsonl$")
FAMILIES = {"ubuntu": "linux", "linux": "linux", "mac": "macos", "darwin": "macos", "win": "windows"}


def os_family(label: str) -> str:
    """Collapse a runner label (``ubuntu-latest``) to an OS family (``linux``)."""
    lowered = label.lower()
    return next((family for prefix, family in FAMILIES.items() if lowered.startswith(prefix)), lowered)


@dataclass
class Cell:
    """One dump: a single OS and Python version."""

    path: Path
    os_label: str
    version_text: str
    entities: int = 0
    malformed: int = 0

    @property
    def family(self) -> str:
        """Return the OS family."""
        return os_family(self.os_label)

    @property
    def version(self) -> Version:
        """Return the Python version."""
        return parse_version(self.version_text)

    @property
    def name(self) -> str:
        """Return the cell's identifier, such as ``linux-py3.14``."""
        return f"{self.family}-py{self.version_text}"

    @property
    def order(self) -> tuple[Version, str]:
        """Sort key: oldest Python first, then OS family."""
        return (self.version, self.family)

    def load(self) -> dict[str, Record]:
        """Return the cell's records by qualname, counting lines a crashed run left broken."""
        records: dict[str, Record] = {}
        with self.path.open() as source_file:
            for line in source_file:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                    records[record["qualname"]] = record
                except json.JSONDecodeError, KeyError, TypeError:
                    self.malformed += 1
        self.entities = len(records)
        return records


def find_cells(directory: Path) -> list[Cell]:
    """Return the cells in a directory of ``stdlib_api_<os>_py<version>.jsonl`` files, in matrix order."""
    matches = (CELL_FILE.match(path.name) for path in sorted(directory.glob("stdlib_api_*_py*.jsonl")))
    cells = [Cell(directory / match.string, match["os"], match["version"]) for match in matches if match]
    return sorted(cells, key=lambda cell: cell.order)


def version_span(present: set[Version], matrix: list[Version]) -> tuple[str, str | None, list[str]]:
    """Return (added_in, removed_in, presence_gaps) for one entity.

    ``added_in`` at the matrix floor is ``<=X.Y``. ``removed_in`` is the version after the
    last one present. A hole in between is a gap, not a removal.
    """
    seen = [version for version in matrix if version in present]
    first, after_last = matrix.index(seen[0]), matrix.index(seen[-1]) + 1
    added_in = ("<=" if first == 0 else "") + format_version(seen[0])
    removed_in = format_version(matrix[after_last]) if after_last < len(matrix) else None
    gaps = [format_version(version) for version in matrix[first:after_last] if version not in present]
    return added_in, removed_in, gaps


@dataclass
class Union:
    """Every name seen in any cell, with where it was seen."""

    cells: list[Cell]
    records: dict[str, Record] = field(default_factory=dict)
    families: defaultdict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    versions: defaultdict[str, set[Version]] = field(default_factory=lambda: defaultdict(set))

    def __post_init__(self) -> None:
        """Merge the cells."""
        cell_names: defaultdict[str, set[str]] = defaultdict(set)
        aliases: defaultdict[str, set[str]] = defaultdict(set)
        newest: dict[str, Record] = {}
        # Oldest first, so the newest version's signature and docstring win.
        for cell in self.cells:
            for qualname, record in cell.load().items():
                cell_names[qualname].add(cell.name)
                self.families[qualname].add(cell.family)
                self.versions[qualname].add(cell.version)
                aliases[qualname].update(record.get("aliases", []))
                newest[qualname] = record

        self.matrix = sorted({cell.version for cell in self.cells})
        for qualname in sorted(newest):
            added_in, removed_in, gaps = version_span(self.versions[qualname], self.matrix)
            self.records[qualname] = newest[qualname] | {
                "aliases": sorted(aliases[qualname]),
                "cells": sorted(cell_names[qualname]),
                "n_cells": len(cell_names[qualname]),
                "added_in": added_in,
                "removed_in": removed_in,
                "presence_gaps": gaps,
            }

    @property
    def family_names(self) -> list[str]:
        """Return the OS families in the matrix."""
        return sorted({cell.family for cell in self.cells})

    def exclusive(self, family: str) -> int:
        """Count the names found on this OS family only."""
        return sum(1 for present in self.families.values() if present == {family})

    def deltas(self) -> list[tuple[str, int, int]]:
        """Return (transition, added, removed) for each pair of adjacent versions."""
        rows = []
        for earlier, later in pairwise(self.matrix):
            added = sum(1 for present in self.versions.values() if later in present and earlier not in present)
            removed = sum(1 for present in self.versions.values() if earlier in present and later not in present)
            rows.append((f"{format_version(earlier)} → {format_version(later)}", added, removed))
        return rows

    def markdown(self) -> list[str]:
        """Render the report."""
        lines = ["# Standard library API across the matrix", ""]
        if not self.cells:
            return [*lines, "> **No dumps were found.** Every cell failed, or the download pulled nothing.", ""]
        versions = ", ".join(format_version(version) for version in self.matrix)
        floor = format_version(self.matrix[0])
        return [
            *lines,
            f"**{len(self.records)}** names from **{len(self.cells)}** cells.",
            f"OS families: {', '.join(self.family_names)}. Python: {versions}.",
            "",
            "## Entities per cell",
            "",
            "| cell | runner | entities | broken lines |",
            "| --- | --- | ---: | ---: |",
            *(f"| `{cell.name}` | {cell.os_label} | {cell.entities} | {cell.malformed} |" for cell in self.cells),
            "",
            "## Names found on one OS family only",
            "",
            "| OS family | names |",
            "| --- | ---: |",
            *(f"| {family} | {self.exclusive(family)} |" for family in self.family_names),
            "",
            "## Added and removed between versions",
            "",
            f"A name counts for a version when any OS has it. Names already in {floor} are `<={floor}`.",
            "",
            "| versions | added | removed |",
            "| --- | ---: | ---: |",
            *(f"| {transition} | {added} | {removed} |" for transition, added, removed in self.deltas()),
            "",
        ]

    def print(self) -> None:
        """Print the console summary."""
        print(f"{len(self.cells)} cells, {len(self.records)} names")
        for cell in self.cells:
            broken = f"  ({cell.malformed} broken lines)" if cell.malformed else ""
            print(f"  {cell.name:18s} {cell.entities:6d} entities{broken}")
        for family in self.family_names:
            print(f"  only on {family}: {self.exclusive(family)}")
        for transition, added, removed in self.deltas():
            print(f"  {transition}: +{added} / -{removed}")


def configure(parser: argparse.ArgumentParser) -> None:
    """Add the union command's arguments."""
    parser.add_argument("cells", type=Path, help="directory of stdlib_api_<os>_py<version>.jsonl dumps")
    parser.add_argument("-o", "--output", type=Path, default=Path("stdlib_api_union.jsonl"))
    parser.add_argument(
        "--md-summary",
        metavar="PATH",
        default=os.environ.get("GITHUB_STEP_SUMMARY"),
        help="append the Markdown report here (default: $GITHUB_STEP_SUMMARY)",
    )


def run(options: argparse.Namespace) -> None:
    """Merge the cells and write the union."""
    union = Union(find_cells(options.cells))
    write_records(options.output, union.records.values())
    append_summary(options.md_summary, union.markdown())
    union.print()
    print(f"wrote {options.output}")
