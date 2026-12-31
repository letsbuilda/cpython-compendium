"""Build the site: a reference to the target version's standard library, module by module."""

import argparse
import hashlib
import html
import json
import re
import shutil
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from importlib import resources
from pathlib import Path
from string.templatelib import Template
from urllib.parse import urljoin

from .common import Record, format_version, write_records
from .common import read_records as read_union
from .coverage import Coverage, Inventories, VersionCoverage, docs_name, percent
from .introspect import SKIPPED_MODULES, TEST_PACKAGES, is_dunder, is_private
from .union import find_cells

REPOSITORY_URL = "https://github.com/letsbuilda/cpython-docs-compendium"
STATIC_FILES = ("site.css", "site.js")
# Runs before the page paints, so a chosen theme never flashes the other one.
THEME_SCRIPT = "document.documentElement.dataset.theme = localStorage.getItem('theme') || 'system'"
GITHUB_MARK = (
    "M8 0c4.42 0 8 3.58 8 8a8.013 8.013 0 0 1-5.45 7.59c-.4.08-.55-.17-.55-.38 0-.27.01-1.13.01-2.2 "
    "0-.75-.25-1.23-.54-1.48 1.78-.2 3.65-.88 3.65-3.95 0-.88-.31-1.59-.82-2.15.08-.2.36-1.02-.08-2.12 "
    "0 0-.67-.22-2.2.82-.64-.18-1.32-.27-2-.27-.68 0-1.36.09-2 .27-1.53-1.03-2.2-.82-2.2-.82-.44 1.1-.16 "
    "1.92-.08 2.12-.51.56-.82 1.28-.82 2.15 0 3.06 1.86 3.75 3.64 3.95-.23.2-.44.55-.51 1.07-.46.21-1.61.55"
    "-2.33-.66-.15-.24-.6-.83-1.23-.82-.67.01-.27.38.01.53.34.19.73.9.82 1.13.16.45.68 1.31 2.69.94 0 .67.01 "
    "1.3.01 1.49 0 .21-.15.45-.55.38A7.995 7.995 0 0 1 0 8c0-4.42 3.58-8 8-8Z"
)
KINDS = ("module", "class", "exception", "function", "method", "property", "descriptor", "data")
KEYWORDS = {"class": "class", "exception": "exception", "module": "module", "property": "property"}
PEP_LINK = re.compile(r"https://peps\.python\.org/pep-(\d{4})/")
NOTICE_LINK = re.compile(r'href="(\.\./whatsnew/[^"]+)"')
INLINE_CODE = re.compile(r"``(.+?)``")

REASONS = {
    "special": (
        "Special methods",
        "Methods such as __eq__ that the docs describe once, on object. The reference leaves dunder methods out.",
    ),
    "private": ("Private names", "Names that start with an underscore, which the reference leaves out."),
    "skipped": ("Not scanned", "Packages the nightly run does not import, such as the test suite."),
    "attribute": (
        "Attributes of a value",
        "Members of something that only exists at run time, such as a field of sys.flags or an instance attribute.",
    ),
    "unknown": ("Not found", "Names no interpreter exposed, for a reason this site cannot tell."),
}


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


