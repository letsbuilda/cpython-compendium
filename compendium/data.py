"""Write the data files the site is built from, and that it offers for download."""

import argparse
import html
import json
import re
import shutil
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from functools import cached_property
from pathlib import Path
from urllib.parse import urljoin

from .common import Record, format_version, write_records
from .common import read_records as read_union
from .coverage import Coverage, Inventories, VersionCoverage, docs_name
from .introspect import SKIPPED_MODULES, TEST_PACKAGES, is_dunder, is_private
from .typeshed import ARCHIVE_NAME, Typeshed, real_defaults
from .union import find_cells

PEP_LINK = re.compile(r"https://peps\.python\.org/pep-(\d{4})/")
NOTICE_LINK = re.compile(r'href="(\.\./whatsnew/[^"]+)"')

FILES = {
    "symbols.jsonl": "Every name in the standard library of the version the site shows, with its text.",
    "missing.jsonl": "The names the official docs leave out.",
    "removed.json": "Documented names an older Python had, with the PEP or notice that says why they left.",
    "docs-only.json": "Names the official docs list that no interpreter exposed, by reason.",
    "coverage.json": "How much of each version and module the official docs list.",
    "union.jsonl": "Every name any compared version had, with the versions and systems that had it.",
    "signatures.jsonl": "The typed signatures typeshed gives the site's names, overloads included.",
}


@dataclass
class Entity:
    """One name of the target version's surface, as the site shows it."""

    name: str
    record: Record
    documented_as: str | None
    docs_url: str | None
    families: list[str]

    @property
    def module(self) -> str:
        """Return the module the docs would list it under."""
        return docs_name(self.record["module"])

    @property
    def top_level(self) -> str:
        """Return the top-level module, which is the page it goes on."""
        return self.module.partition(".")[0]

    @property
    def short_name(self) -> str:
        """Return the name without its module."""
        return self.name.removeprefix(f"{self.module}.") or self.name

    def symbol(self, all_families: list[str], floor: str) -> Record:
        """Return the entity as one line of the symbol list."""
        record = self.record
        return {
            "name": self.name,
            "kind": record["kind"],
            "module": self.module,
            "page": self.top_level,
            "signature": record["signature"] if record["kind"] != "module" else None,
            "doc": record.get("doc") or record["doc_firstline"],
            "added_in": None if record["added_in"] == f"<={floor}" else record["added_in"],
            "only": None if self.families == all_families else self.families,
            "documented_as": self.documented_as,
            "docs_url": self.docs_url,
        }


@dataclass
class Removed:
    """A documented name that an older Python had and the target does not."""

    name: str
    is_module: bool
    removed_in: str
    docs_url: str
    peps: list[str]
    notice: str | None


