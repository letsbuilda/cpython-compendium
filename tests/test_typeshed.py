"""Tests for reading typeshed's stubs."""

from compendium.typeshed import Reader, real_defaults

STUB = """
import sys
from typing import Final, overload

LIMIT: Final[int]
NAME: Final = "x"

def plain(text: str, /, count: int = ..., *rest: str, flag: bool = ..., **more: object) -> str: ...
@overload
def either(value: int) -> int: ...
@overload
def either(value: str) -> str: ...

if sys.version_info >= (3, 14):
    def newer() -> None: ...
else:
    def older() -> None: ...

if sys.platform == "win32":
    def windows() -> None: ...

class Thing:
    size: int
    def __init__(self, width: int = ...) -> None: ...
    @property
    def area(self) -> float: ...
    @area.setter
    def area(self, value: float) -> None: ...
    def grow(self, by: int) -> None: ...
"""


def read(version: tuple[int, int]) -> Reader:
    reader = Reader(version)
    reader.read("home", STUB)
    return reader


def test_a_default_the_stub_leaves_out_comes_from_the_interpreter() -> None:
    plain = read((3, 14)).signatures["home.plain"][0]
    defaults = real_defaults("(text, /, count=3, *rest, flag=False, **more)")

    assert (
        plain.render(defaults)
        == "(text: str, /, count: int = 3, *rest: str, flag: bool = False, **more: object) -> str"
    )
    assert plain.render({}) == "(text: str, /, count: int = ..., *rest: str, flag: bool = ..., **more: object) -> str"
    assert plain.short() == "(text, count, *rest, flag, **more) -> str"


def test_a_default_that_is_not_an_expression_is_left_alone() -> None:
    assert real_defaults("(value=<object object at 0x1>)") == {}


def test_every_overload_is_kept_in_order() -> None:
    either = read((3, 14)).signatures["home.either"]

    assert [one.render({}) for one in either] == ["(value: int) -> int", "(value: str) -> str"]


def test_version_checks_are_followed_and_system_checks_are_not() -> None:
    new, old = read((3, 14)).signatures, read((3, 13)).signatures

    assert "home.newer" in new
    assert "home.older" not in new
    assert "home.older" in old
    assert "home.windows" in new


def test_a_class_takes_its_constructor_and_a_property_its_type() -> None:
    signatures = read((3, 14)).signatures

    assert signatures["home.Thing"][0].render({"width": real_defaults("(width=2)")["width"]}) == "(width: int = 2)"
    assert signatures["home.Thing.area"][0].render({}) == ": float"
    assert signatures["home.Thing.size"][0].render({}) == ": int"
    assert signatures["home.Thing.grow"][0].render({}) == "(self, by: int) -> None"


def test_a_bare_final_has_no_type_to_show() -> None:
    signatures = read((3, 14)).signatures

    assert signatures["home.LIMIT"][0].render({}) == ": int"
    assert "home.NAME" not in signatures
