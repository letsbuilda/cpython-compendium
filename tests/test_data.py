"""Tests for the data files."""

import argparse
import io
import json
import tarfile
import zlib
from pathlib import Path

from compendium import data


def test_data_files_set_removed_names_apart(tmp_path: Path) -> None:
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
    stub.write_text(
        '<a href="https://peps.python.org/pep-0594/">PEP 594</a><a href="../whatsnew/3.13.html#gone">notice</a>'
    )

    stub = b"import sys\ndef fork() -> int: ...\nif sys.version_info >= (3, 99):\n    def later() -> None: ...\n"
    with tarfile.open(
        tmp_path / "typeshed.tar.gz", "w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": "abc123"}
    ) as archive:
        member = tarfile.TarInfo("typeshed-main/stdlib/os/__init__.pyi")
        member.size = len(stub)
        archive.addfile(member, io.BytesIO(stub))

    data.run(
        argparse.Namespace(
            union=union_path,
            cells=cells,
            target_version=None,
            output=tmp_path / "data",
            inventory_dir=tmp_path,
            typeshed_dir=tmp_path,
            run_url=None,
        ),
    )

    built = tmp_path / "data"
    symbols = {symbol["name"]: symbol for symbol in map(json.loads, (built / "symbols.jsonl").read_text().splitlines())}
    assert symbols["os.fork"]["docs_url"] == "https://docs.python.org/3.14/library/os.html#os.fork"
    assert symbols["os.fork"]["only"] == ["linux"]
    assert "    pid = os.fork()" in symbols["os.fork"]["doc"]
    assert symbols["os.path.join"]["page"] == "os"
    assert symbols["json.<odd>"]["documented_as"] is None
    typed = [json.loads(line) for line in (built / "signatures.jsonl").read_text().splitlines()]
    assert typed == [{"name": "os.fork", "signatures": ["() -> int"], "short": "() -> int"}]
    assert json.loads((built / "manifest.json").read_text())["typeshed"] == "abc123"
    removed = {entry["name"]: entry for entry in json.loads((built / "removed.json").read_text())}
    assert removed["imp"] == {
        "name": "imp",
        "is_module": True,
        "removed_in": "3.14",
        "docs_url": "https://docs.python.org/3.13/library/imp.html#module-imp",
        "peps": ["0594"],
        "notice": "https://docs.python.org/3.14/whatsnew/3.13.html#gone",
    }
    assert not removed["imp.reload"]["is_module"]
    docs_only = json.loads((built / "docs-only.json").read_text())
    assert [entry["name"] for entry in docs_only["attribute"]] == ["os.environ.copy"]
    assert json.loads((built / "missing.jsonl").read_text().splitlines()[0])["qualname"] == "json.<odd>"
    manifest = json.loads((built / "manifest.json").read_text())
    assert manifest["version"] == "3.14"
    assert {entry["name"] for entry in manifest["files"]} == {path.name for path in built.iterdir()} - {"manifest.json"}
