#!/usr/bin/env python3
"""Dump the standard library's public API, as this interpreter sees it, to JSON lines.

This file runs on every interpreter in the matrix, so it is standalone: standard
library only, no imports from the rest of the package, and Python 3.10 syntax.

    python introspect.py [-o stdlib_api.jsonl] [--include-dunders] [--include-private]
"""

import argparse
import contextlib
import importlib
import inspect
import io
import json
import os
import pkgutil
import platform
import re
import sys
import warnings
from collections import Counter
from collections.abc import Generator, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple, TypeAlias

Record: TypeAlias = dict[str, Any]

SKIPPED_MODULES = {
    "antigravity",  # opens a web browser
    "this",  # prints
    "__hello__",  # prints
    "__phello__",  # prints
    "__main__",  # is this script
    "test",
    "idlelib",
    "turtledemo",
    "lib2to3",
}
TEST_PACKAGES = {"test", "tests"}
SIGNATURE_KINDS = {"function", "method", "class", "exception"}
MEMORY_ADDRESS = re.compile(r" at 0x[0-9A-Fa-f]+")
PREFIX_PLACEHOLDER = "<prefix>"
DOC_FIRSTLINE_LIMIT = 100
TOP_MODULES = 12
FAILED_PREVIEW = 18


def is_dunder(name: str) -> bool:
    """Return whether ``name`` is a ``__dunder__``."""
    return len(name) > len("____") and name.startswith("__") and name.endswith("__")


def is_private(name: str) -> bool:
    """Return whether ``name`` is ``_``-prefixed and not a dunder."""
    return name.startswith("_") and not is_dunder(name)


def last_part(name: str) -> str:
    """Return the part of a dotted name after its last dot."""
    return name.rpartition(".")[-1]


@contextlib.contextmanager
def silenced() -> Generator[None]:
    """Swallow whatever an import prints or warns about."""
    sink = io.StringIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            yield


class StableDefault:
    """Stand-in for a parameter default whose own repr differs between runs."""

    def __init__(self, text: str) -> None:
        self.text = text

    def __repr__(self) -> str:
        """Return the stand-in text."""
        return self.text


def install_prefixes() -> list[str]:
    """Return every spelling of this interpreter's install location, longest first."""
    locations = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix}
    locations |= {os.path.realpath(location) for location in locations}
    # A Windows path inside a quoted default has its backslashes doubled.
    spellings = locations | {repr(location)[1:-1] for location in locations}
    return sorted(spellings, key=lambda spelling: (-len(spelling), spelling))


INSTALL_PREFIXES = install_prefixes()


def stable_text(text: str) -> str:
    """Strip memory addresses and the install location, which differ between runs."""
    text = MEMORY_ADDRESS.sub("", text)
    for prefix in INSTALL_PREFIXES:
        text = text.replace(prefix, PREFIX_PLACEHOLDER)
    return text


def stable_signature(signature: inspect.Signature) -> str:
    """Render a signature so the same build always yields the same text."""
    parameters = []
    for parameter in signature.parameters.values():
        default = parameter.default
        if default is os.environ:
            parameters.append(parameter.replace(default=StableDefault("os.environ")))
        elif isinstance(default, str) and default == sys.executable:
            parameters.append(parameter.replace(default=StableDefault("sys.executable")))
        else:
            parameters.append(parameter)
    return stable_text(str(signature.replace(parameters=parameters)))


def signature_of(entity: object) -> tuple[str | None, str]:
    """Return (signature, source), where source is ``inspect``, ``text_signature`` or ``none``."""
    if callable(entity):
        # signature() evaluates __text_signature__ defaults, which can raise anything.
        with contextlib.suppress(Exception):
            return stable_signature(inspect.signature(entity)), "inspect"
    text_signature = getattr(entity, "__text_signature__", None)
    return (text_signature, "text_signature") if text_signature else (None, "none")


def docstring_of(entity: object) -> tuple[bool, str]:
    """Return (has_own_doc, resolved docstring)."""
    own_doc = getattr(entity, "__doc__", None)
    if (
        own_doc is not None
        and not isinstance(entity, type)
        and not inspect.ismodule(entity)
        and own_doc == getattr(type(entity), "__doc__", None)
    ):
        # A plain value (math.pi) reaches its type's docstring, which documents the type.
        return False, ""
    resolved_doc = inspect.getdoc(entity)
    # A docstring can be any object; only text is documentation.
    return bool(own_doc), stable_text(resolved_doc.strip()) if isinstance(resolved_doc, str) else ""


