"""Build the browsable site: the target version's surface, module by module."""

import argparse
import html
import shutil
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from importlib import resources
from pathlib import Path
from string.templatelib import Template

from .common import Record, read_records, write_records
from .coverage import Coverage, Inventories, VersionCoverage, docs_name, percent

REPOSITORY_URL = "https://github.com/letsbuilda/cpython-docs-compendium"
STATIC_FILES = ("site.css", "site.js")
KINDS = ("module", "class", "exception", "function", "method", "property", "descriptor", "data")


class Markup(str):
    """HTML that is safe to emit as it is."""

    __slots__ = ()


def render(node: object) -> Markup:
    """Turn a template into HTML, escaping every value that is not already markup."""
    match node:
        case Markup():
            return node
        case Template():
            parts = (
                part
                if isinstance(part, str)
                else render(format(part.value, part.format_spec) if part.format_spec else part.value)
                for part in node
            )
            return Markup("".join(parts))
        case None:
            return Markup("")
        case str() | int() | float():
            return Markup(html.escape(str(node)))
        case Iterable():
            return Markup("".join(render(item) for item in node))
        case _:
            raise TypeError(type(node))


def bar(covered: int, total: int) -> Template:
    """Return a coverage bar with its percentage."""
    share = percent(covered, total)
    return t'<div class="coverage"><div class="bar"><span style="width:{share}%"></span></div>{share}%</div>'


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

    def row(self, all_families: list[str], floor: str) -> Template:
        """Return the entity's table row."""
        record = self.record
        notes = []
        if record["added_in"] != f"<={floor}":
            notes.append(t'<span class="note">new in {record["added_in"]}</span>')
        if self.families != all_families:
            notes.append(t'<span class="note">{", ".join(self.families)} only</span>')
        if self.documented_as is None:
            status = t'<span class="status missing">Missing</span>'
        else:
            under = "" if self.documented_as == self.name else t'<span class="under">as {self.documented_as}</span>'
            status = t'<a class="status documented" href="{self.docs_url}">Documented</a>{under}'
        signature = record["signature"] if record["kind"] != "module" else None
        state = "documented" if self.documented_as else "missing"
        return t"""<tr data-status="{state}" data-kind="{record["kind"]}" data-name="{self.name.lower()}">
<td class="name"><code>{self.short_name}</code><span class="signature">{signature}</span>
<div class="summary">{record["doc_firstline"]}</div></td>
<td class="kind">{record["kind"]}</td>
<td>{status}</td>
<td>{notes}</td>
</tr>
"""


