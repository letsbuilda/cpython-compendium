"""Tests for the site builder."""

import argparse
import json
import zlib
from pathlib import Path

from cpython_docs_compendium import site
from cpython_docs_compendium.site import Markup, prose, render


def test_values_are_escaped_and_markup_is_not() -> None:
    signature = "(value: list[int] = <object object>)"
    emphasis = Markup("<em>kept</em>")

    assert render(t"<td>{signature}</td>{emphasis}{[1, None, 'a&b']}{1234:,}") == (
        "<td>(value: list[int] = &lt;object object&gt;)</td><em>kept</em>1a&amp;b1,234"
    )


def test_docstring_keeps_examples_as_written() -> None:
    text = "Join ``a`` and <b>.\nSecond line.\n\n>>> join(1,\n...      2)\n3"

    assert render(prose(text)) == (
        "<p>Join <code>a</code> and &lt;b&gt;. Second line.</p><pre>&gt;&gt;&gt; join(1,\n...      2)\n3</pre>"
    )


def test_site_is_a_reference_with_removed_names_set_apart(tmp_path: Path) -> None:
    both = ["linux-py3.14", "linux-py3.15", "windows-py3.14"]
    shared = {"is_dunder": False, "doc_firstline": "", "aliases": [], "added_in": "<=3.13", "removed_in": None}
    union = [
        shared | {"qualname": "os", "kind": "module", "module": "os", "signature": None, "cells": both},
        shared | {"qualname": "os.fork", "kind": "function", "module": "os", "signature": "()", "cells": both[:2]},
        shared
        | {"qualname": "os.path.join", "kind": "function", "module": "os.path", "signature": "()", "cells": both},
        shared | {"qualname": "json.<odd>", "kind": "data", "module": "json", "signature": None, "cells": both},
        shared | {"qualname": "os.environ", "kind": "data", "module": "os", "signature": None, "cells": both},
        shared
        | {"qualname": "imp", "kind": "module", "module": "imp", "signature": None, "cells": ["linux-py3.13"]}
        | {"removed_in": "3.14"},
    ]
    union_path = tmp_path / "union.jsonl"
    union_path.write_text("".join(json.dumps(entry) + "\n" for entry in union))
    cells = tmp_path / "cells"
    cells.mkdir()
    own_text = {"qualname": "os.fork", "doc": "Fork a child process.\n\n    pid = os.fork()", "signature": "()"}
    (cells / "stdlib_api_ubuntu-latest_py3.14.jsonl").write_text(json.dumps(own_text) + "\n")
    header = b"# Sphinx inventory version 2\n# Project: Python\n# Version: 3.14\n# The remainder is zlib.\n"
    entries = (
        b"os py:module 1 library/os.html#module-$ -\n"
        b"os.fork py:function 1 library/os.html#$ -\n"
        b"imp py:module 1 library/imp.html#module-$ -\n"
        b"imp.reload py:function 1 library/imp.html#$ -\n"
        b"os.environ.copy py:method 1 library/os.html#$ -\n"
    )
    for version in ("3.13", "3.14", "3.15"):
        (tmp_path / f"{version}.inv").write_bytes(header + zlib.compress(entries))
    stub = tmp_path / "docs.python.org" / "3.14" / "library" / "imp.html"
    stub.parent.mkdir(parents=True)
    stub.write_text('<a href="https://peps.python.org/pep-0594/">PEP 594</a>')

    site.run(
        argparse.Namespace(
            union=union_path,
            cells=cells,
            target_version=None,
            output=tmp_path / "site",
            inventory_dir=tmp_path,
            run_url=None,
        ),
    )

    built = tmp_path / "site"
    assert sorted(path.name for path in (built / "modules").iterdir()) == ["json.html", "os.html"]
    os_page = (built / "modules" / "os.html").read_text()
    assert 'href="https://docs.python.org/3.14/library/os.html#os.fork"' in os_page
    assert "linux only" in os_page
    assert "<pre>    pid = os.fork()</pre>" in os_page
    assert 'id="os.path.join"' in os_page
    assert "&lt;odd&gt;" in (built / "modules" / "json.html").read_text()
    home = (built / "index.html").read_text()
    assert 'href="https://peps.python.org/pep-0594/">PEP 594</a>' in home
    docs_only = (built / "meta" / "docs-only.html").read_text()
    assert docs_only.index("Removed") < docs_only.index("imp.reload") < docs_only.index("Attributes of a value")
    assert docs_only.index("Attributes of a value") < docs_only.index("os.environ.copy")
    assert ["os.fork", "function", "os"] in json.loads((built / "search.json").read_text())
    assert json.loads((built / "meta" / "missing.jsonl").read_text().splitlines()[0])["qualname"] == "json.<odd>"


def test_a_removal_without_a_pep_links_its_notice() -> None:
    notice = "https://docs.python.org/3.15/whatsnew/3.12.html#whatsnew312-removed-imp"
    assert notice in site.render(site.Removed("imp", "3.12", "", [], notice).why())
    assert "PEP 632" in site.render(site.Removed("distutils", "3.12", "", ["0632"], notice).why())
