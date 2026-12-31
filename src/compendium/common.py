"""Helpers shared by the union and coverage steps."""

import json
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

type Record = dict[str, Any]
type Version = tuple[int, ...]


def parse_version(text: str) -> Version:
    """Return the ``(major, minor)`` of a version string such as ``3.15.0a1``."""
    numbers = re.findall(r"\d+", text)
    return tuple(int(number) for number in numbers[:2]) if numbers else (0,)


def format_version(version: Version) -> str:
    """Render a version as ``X.Y``."""
    return ".".join(str(part) for part in version)


def read_records(path: Path) -> Iterator[Record]:
    """Yield the records of a JSON lines file."""
    with path.open() as source_file:
        for line in source_file:
            if line.strip():
                yield json.loads(line)


def write_records(path: Path, records: Iterable[Record]) -> None:
    """Write records as JSON lines."""
    with path.open("w", newline="\n") as output_file:
        output_file.writelines(json.dumps(record) + "\n" for record in records)


def append_summary(path: str | None, lines: list[str]) -> None:
    """Append a Markdown report to ``path``, when there is one."""
    if path:
        with Path(path).open("a", newline="\n") as summary_file:
            summary_file.write("\n".join(lines) + "\n")