def prose(text: str) -> list[Template]:
    """Return a docstring as paragraphs, keeping indented and doctest blocks as written."""
    blocks = []
    for block in re.split(r"\n\s*\n", text):
        lines = block.splitlines()
        if any(line.startswith((">>>", "    ", "\t")) for line in lines):
            blocks.append(t"<pre>{block}</pre>")
        else:
            code = INLINE_CODE.sub(r"<code>\1</code>", html.escape(" ".join(line.strip() for line in lines)))
            blocks.append(t"<p>{Markup(code)}</p>")
    return blocks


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

    @property
    def address(self) -> str:
        """Return the entity's place on the site, from the site root."""
        return f"modules/{self.top_level}.html#{self.name}"

    def notes(self, all_families: list[str], floor: str) -> list[Template]:
        """Return the tags saying where and since when the entity exists."""
        notes = []
        if self.record["added_in"] != f"<={floor}":
            notes.append(t'<span class="tag">new in {self.record["added_in"]}</span>')
        if self.families != all_families:
            notes.append(t'<span class="tag">{", ".join(self.families)} only</span>')
        return notes

    def entry(self, all_families: list[str], floor: str) -> Template:
        """Return the entity's reference entry."""
        record = self.record
        if self.documented_as is None:
            docs = t'<span class="tag undocumented">not in the official docs</span>'
        else:
            docs = t'<a class="tag" href="{self.docs_url}">official docs</a>'
        signature = record["signature"] if record["kind"] != "module" else None
        depth = min(self.short_name.count("."), 2) if record["kind"] != "module" else 0
        state = "documented" if self.documented_as else "missing"
        keyword = KEYWORDS.get(record["kind"])
        return t"""<article class="entry depth-{depth}" id="{self.name}"
 data-status="{state}" data-kind="{record["kind"]}" data-name="{self.name.lower()}">
<header>
<h3><span class="keyword">{keyword}</span>
<a href="#{self.name}"><code>{self.short_name}</code></a><span class="signature">{signature}</span></h3>
<p class="tags"><span class="tag kind">{record["kind"]}</span>{self.notes(all_families, floor)}{docs}</p>
</header>
<div class="doc">{prose(record.get("doc") or record["doc_firstline"])}</div>
</article>
"""


@dataclass
class Removed:
    """A documented name that an older Python had and the target does not."""

    name: str
    removed_in: str
    docs_url: str
    peps: list[str]
    notice: str | None

    def why(self) -> list[Template]:
        """Return links to the reason: the PEPs, or else the removal notice in What's New."""
        if self.peps:
            return [t'<a class="pep" href="https://peps.python.org/pep-{pep}/">PEP {int(pep)}</a>' for pep in self.peps]
        return [t'<a class="pep" href="{self.notice}">Removal notice</a>'] if self.notice else []