@dataclass
class Site:
    """Everything the pages are built from."""

    coverage: Coverage
    target: VersionCoverage
    run_url: str | None

    @cached_property
    def entities(self) -> list[Entity]:
        """Return the target surface, sorted by name."""
        marker = f"-py{self.target.version}"
        entities = []
        for name, record in sorted(self.target.surface.items()):
            documented_as = self.target.covered.get(name)
            families = sorted({cell.removesuffix(marker) for cell in record["cells"] if cell.endswith(marker)})
            docs_url = self.target.docs_url(documented_as) if documented_as else None
            entities.append(Entity(name, record, documented_as, docs_url, families))
        return entities

    @cached_property
    def families(self) -> list[str]:
        """Return the OS families that ran the target version."""
        return sorted({family for entity in self.entities for family in entity.families})

    @cached_property
    def pages(self) -> dict[str, list[Entity]]:
        """Return the entities of each top-level module."""
        pages: defaultdict[str, list[Entity]] = defaultdict(list)
        for entity in self.entities:
            pages[entity.top_level].append(entity)
        return dict(sorted(pages.items()))

    def page(self, title: str, root: str, body: Template) -> str:
        """Wrap a page body in the shared layout."""
        versions = list(self.coverage.versions)
        source = t'<a href="{self.run_url}">this run</a>' if self.run_url else "the latest run"
        return render(
            t"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="{root}site.css">
</head>
<body>
<header class="masthead">
<a class="brand" href="{root}index.html">CPython docs compendium</a>
<nav>
<a href="{root}index.html">Modules</a>
<a href="{root}docs-only.html">Docs only</a>
<a href="{REPOSITORY_URL}">Source</a>
</nav>
</header>
<main>
{body}
</main>
<footer>
Python {self.target.version}, as seen on {", ".join(self.families)}. Versions compared: {versions[0]} to {versions[-1]}.
Built from {source} of the nightly introspection.
</footer>
<script src="{root}site.js" defer></script>
</body>
</html>
""",
        )

    def index(self) -> str:
        """Return the home page: the headline, each version, each module."""
        target = self.target
        surface, covered, missing = len(target.surface), len(target.covered), len(target.missing)
        version_rows = [
            t"""<tr class="{"target" if entry is target else ""}">
<th scope="row"><a href="https://docs.python.org/{version}/">{version}</a></th>
<td>{len(entry.surface):,}</td><td>{len(entry.covered):,}</td><td>{len(entry.missing):,}</td>
<td>{len(entry.docs_only):,}</td><td>{bar(len(entry.covered), len(entry.surface))}</td>
</tr>
"""
            for version, entry in self.coverage.versions.items()
        ]
        kind_rows = []
        for kind in KINDS:
            of_kind = [entity for entity in self.entities if entity.record["kind"] == kind]
            documented = sum(1 for entity in of_kind if entity.documented_as)
            kind_rows.append(
                t"""<tr><th scope="row">{kind}</th><td>{len(of_kind):,}</td><td>{documented:,}</td>
<td>{len(of_kind) - documented:,}</td><td>{bar(documented, len(of_kind))}</td></tr>
""",
            )
        module_rows = []
        for module, entities in self.pages.items():
            documented = sum(1 for entity in entities if entity.documented_as)
            module_rows.append(
                t"""<tr data-name="{module.lower()}">
<th scope="row" data-value="{module}"><a href="modules/{module}.html"><code>{module}</code></a></th>
<td data-value="{len(entities)}">{len(entities):,}</td>
<td data-value="{documented}">{documented:,}</td>
<td data-value="{len(entities) - documented}">{len(entities) - documented:,}</td>
<td data-value="{percent(documented, len(entities))}">{bar(documented, len(entities))}</td>
</tr>
""",
            )
        body = t"""<section class="hero">
<p class="eyebrow">Python {target.version} standard library</p>
<h1><strong>{missing:,}</strong> of {surface:,} public names are not on docs.python.org</h1>
<p class="lede">Every night each supported Python, on each operating system, is asked what its standard library
contains. The answers are merged and checked against the index of the official documentation.</p>
<dl class="tiles">
<div><dt>Names found</dt><dd>{surface:,}</dd></div>
<div><dt>Documented</dt><dd>{covered:,}</dd></div>
<div><dt>Missing</dt><dd>{missing:,}</dd></div>
<div><dt><a href="docs-only.html">Docs only</a></dt><dd>{len(target.docs_only):,}</dd></div>
</dl>
<p class="downloads">Data: <a href="missing.jsonl">every missing name</a> (JSON lines) and
<a href="coverage.json">the counts per version and module</a> (JSON).</p>
</section>

<section>
<h2>By version</h2>
<table class="numbers">
<thead><tr>
<th>Python</th><th>Names</th><th>Documented</th><th>Missing</th><th>Docs only</th><th>Coverage</th>
</tr></thead>
<tbody>
{version_rows}</tbody>
</table>
</section>

<section>
<h2>By kind</h2>
<table class="numbers">
<thead><tr><th>Kind</th><th>Names</th><th>Documented</th><th>Missing</th><th>Coverage</th></tr></thead>
<tbody>
{kind_rows}</tbody>
</table>
</section>

<section>
<div class="heading-row">
<h2>Modules</h2>
<input type="search" id="module-filter" placeholder="Filter modules" aria-label="Filter modules">
</div>
<table class="numbers sortable" id="modules">
<thead><tr>
<th><button type="button">Module</button></th><th><button type="button">Names</button></th>
<th><button type="button">Documented</button></th><th aria-sort="descending"><button type="button">Missing</button></th>
<th><button type="button">Coverage</button></th>
</tr></thead>
<tbody>
{module_rows}</tbody>
</table>
</section>
"""
        return self.page("CPython docs compendium", "", body)

    def module(self, module: str, entities: list[Entity]) -> str:
        """Return one top-level module's page, a section per submodule."""
        floor = next(iter(self.coverage.versions))
        documented = sum(1 for entity in entities if entity.documented_as)
        sections: defaultdict[str, list[Entity]] = defaultdict(list)
        for entity in entities:
            sections[entity.module].append(entity)
        tables = [
            t"""<section class="submodule">
<h2><code>{submodule}</code> <span class="count">{len(members):,} names</span></h2>
<table class="entities">
<thead><tr><th>Name</th><th>Kind</th><th>Docs</th><th>Notes</th></tr></thead>
<tbody>
{[member.row(self.families, floor) for member in members]}</tbody>
</table>
</section>
"""
            for submodule, members in sections.items()
        ]
        kinds = sorted({entity.record["kind"] for entity in entities}, key=KINDS.index)
        body = t"""<p class="eyebrow"><a href="../index.html">Modules</a> / Python {self.target.version}</p>
<h1><code>{module}</code></h1>
<p class="lede"><strong>{len(entities) - documented:,}</strong> of {len(entities):,} names
are missing from the docs.</p>
{bar(documented, len(entities))}

<form class="controls" id="entity-filter">
<fieldset>
<label><input type="radio" name="status" value="" checked> All</label>
<label><input type="radio" name="status" value="missing"> Missing</label>
<label><input type="radio" name="status" value="documented"> Documented</label>
</fieldset>
<select name="kind" aria-label="Kind">
<option value="">Every kind</option>
{[t"<option>{kind}</option>" for kind in kinds]}
</select>
<input type="search" name="text" placeholder="Filter names" aria-label="Filter names">
<output id="shown"></output>
</form>

{tables}"""
        return self.page(f"{module} · CPython docs compendium", "../", body)

    def docs_only(self) -> str:
        """Return the page of documented names that no interpreter exposed."""
        groups: defaultdict[str, list[str]] = defaultdict(list)
        for name in sorted(self.target.docs_only):
            groups[name.partition(".")[0] if "." in name else "builtins"].append(name)
        lists = [
            t"""<section class="submodule">
<h2><code>{group}</code> <span class="count">{len(names):,} names</span></h2>
<ul class="names">
{[t'<li><a href="{self.target.docs_url(name)}"><code>{name}</code></a></li>' for name in names]}
</ul>
</section>
"""
            for group, names in sorted(groups.items())
        ]
        body = t"""<p class="eyebrow"><a href="index.html">Modules</a> / Python {self.target.version}</p>
<h1>In the docs only</h1>
<p class="lede"><strong>{len(self.target.docs_only):,}</strong> names are in the docs.python.org index but were
not found in any interpreter. Some are removed or renamed API the docs still carry. Others are things
introspection cannot see, such as instance attributes and methods of built-in types.</p>
{lists}"""
        return self.page("Docs only · CPython docs compendium", "", body)

    def write(self, directory: Path) -> None:
        """Write every page and static file."""
        (directory / "modules").mkdir(parents=True, exist_ok=True)
        for name in STATIC_FILES:
            shutil.copyfile(str(resources.files(__package__) / name), directory / name)
        pages = {"index.html": self.index(), "docs-only.html": self.docs_only()}
        pages |= {f"modules/{module}.html": self.module(module, entities) for module, entities in self.pages.items()}
        for path, content in pages.items():
            (directory / path).write_text(content, newline="\n")
        self.coverage.write_summary(directory / "coverage.json", self.target)
        write_records(directory / "missing.jsonl", self.target.gap())


def configure(parser: argparse.ArgumentParser) -> None:
    """Add the site command's arguments."""
    parser.add_argument("union", type=Path, help="stdlib_api_union.jsonl from the union command")
    parser.add_argument("--target-version", help="version the site shows (default: the second-highest)")
    parser.add_argument("-o", "--output", type=Path, default=Path("site"))
    parser.add_argument(
        "--inventory-dir",
        type=Path,
        metavar="DIR",
        help="read <version>.inv from here instead of fetching it",
    )
    parser.add_argument("--run-url", help="address of the run the data came from, linked in the footer")


def run(options: argparse.Namespace) -> None:
    """Build the site."""
    coverage = Coverage(list(read_records(options.union)), Inventories(options.inventory_dir))
    site = Site(coverage, coverage.target(options.target_version), options.run_url)
    site.write(options.output)
    print(f"wrote {len(site.pages) + 2} pages to {options.output}")