@dataclass
class Data:
    """Everything the data files are built from."""

    coverage: Coverage
    target: VersionCoverage
    cells: Path | None
    run_url: str | None
    typeshed: Typeshed

    @cached_property
    def target_records(self) -> dict[str, Record]:
        """Return the target version's own records, so its text is not a newer version's."""
        records: dict[str, Record] = {}
        for cell in find_cells(self.cells) if self.cells else []:
            if format_version(cell.version) == self.target.version:
                records = cell.load() | records
        return records

    @cached_property
    def entities(self) -> list[Entity]:
        """Return the target surface, sorted by name."""
        marker = f"-py{self.target.version}"
        entities = []
        for name, record in sorted(self.target.surface.items()):
            documented_as = self.target.covered.get(name)
            families = sorted({cell.removesuffix(marker) for cell in record["cells"] if cell.endswith(marker)})
            docs_url = self.target.docs_url(documented_as) if documented_as else None
            shown = record | self.target_records.get(record["qualname"], {})
            entities.append(Entity(name, shown, documented_as, docs_url, families))
        return entities

    @cached_property
    def families(self) -> list[str]:
        """Return the OS families that ran the target version."""
        return sorted({family for entity in self.entities for family in entity.families})

    @cached_property
    def floor(self) -> str:
        """Return the oldest version compared."""
        return next(iter(self.coverage.versions))

    @cached_property
    def departed(self) -> dict[str, Record]:
        """Return docs name -> record for everything an older Python had and the target lacks."""
        marker = f"-py{self.target.version}"
        departed: dict[str, Record] = {}
        for record in self.coverage.union:
            if record["removed_in"] and not any(cell.endswith(marker) for cell in record["cells"]):
                for name in (record["qualname"], *record["aliases"]):
                    departed.setdefault(docs_name(name), record)
        return departed

    def last_docs_url(self, name: str, gone: Record) -> str:
        """Return the docs address of a removed name in the last version that documented it.

        The target's page only says the name was removed; the page before the removal is the real one.
        """
        versions = list(self.coverage.versions)
        before = versions[: versions.index(gone["removed_in"])] if gone["removed_in"] in versions else []
        for version in reversed(before):
            if name in self.coverage.versions[version].documented:
                return self.coverage.versions[version].docs_url(name)
        return self.target.docs_url(name)

    @cached_property
    def docs_only(self) -> tuple[list[Removed], dict[str, list[str]]]:
        """Split the docs-only names into the removed ones and the rest, by reason."""
        removed: list[Removed] = []
        reasons: defaultdict[str, list[str]] = defaultdict(list)
        known = self.target.surface.keys() | self.target.documented.keys() - self.target.docs_only
        for name in sorted(self.target.docs_only):
            parts = name.split(".")
            ancestors = [".".join(parts[:length]) for length in range(len(parts), 0, -1)]
            gone = next((self.departed[ancestor] for ancestor in ancestors if ancestor in self.departed), None)
            if gone:
                address = self.target.docs_url(name)
                peps, notice = [], None
                is_module = gone["kind"] == "module" and docs_name(gone["qualname"]) == name
                if is_module:
                    page = self.coverage.inventories.page(address)
                    peps = sorted(set(PEP_LINK.findall(page)))
                    if found := NOTICE_LINK.search(page):
                        notice = urljoin(address, html.unescape(found[1]))
                removed.append(
                    Removed(name, is_module, gone["removed_in"], self.last_docs_url(name, gone), peps, notice)
                )
            elif parts[0] in SKIPPED_MODULES | TEST_PACKAGES:
                reasons["skipped"].append(name)
            elif is_dunder(parts[-1]):
                reasons["special"].append(name)
            elif any(is_private(part) for part in parts):
                reasons["private"].append(name)
            elif len(parts) > 1 and ancestors[1] in known:
                reasons["attribute"].append(name)
            else:
                reasons["unknown"].append(name)
        return removed, reasons

    def signatures(self) -> Iterator[Record]:
        """Yield the typed signatures typeshed has for the site's names.

        A stub's ``...`` default is filled in from what the interpreter reported.
        """
        typed = self.typeshed.signatures(self.target.version)
        for entity in self.entities:
            record = entity.record
            names = (entity.name, record["qualname"], *record["aliases"])
            found = next((typed[name] for name in names if typed.get(name)), None)
            if found and record["kind"] != "module":
                defaults = real_defaults(record["signature"])
                yield {
                    "name": entity.name,
                    "signatures": [one.render(defaults) for one in found],
                    "short": found[0].short(returns=len(found) == 1),
                }

    def write(self, union: Path, directory: Path) -> None:
        """Write every data file, and a manifest that lists them."""
        directory.mkdir(parents=True, exist_ok=True)
        removed, reasons = self.docs_only
        docs_only = {
            reason: [{"name": name, "docs_url": self.target.docs_url(name)} for name in names]
            for reason, names in sorted(reasons.items())
        }
        write_records(directory / "symbols.jsonl", [e.symbol(self.families, self.floor) for e in self.entities])
        write_records(directory / "missing.jsonl", self.target.gap())
        write_json(directory / "removed.json", [asdict(entry) for entry in removed])
        write_json(directory / "docs-only.json", docs_only)
        self.coverage.write_summary(directory / "coverage.json", self.target)
        shutil.copyfile(union, directory / "union.jsonl")
        write_records(directory / "signatures.jsonl", self.signatures())
        manifest = {
            "version": self.target.version,
            "floor": self.floor,
            "families": self.families,
            "run_url": self.run_url,
            "typeshed": self.typeshed.commit,
            "files": [
                {"name": name, "description": description, "bytes": (directory / name).stat().st_size}
                for name, description in FILES.items()
            ],
        }
        write_json(directory / "manifest.json", manifest)


def write_json(path: Path, value: object) -> None:
    """Write a value as JSON."""
    path.write_text(json.dumps(value, indent=1) + "\n", newline="\n")


def configure(parser: argparse.ArgumentParser) -> None:
    """Add the data command's arguments."""
    parser.add_argument("union", type=Path, help="stdlib_api_union.jsonl from the union command")
    parser.add_argument("--cells", type=Path, metavar="DIR", help="the dumps, to show the target version's own text")
    parser.add_argument("--target-version", help="version the site shows (default: the second-highest)")
    parser.add_argument("-o", "--output", type=Path, default=Path("data"))
    parser.add_argument(
        "--inventory-dir",
        type=Path,
        metavar="DIR",
        help="read <version>.inv and docs pages from here instead of fetching them",
    )
    parser.add_argument(
        "--typeshed-dir",
        type=Path,
        metavar="DIR",
        help=f"read {ARCHIVE_NAME} from here instead of fetching it",
    )
    parser.add_argument("--run-url", help="address of the run the data came from")


def run(options: argparse.Namespace) -> None:
    """Write the data files."""
    coverage = Coverage(list(read_union(options.union)), Inventories(options.inventory_dir))
    data = Data(
        coverage,
        coverage.target(options.target_version),
        options.cells,
        options.run_url,
        Typeshed(options.typeshed_dir),
    )
    data.write(options.union, options.output)
    print(f"wrote {len(FILES) + 1} files to {options.output}")