def kind_of(entity: object, *, in_class: bool) -> str:
    """Classify an entity as module/class/exception/property/descriptor/method/function/data."""
    if inspect.ismodule(entity):
        return "module"
    if isinstance(entity, type):
        return "exception" if issubclass(entity, BaseException) else "class"
    if isinstance(entity, property):
        return "property"
    if inspect.isgetsetdescriptor(entity) or inspect.ismemberdescriptor(entity):
        return "descriptor"
    if inspect.isroutine(entity):
        return "method" if in_class else "function"
    return "data"


def unwrapped(entity: object) -> object:
    """Return the function inside a staticmethod or classmethod, which hides signature and doc."""
    return entity.__func__ if isinstance(entity, (staticmethod, classmethod)) else entity


class Name(NamedTuple):
    """One name an entity is reachable under."""

    qualname: str
    module: str
    parent: str
    in_class: bool = False
    exported: bool = False

    def child(self, short_name: str) -> "Name":
        """Return the name of a class member."""
        return Name(f"{self.qualname}.{short_name}", self.module, self.qualname, in_class=True)

    def rank(self, entity: object) -> tuple[bool, bool, bool, int, str]:
        """Sort key for choosing an entity's canonical name among its re-exports; lowest wins."""
        owner = getattr(entity, "__module__", None)
        owner = owner if isinstance(owner, str) else ""
        # _operator is the implementation of operator, _io of io.
        owned = self.module in {owner, owner.lstrip("_")}
        return (not owned, not self.exported, self.in_class, self.qualname.count("."), self.qualname)


