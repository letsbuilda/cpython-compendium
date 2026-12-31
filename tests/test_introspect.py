"""Tests for the introspection walker."""

import inspect
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

from compendium import introspect
from compendium.introspect import Walker, stable_signature


def module_of(name: str, **members: object) -> ModuleType:
    """Build a module, making it the owner of the functions and classes it is given."""
    module = ModuleType(name)
    for member_name, member in members.items():
        setattr(module, member_name, member)
    return module


def function_owned_by(owner: str) -> object:
    """Return a new function whose defining module is ``owner``."""

    def function() -> None: ...

    function.__module__ = owner
    return function


def test_signature_has_no_memory_address() -> None:
    def function(value: object = object()) -> None: ...

    assert stable_signature(inspect.signature(function)) == "(value: object = <object object>) -> None"


def test_signature_names_the_environment_and_interpreter() -> None:
    def function(environ=os.environ, executable=sys.executable): ...  # noqa: ANN001, ANN202

    assert stable_signature(inspect.signature(function)) == "(environ=os.environ, executable=sys.executable)"


def test_signature_hides_the_install_location() -> None:
    def function(path=f"{sys.prefix}/lib"): ...  # noqa: ANN001, ANN202

    assert stable_signature(inspect.signature(function)) == "(path='<prefix>/lib')"


def test_reexport_becomes_an_alias_of_the_defining_module() -> None:
    function = function_owned_by("home")
    walker = Walker()
    walker.walk_module(module_of("another", function=function))
    walker.walk_module(module_of("home", function=function))
    walker.promote_pending()

    assert walker.records["home.function"]["aliases"] == ["another.function"]
    assert "another.function" not in walker.records


def test_unwalked_owner_is_named_by_the_module_that_exports_it() -> None:
    function = function_owned_by("unwalked")
    walker = Walker()
    walker.walk_module(module_of("first", function=function))
    walker.walk_module(module_of("second", function=function, __all__=["function"]))
    walker.promote_pending()

    assert walker.records["second.function"]["aliases"] == ["first.function"]


def test_private_implementation_is_named_by_its_public_module() -> None:
    function = function_owned_by("_tool")
    walker = Walker()
    walker.walk_module(module_of("another", function=function, __all__=["function"]))
    walker.walk_module(module_of("tool", function=function))
    walker.promote_pending()

    assert "tool.function" in walker.records


def test_class_members_follow_the_include_flags() -> None:
    class Example:
        def __init__(self) -> None: ...
        def method(self) -> None: ...
        def _helper(self) -> None: ...

    Example.__module__ = "home"
    Example.__qualname__ = "Example"
    for member in (Example.__init__, Example.method, Example._helper):  # noqa: SLF001
        member.__qualname__ = f"Example.{member.__name__}"

    public = Walker()
    public.walk_module(module_of("home", Example=Example))
    everything = Walker(include_dunders=True, include_private=True)
    everything.walk_module(module_of("home", Example=Example))

    assert {name for name in public.records if name.startswith("home.Example.")} == {"home.Example.method"}
    assert {"home.Example.__init__", "home.Example._helper"} <= set(everything.records)
    assert public.records["home.Example.method"]["kind"] == "method"


def test_named_tuple_fields_from_a_private_base_are_recorded() -> None:
    class _Base(NamedTuple):
        filename: str
        lineno: int

    class Frame(_Base):
        extra = 1

    Frame.__module__ = "home"
    Frame.__qualname__ = "Frame"
    walker = Walker()
    walker.walk_module(module_of("home", Frame=Frame))

    members = {name: record["kind"] for name, record in walker.records.items() if name.startswith("home.Frame.")}
    assert members == {"home.Frame.extra": "data", "home.Frame.filename": "data", "home.Frame.lineno": "data"}


def test_two_runs_write_the_same_bytes(tmp_path: Path) -> None:
    dumps = []
    for hash_seed in ("1", "2"):
        dump = tmp_path / f"{hash_seed}.jsonl"
        subprocess.run(  # noqa: S603
            [sys.executable, introspect.__file__, "-o", str(dump)],
            check=True,
            capture_output=True,
            env=os.environ | {"PYTHONHASHSEED": hash_seed, "GITHUB_STEP_SUMMARY": ""},
        )
        dumps.append(dump.read_bytes())

    assert dumps[0] == dumps[1]
