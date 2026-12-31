"""Tests for the site builder."""

import argparse
import json
import zlib
from pathlib import Path

from cpython_docs_compendium import site
from cpython_docs_compendium.site import Markup, render


def test_values_are_escaped_and_markup_is_not() -> None:
    signature = "(value: list[int] = <object object>)"
    emphasis = Markup("<em>kept</em>")

    assert render(t"<td>{signature}</td>{emphasis}{[1, None, 'a&b']}{1234:,}") == (
        "<td>(value: list[int] = &lt;object object&gt;)</td><em>kept</em>1a&amp;b1,234"
    )


def test_site_has_a_page_per_top_level_module(tmp_path: Path) -> None:
    cells = ["linux-py3.14", "linux-py3.15", "windows-py3.14"]
    shared = {"is_dunder": False, "doc_firstline": "", "aliases": [], "cells": cells, "added_in": "<=3.14"}
    union = [
        shared | {"qualname": "os", "kind": "module", "module": "os", "signature": None},
        shared | {"qualname": "os.fork", "kind": "function", "module": "os", "signature": "()", "cells": cells[:2]},
        shared | {"qualname": "os.path.join", "kind": "function", "module": "os.path", "signature": "(a, *p)"},
        shared | {"qualname": "json.<odd>", "kind": "data", "module": "json", "signature": None},
    ]
    union_path = tmp_path / "union.jsonl"
    union_path.write_text("".join(json.dumps(entry) + "\n" for entry in union))
    header = b"# Sphinx inventory version 2\n# Project: Python\n# Version: 3.14\n# The remainder is zlib.\n"
    entries = b"os py:module 1 library/os.html#module-$ -\nos.fork py:function 1 library/os.html#$ -\n"
    for version in ("3.14", "3.15"):
        (tmp_path / f"{version}.inv").write_bytes(header + zlib.compress(entries))

    site.run(
        argparse.Namespace(
            union=union_path,
            target_version=None,
            output=tmp_path / "site",
            inventory_dir=tmp_path,
            run_url=None,
        ),
    )

    assert sorted(path.name for path in (tmp_path / "site" / "modules").iterdir()) == ["json.html", "os.html"]
    os_page = (tmp_path / "site" / "modules" / "os.html").read_text()
    assert 'href="https://docs.python.org/3.14/library/os.html#os.fork"' in os_page
    assert "linux only" in os_page
    assert "<code>os.path</code>" in os_page
    assert "&lt;odd&gt;" in (tmp_path / "site" / "modules" / "json.html").read_text()
    assert (tmp_path / "site" / "site.css").exists()
    assert json.loads((tmp_path / "site" / "missing.jsonl").read_text().splitlines()[0])["qualname"] == "json.<odd>"