@dataclass
class Walker:
    """Walks the standard library, recording each entity once under its canonical name."""

    include_dunders: bool = False
    include_private: bool = False
    records: dict[str, Record] = field(default_factory=dict)
    scanned: int = 0
    failed: list[str] = field(default_factory=list)
    canonical: dict[int, str] = field(default_factory=dict)
    # Names seen for an entity before its defining module was walked.
    pending: dict[int, tuple[object, list[Name]]] = field(default_factory=dict)

    def hidden(self, short_name: str) -> bool:
        """Return whether a member name is filtered out by the include flags."""
        return (is_dunder(short_name) and not self.include_dunders) or (
            is_private(short_name) and not self.include_private
        )

    def run(self) -> list[Record]:
        """Walk every module and return the records sorted by qualname."""
        for name, module in self.modules():
            self.scanned += 1
            if module is None:
                self.failed.append(name)
                continue
            self.record(Name(name, name, name.rpartition(".")[0]), "module", module)
            try:
                self.walk_module(module)
            except Exception as error:  # noqa: BLE001
                self.failed.append(f"{name} (walk: {error!r})")
        self.promote_pending()
        records = sorted(self.records.values(), key=lambda entry: entry["qualname"])
        for entry in records:
            entry["aliases"].sort()
        return records

    def modules(self) -> Iterator[tuple[str, ModuleType | None]]:
        """Yield (name, module or None when it cannot be imported) for every module to document."""
        visited: set[str] = set()
        for top_level in sorted(sys.stdlib_module_names):
            if self.include_private or not is_private(top_level):
                yield from self.module_tree(top_level, visited)

    def module_tree(self, name: str, visited: set[str]) -> Iterator[tuple[str, ModuleType | None]]:
        """Yield a module and, recursively, its submodules."""
        if name in visited:
            return
        visited.add(name)
        if name in SKIPPED_MODULES or last_part(name) in SKIPPED_MODULES | TEST_PACKAGES:
            return
        module = import_module(name)
        yield name, module
        if module is None or not hasattr(module, "__path__"):
            return
        try:
            with silenced():
                submodules = {info.name for info in pkgutil.iter_modules(module.__path__, name + ".")}
        except Exception:  # noqa: BLE001
            submodules = set()
        # collections.abc has no file since 3.13: it is only registered in sys.modules.
        submodules |= {
            registered
            for registered, value in list(sys.modules.items())
            if registered.startswith(name + ".") and "." not in registered[len(name) + 1 :] and inspect.ismodule(value)
        }
        for submodule in sorted(submodules):
            short_name = last_part(submodule)
            # A __main__ submodule runs code on import (tkinter opens a window).
            if is_dunder(short_name) or (is_private(short_name) and not self.include_private):
                continue
            yield from self.module_tree(submodule, visited)

    def walk_module(self, module: ModuleType) -> None:
        """Record every member a module defines, and note the ones it re-exports."""
        module_name = module.__name__
        declared = vars(module).get("__all__")
        exports = {name for name in declared if isinstance(name, str)} if isinstance(declared, (list, tuple)) else set()
        # vars(), not getattr(), so a lazy module __getattr__ never runs.
        for short_name, value in sorted(vars(module).items()):
            if self.hidden(short_name) or inspect.ismodule(value):
                continue
            name = Name(f"{module_name}.{short_name}", module_name, module_name, exported=short_name in exports)
            try:
                owner = getattr(value, "__module__", None)
                # A value has no identity to alias by, so a re-exported one is recorded here.
                if owner is not None and owner != module_name and kind_of(value, in_class=False) != "data":
                    self.note_alias(value, name)
                else:
                    self.process(value, name)
            except Exception as error:  # noqa: BLE001
                self.failed.append(f"{name.qualname} ({error!r})")

    def process(self, entity: object, name: Name) -> None:
        """Record an entity under ``name``, or as an alias when it is already recorded."""
        entity = unwrapped(entity)
        kind = kind_of(entity, in_class=name.in_class)
        if kind == "data":
            # Small ints and interned strings share id() across the stdlib, so no aliasing.
            if name.qualname not in self.records:
                self.record(name, kind, entity)
            return
        if id(entity) in self.canonical:
            self.attach(self.canonical[id(entity)], name.qualname)
            return
        self.canonical[id(entity)] = name.qualname
        self.record(name, kind, entity)
        _, earlier_names = self.pending.pop(id(entity), (None, []))
        for earlier_name in earlier_names:
            self.attach(name.qualname, earlier_name.qualname)
        if kind in {"class", "exception"}:
            self.walk_class(entity, name)

    def walk_class(self, owner: object, name: Name) -> None:
        """Record the members a class defines itself, and every field of a named tuple."""
        owner_qualname = getattr(owner, "__qualname__", None)
        members = dict(vars(owner))
        if isinstance(owner, type) and issubclass(owner, tuple):
            # inspect.FrameInfo gets its fields from a private named tuple it is built on.
            for field_name in getattr(owner, "_fields", ()):
                if isinstance(field_name, str):
                    members.setdefault(field_name, inspect.getattr_static(owner, field_name, None))
        for short_name, value in sorted(members.items()):
            if self.hidden(short_name):
                continue
            member = unwrapped(value)
            member_qualname = getattr(member, "__qualname__", None)
            defined_elsewhere = (
                owner_qualname is not None
                and member_qualname is not None
                and (isinstance(member, type) or inspect.isroutine(member))
                and member_qualname != f"{owner_qualname}.{short_name}"
            )
            if defined_elsewhere:
                # HTTPConnection.response_class is HTTPResponse, defined at module level.
                self.note_alias(member, name.child(short_name))
            else:
                self.process(member, name.child(short_name))

    def note_alias(self, entity: object, name: Name) -> None:
        """Attach ``name`` as an alias, now or once the entity gets its canonical record."""
        if id(entity) in self.canonical:
            self.attach(self.canonical[id(entity)], name.qualname)
        else:
            self.pending.setdefault(id(entity), (entity, []))[1].append(name)

    def promote_pending(self) -> None:
        """Give a canonical record to entities whose defining module was never walked."""
        # functools.reduce lives in the private _functools. Promoting a class can add
        # its members to pending, so drain until empty.
        while self.pending:
            object_id, (entity, names) = next(iter(self.pending.items()))
            self.process(entity, min(names, key=lambda name: name.rank(entity)))
            self.pending.pop(object_id, None)

    def attach(self, canonical: str, alias: str) -> None:
        """Add ``alias`` to the record known as ``canonical``."""
        existing = self.records.get(canonical)
        if existing is not None and alias != canonical and alias not in existing["aliases"]:
            existing["aliases"].append(alias)

    def record(self, name: Name, kind: str, entity: object) -> None:
        """Store the record for one entity."""
        signature, signature_source = signature_of(entity) if kind in SIGNATURE_KINDS else (None, "n/a")
        has_own_doc, doc = docstring_of(entity)
        self.records[name.qualname] = {
            "qualname": name.qualname,
            "kind": kind,
            "module": name.module,
            "parent": name.parent or None,
            # __future__ is a documented module, not a data-model dunder.
            "is_dunder": kind != "module" and is_dunder(last_part(name.qualname)),
            "signature": signature,
            "sig_source": signature_source,
            "doc_own": has_own_doc,
            "doc_resolved": bool(doc),
            "doc_firstline": doc.splitlines()[0][:DOC_FIRSTLINE_LIMIT] if doc else "",
            "doc": doc,
            "aliases": [],
        }


def import_module(name: str) -> ModuleType | None:
    """Import ``name``, or return ``None`` when this build cannot."""
    print(f"  importing {name}", flush=True)
    try:
        with silenced():
            return importlib.import_module(name)
    except KeyboardInterrupt:
        raise
    except BaseException:  # noqa: BLE001
        return None


def percent(part: int, whole: int) -> str:
    """Return ``part`` of ``whole`` as a whole percentage."""
    return f"{100 * part // whole}%" if whole else "n/a"


