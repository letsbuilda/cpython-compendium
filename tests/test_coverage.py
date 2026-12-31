"""Tests for the coverage diff against the docs inventories."""

import argparse
import json
import zlib
from pathlib import Path

from cpython_docs_compendium import coverage
from cpython_docs_compendium.coverage import docs_names, python_names


def inventory(*entries: str) -> bytes:
    """Build a Sphinx ``objects.inv`` from ``name domain:role`` entries."""
    header = "# Sphinx inventory version 2\n# Project: Python\n# Version: 3.15\n# The remainder is zlib.\n"
    body = "".join(f"{entry} 1 library/page.html#$ -\n" for entry in entries)
    return header.encode() + zlib.compress(body.encode())


def record(qualname: str, kind: str = "function", aliases: tuple[str, ...] = ()) -> dict[str, object]:
    """Build a union record seen on Linux in 3.14 and 3.15."""
    return {
        "qualname": qualname,
        "kind": kind,
        "module": qualname.rpartition(".")[0],
        "is_dunder": False,
        "signature": "()",
        "doc_resolved": True,
        "aliases": list(aliases),
        "cells": ["linux-py3.14", "linux-py3.15"],
    }


def test_inventory_keeps_only_the_python_domain() -> None:
    names = python_names(inventory("os.fork py:function", "bltin-types std:label", "os.path py:module"))

    assert names == {"os.fork": "library/page.html#os.fork", "os.path": "library/page.html#os.path"}


def test_member_of_an_aliased_class_gets_the_alias_name() -> None:
    aliases = {"asyncio.futures.Future": ["asyncio.Future"]}

    assert "asyncio.Future.result" in docs_names("asyncio.futures.Future.result", aliases)


def test_platform_modules_are_named_as_the_docs_name_them() -> None:
    assert docs_names("posix.fork", {}) == {"os.fork"}
    assert docs_names("builtins.len", {}) == {"len"}


def test_coverage_writes_the_gap_for_the_target_version(tmp_path: Path) -> None:
    union = [
        record("os.fork"),
        record("asyncio.futures.Future", kind="class", aliases=("asyncio.Future",)),
        record("asyncio.futures.Future.result", kind="method"),
        record("os.undocumented"),
    ]
    union_path = tmp_path / "union.jsonl"
    union_path.write_text("".join(json.dumps(entry) + "\n" for entry in union))
    documented = inventory("os.fork py:function", "asyncio.Future.result py:method", "os.removed py:function")
    for version in ("3.14", "3.15"):
        (tmp_path / f"{version}.inv").write_bytes(documented)

    coverage.run(
        argparse.Namespace(
            union=union_path,
            target_version=None,
            output=tmp_path / "coverage.json",
            gap_out=tmp_path / "gap.jsonl",
            inventory_dir=tmp_path,
            md_summary=str(tmp_path / "summary.md"),
        ),
    )

    summary = json.loads((tmp_path / "coverage.json").read_text())
    gap = [json.loads(line)["qualname"] for line in (tmp_path / "gap.jsonl").read_text().splitlines()]
    assert summary["target_version"] == "3.14"
    assert summary["versions"]["3.14"]["covered"] == 2
    assert summary["versions"]["3.14"]["docs_only"] == 1
    assert gap == ["asyncio.futures.Future", "os.undocumented"]
    assert "## Missing from the 3.14 docs: 2" in (tmp_path / "summary.md").read_text()