@dataclass
class Site:
    """Everything the pages are built from."""

    coverage: Coverage
    target: VersionCoverage
    cells: Path | None
    run_url: str | None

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
    def pages(self) -> dict[str, list[Entity]]:
        """Return the entities of each top-level module."""
        pages: defaultdict[str, list[Entity]] = defaultdict(list)
        for entity in self.entities:
            pages[entity.top_level].append(entity)
        return dict(sorted(pages.items()))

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
                if gone["kind"] == "module" and docs_name(gone["qualname"]) == name:
                    page = self.coverage.inventories.page(address)
                    peps = sorted(set(PEP_LINK.findall(page)))
                    if found := NOTICE_LINK.search(page):
                        notice = urljoin(address, html.unescape(found[1]))
                removed.append(Removed(name, gone["removed_in"], address, peps, notice))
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

    @cached_property
    def static_version(self) -> str:
        """Return a short hash of the static files, so a browser never keeps a stale stylesheet."""
        digest = hashlib.sha256()
        for name in STATIC_FILES:
            digest.update((resources.files(__package__) / name).read_bytes())
        return digest.hexdigest()[:10]

    def page(self, title: str, root: str, body: Template) -> str:
        """Wrap a page body in the shared layout."""
        return render(
            t"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<script>{Markup(THEME_SCRIPT)}</script>
<link rel="stylesheet" href="{root}site.css?v={self.static_version}">
</head>
<body data-root="{root}">
<header class="masthead">
<a class="brand" href="{root}index.html">CPython docs compendium</a>
<div class="search">
<input type="search" id="search" placeholder="Search every name" aria-label="Search every name" autocomplete="off">
<ol id="results" hidden></ol>
</div>
<nav>
<a href="{root}index.html">Modules</a>
<a href="{root}meta/index.html">Meta</a>
<a class="source" href="{REPOSITORY_URL}">
<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path fill="currentColor" d="{GITHUB_MARK}"/></svg>
Source</a>
<select id="theme" aria-label="Theme">
<option value="system">System theme</option>
<option value="light">Light</option>
<option value="dark">Dark</option>
</select>
</nav>
</header>
<main>
{body}
</main>
<script src="{root}site.js?v={self.static_version}" defer></script>
</body>
</html>
""",
        )

    def index(self) -> str:
        """Return the home page: every module, and the ones that have left."""
        cards = []
        for module, entities in self.pages.items():
            head = next((entity for entity in entities if entity.name == module), entities[0])
            summary = head.record["doc_firstline"] if head.name == module else ""
            cards.append(
                t"""<li data-name="{module.lower()}"><a href="modules/{module}.html"><code>{module}</code></a>
<span class="summary">{summary}</span>{head.notes(self.families, self.floor) if head.name == module else ""}</li>
""",
            )
        removed_modules = [
            t"""<tr><th scope="row"><a href="{entry.docs_url}"><code>{entry.name}</code></a></th>
<td>{entry.removed_in}</td>
<td>{entry.why()}</td></tr>
"""
            for entry in self.docs_only[0]
            if "." not in entry.name and self.departed[entry.name]["kind"] == "module"
        ]
        body = t"""<section class="first">
<h1>Modules</h1>
<input type="search" id="module-filter" placeholder="Filter modules" aria-label="Filter modules">
<ul class="modules" id="modules">
{cards}</ul>
</section>

<section>
<h2>No longer in the standard library</h2>
<p class="lede">Modules an older Python had. The official docs keep a page for each that says where it went.</p>
<table class="plain">
<thead><tr><th>Module</th><th>Removed in</th><th>Why</th></tr></thead>
<tbody>
{removed_modules}</tbody>
</table>
</section>
"""
        return self.page("CPython docs compendium", "", body)

    def module(self, module: str, entities: list[Entity]) -> str:
        """Return one top-level module's page, a section per submodule."""
        sections: defaultdict[str, list[Entity]] = defaultdict(list)
        for entity in entities:
            sections[entity.module].append(entity)
        blocks = []
        for submodule, members in sections.items():
            head = next((member for member in members if member.name == submodule), None)
            if head is None:
                intro = t""
            else:
                docs = (
                    t'<a class="tag" href="{head.docs_url}">official docs</a>'
                    if head.docs_url
                    else t'<span class="tag undocumented">not in the official docs</span>'
                )
                intro = t"""<p class="tags">{head.notes(self.families, self.floor)}{docs}</p>
<div class="doc">{prose(head.record.get("doc") or head.record["doc_firstline"])}</div>"""
            state = "documented" if head and head.documented_as else "missing"
            blocks.append(
                t"""<section class="submodule" id="{submodule}" data-status="{state}">
<h2><a href="#{submodule}"><code>{submodule}</code></a></h2>
{intro}
{[member.entry(self.families, self.floor) for member in members if member is not head]}</section>
""",
            )
        contents = [t'<li><a href="#{submodule}"><code>{submodule}</code></a></li>' for submodule in sections]
        kinds = sorted({entity.record["kind"] for entity in entities}, key=KINDS.index)
        body = t"""<div class="reference">
<aside>
<p class="eyebrow"><a href="../index.html">Modules</a></p>
<form class="controls" id="entity-filter">
<input type="search" name="text" placeholder="Filter this page" aria-label="Filter this page">
<select name="kind" aria-label="Kind">
<option value="">Every kind</option>
{[t"<option>{kind}</option>" for kind in kinds]}
</select>
<label><input type="checkbox" name="status" value="missing"> Only what the official docs leave out</label>
<output id="shown"></output>
</form>
<ol class="contents">
{contents}</ol>
</aside>
<div class="entries">
<h1><code>{module}</code></h1>
{blocks}</div>
</div>
"""
        return self.page(f"{module} · CPython docs compendium", "../", body)

    def meta(self) -> str:
        """Return the coverage page: how much of each version, kind and module the docs list."""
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
<th scope="row" data-value="{module}"><a href="../modules/{module}.html"><code>{module}</code></a></th>
<td data-value="{len(entities)}">{len(entities):,}</td>
<td data-value="{documented}">{documented:,}</td>
<td data-value="{len(entities) - documented}">{len(entities) - documented:,}</td>
<td data-value="{percent(documented, len(entities))}">{bar(documented, len(entities))}</td>
</tr>
""",
            )
        versions = list(self.coverage.versions)
        source = t'<a href="{self.run_url}">this run</a>' if self.run_url else "the latest run"
        body = t"""<section class="hero">
<p class="eyebrow">Meta</p>
<h1>How much the official docs cover</h1>
<p class="lede">Each night every supported Python, on each operating system, is asked what its standard library
contains. The answers are merged and checked against the index of docs.python.org.</p>
<dl class="tiles">
<div><dt>Names found</dt><dd>{surface:,}</dd></div>
<div><dt>Documented</dt><dd>{covered:,}</dd></div>
<div><dt>Missing</dt><dd>{missing:,}</dd></div>
<div><dt><a href="docs-only.html">Docs only</a></dt><dd>{len(target.docs_only):,}</dd></div>
</dl>
<p class="downloads">Data: <a href="missing.jsonl">every missing name</a> (JSON lines) and
<a href="coverage.json">the counts per version and module</a> (JSON).
These numbers are for Python {target.version}, as seen on {", ".join(self.families)}, compared across
{versions[0]} to {versions[-1]}, from {source} of the nightly introspection.</p>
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
<h2>By module</h2>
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
        return self.page("Meta · CPython docs compendium", "../", body)

    def docs_only_page(self) -> str:
        """Return the page of documented names the target does not expose, by reason."""
        removed, reasons = self.docs_only
        removed_rows = [
            t"""<tr><th scope="row"><a href="{entry.docs_url}"><code>{entry.name}</code></a></th>
<td>{entry.removed_in}</td>
<td>{entry.why()}</td></tr>
"""
            for entry in removed
        ]
        sections = [
            t"""<section class="submodule">
<h2>{REASONS[reason][0]} <span class="count">{len(reasons[reason]):,}</span></h2>
<p class="lede">{REASONS[reason][1]}</p>
<ul class="names">
{[t'<li><a href="{self.target.docs_url(name)}"><code>{name}</code></a></li>' for name in reasons[reason]]}
</ul>
</section>
"""
            for reason in REASONS
            if reasons[reason]
        ]
        body = t"""<p class="eyebrow"><a href="index.html">Meta</a></p>
<h1>In the docs only</h1>
<p class="lede"><strong>{len(self.target.docs_only):,}</strong> names are in the docs.python.org index and not in
the reference here. Each is listed under the reason.</p>

<section class="submodule">
<h2>Removed <span class="count">{len(removed):,}</span></h2>
<p class="lede">Names an older Python had. The docs keep them to say where they went.</p>
<table class="plain">
<thead><tr><th>Name</th><th>Removed in</th><th>Why</th></tr></thead>
<tbody>
{removed_rows}</tbody>
</table>
</section>

{sections}"""
        return self.page("Docs only · CPython docs compendium", "../", body)

    def write(self, directory: Path) -> None:
        """Write every page and static file."""
        for folder in ("modules", "meta"):
            (directory / folder).mkdir(parents=True, exist_ok=True)
        for name in STATIC_FILES:
            shutil.copyfile(str(resources.files(__package__) / name), directory / name)
        pages = {
            "index.html": self.index(),
            "meta/index.html": self.meta(),
            "meta/docs-only.html": self.docs_only_page(),
        }
        pages |= {f"modules/{module}.html": self.module(module, entities) for module, entities in self.pages.items()}
        for path, content in pages.items():
            (directory / path).write_text(content, newline="\n")
        search = [[entity.name, entity.record["kind"], entity.top_level] for entity in self.entities]
        (directory / "search.json").write_text(json.dumps(search, separators=(",", ":")), newline="\n")
        self.coverage.write_summary(directory / "meta" / "coverage.json", self.target)
        write_records(directory / "meta" / "missing.jsonl", self.target.gap())


def configure(parser: argparse.ArgumentParser) -> None:
    """Add the site command's arguments."""
    parser.add_argument("union", type=Path, help="stdlib_api_union.jsonl from the union command")
    parser.add_argument("--cells", type=Path, metavar="DIR", help="the dumps, to show the target version's own text")
    parser.add_argument("--target-version", help="version the site shows (default: the second-highest)")
    parser.add_argument("-o", "--output", type=Path, default=Path("site"))
    parser.add_argument(
        "--inventory-dir",
        type=Path,
        metavar="DIR",
        help="read <version>.inv and docs pages from here instead of fetching them",
    )
    parser.add_argument("--run-url", help="address of the run the data came from, linked on the Meta page")


def run(options: argparse.Namespace) -> None:
    """Build the site."""
    coverage = Coverage(list(read_union(options.union)), Inventories(options.inventory_dir))
    site = Site(coverage, coverage.target(options.target_version), options.cells, options.run_url)
    site.write(options.output)
    print(f"wrote {len(site.pages) + 3} pages to {options.output}")
