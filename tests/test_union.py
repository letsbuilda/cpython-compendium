"""Tests for merging cells into the union."""

import json
from pathlib import Path

from cpython_docs_compendium.common import Version
from cpython_docs_compendium.union import Union, find_cells, version_span

MATRIX: list[Version] = [(3, 10), (3, 11), (3, 12), (3, 13)]


def write_cell(directory: Path, runner: str, version: str, names: dict[str, list[str]]) -> None:
    """Write a dump holding one record per name, each with the given aliases."""
    lines = [json.dumps({"qualname": name, "aliases": aliases}) for name, aliases in names.items()]
    (directory / f"stdlib_api_{runner}_py{version}.jsonl").write_text("\n".join(lines) + "\n")


def test_span_marks_the_floor_and_a_removal() -> None:
    assert version_span({(3, 10), (3, 11)}, MATRIX) == ("<=3.10", "3.12", [])
    assert version_span({(3, 12), (3, 13)}, MATRIX) == ("3.12", None, [])


def test_span_reports_a_hole_as_a_gap_not_a_removal() -> None:
    assert version_span({(3, 10), (3, 13)}, MATRIX) == ("<=3.10", None, ["3.11", "3.12"])


def test_union_records_where_each_name_was_seen(tmp_path: Path) -> None:
    write_cell(tmp_path, "ubuntu-latest", "3.14", {"os.fork": ["posix.fork"], "old.name": []})
    write_cell(tmp_path, "ubuntu-latest", "3.15", {"os.fork": ["multiprocessing.fork"], "new.name": []})
    write_cell(tmp_path, "windows-latest", "3.15", {"winreg.OpenKey": [], "new.name": []})

    union = Union(find_cells(tmp_path))

    assert list(union.records) == sorted(union.records)
    assert union.records["os.fork"]["cells"] == ["linux-py3.14", "linux-py3.15"]
    assert union.records["os.fork"]["aliases"] == ["multiprocessing.fork", "posix.fork"]
    assert union.records["old.name"]["removed_in"] == "3.15"
    assert union.records["new.name"]["added_in"] == "3.15"
    assert union.records["new.name"]["n_cells"] == 2
    assert union.exclusive("windows") == 1
    assert union.deltas() == [("3.14 → 3.15", 2, 1)]


def test_broken_lines_are_counted_not_fatal(tmp_path: Path) -> None:
    write_cell(tmp_path, "macos-26-intel", "3.15", {"os.fork": []})
    with (tmp_path / "stdlib_api_macos-26-intel_py3.15.jsonl").open("a") as dump:
        dump.write('{"qualname": "os.half\n')

    union = Union(find_cells(tmp_path))

    assert [(cell.name, cell.entities, cell.malformed) for cell in union.cells] == [("macos-py3.15", 1, 1)]