@dataclass
class Summary:
    """The counts reported for one run."""

    records: list[Record]
    scanned: int
    failed: list[str]

    def __post_init__(self) -> None:
        """Derive the counts."""
        callables = [entry for entry in self.records if entry["kind"] in {"function", "method"}]
        self.total = len(self.records)
        self.kinds = Counter(entry["kind"] for entry in self.records)
        self.callables = len(callables)
        self.with_signature = sum(1 for entry in callables if entry["signature"])
        self.with_docstring = sum(1 for entry in self.records if entry["doc_resolved"])
        self.by_module = Counter(entry["qualname"].partition(".")[0] for entry in self.records)

    @property
    def signature_share(self) -> str:
        """Return callables with a signature, as ``n/total (percent)``."""
        return f"{self.with_signature}/{self.callables} ({percent(self.with_signature, self.callables)})"

    @property
    def docstring_share(self) -> str:
        """Return entities with a docstring, as ``n/total (percent)``."""
        return f"{self.with_docstring}/{self.total} ({percent(self.with_docstring, self.total)})"

    def print(self, output_path: str) -> None:
        """Print the console summary."""
        python_version = sys.version.split()[0]
        print(f"\nPython {python_version} on {sys.platform}")
        print(f"modules scanned         {self.scanned} ({len(self.failed)} not introspectable here)")
        print(f"entities                {self.total}")
        print("by kind                 " + ", ".join(f"{kind}={count}" for kind, count in self.kinds.most_common()))
        print(f"callables w/ signature  {self.signature_share}")
        print(f"entities w/ docstring   {self.docstring_share}")
        print(f"\ntop {TOP_MODULES} modules by entity count:")
        for module_name, count in self.by_module.most_common(TOP_MODULES):
            print(f"  {count:5d}  {module_name}")
        if self.failed:
            hidden = len(self.failed) - FAILED_PREVIEW
            more = f" (+{hidden} more)" if hidden > 0 else ""
            print(f"\nnot introspectable here: {', '.join(self.failed[:FAILED_PREVIEW])}{more}")
        print(f"\nwrote {self.total} records to {output_path}")

    def markdown(self) -> str:
        """Render the summary as Markdown."""
        python_version = sys.version.split()[0]
        failed = ", ".join(f"`{name}`" for name in sorted(self.failed)) if self.failed else "_none_"
        lines = [
            f"## stdlib introspection: Python {python_version} on `{sys.platform}`",
            "",
            "| metric | value |",
            "| --- | --- |",
            f"| platform | `{platform.platform()}` |",
            f"| modules scanned | {self.scanned} |",
            f"| modules not introspectable | {len(self.failed)} |",
            f"| total entities | {self.total} |",
            f"| callables w/ signature | {self.signature_share} |",
            f"| entities w/ docstring | {self.docstring_share} |",
            "",
            "### Entities by kind",
            "",
            "| kind | count |",
            "| --- | ---: |",
            *(f"| {kind} | {count} |" for kind, count in self.kinds.most_common()),
            "",
            "### Top modules by entity count",
            "",
            "| module | entities |",
            "| --- | ---: |",
            *(f"| `{name}` | {count} |" for name, count in self.by_module.most_common(TOP_MODULES)),
            "",
            f"### Not introspectable on this build ({len(self.failed)})",
            "",
            failed,
            "",
        ]
        return "\n".join(lines) + "\n"


def main(arguments: Sequence[str] | None = None) -> None:
    """Introspect the standard library and write the dump."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-o", "--output", default="stdlib_api.jsonl")
    parser.add_argument("--include-dunders", action="store_true", help="keep per-type dunder methods")
    parser.add_argument("--include-private", action="store_true", help="keep _-prefixed names")
    parser.add_argument(
        "--md-summary",
        metavar="PATH",
        default=os.environ.get("GITHUB_STEP_SUMMARY"),
        help="append the summary as Markdown here (default: $GITHUB_STEP_SUMMARY)",
    )
    parser.add_argument(
        "--min-entities",
        type=int,
        default=5000,
        help="exit non-zero below this many records, since a near-empty dump means a broken build",
    )
    options = parser.parse_args(arguments)

    walker = Walker(include_dunders=options.include_dunders, include_private=options.include_private)
    records = walker.run()
    # UTF-8 and LF on every platform, so a cell's bytes do not depend on its runner.
    with Path(options.output).open("w", encoding="utf-8", newline="\n") as output_file:
        output_file.writelines(json.dumps(entry) + "\n" for entry in records)

    summary = Summary(records, walker.scanned, walker.failed)
    summary.print(options.output)
    if options.md_summary:
        with Path(options.md_summary).open("a", encoding="utf-8", newline="\n") as summary_file:
            summary_file.write(summary.markdown())

    # Last, so a broken cell still leaves its dump and summary behind.
    if len(records) < options.min_entities:
        sys.exit(f"only {len(records)} records, fewer than --min-entities {options.min_entities}")


if __name__ == "__main__":
    main()
