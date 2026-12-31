"""The ``compendium`` command."""

import argparse
import sys
import time

from . import coverage, data, introspect, union


def main() -> None:
    """Run one step of the pipeline."""
    if sys.argv[1:2] == ["introspect"]:
        introspect.main(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(prog="compendium", description=__doc__)
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    commands.add_parser("introspect", help="dump this interpreter's standard library API", add_help=False)
    for module in (union, coverage, data):
        command = commands.add_parser(module.__name__.rpartition(".")[2], help=(module.__doc__ or "").splitlines()[0])
        module.configure(command)
        command.set_defaults(run=module.run)
    options = parser.parse_args()
    started = time.perf_counter()
    options.run(options)
    print(f"done in {time.perf_counter() - started:.1f}s")
