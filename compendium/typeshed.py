"""Typed signatures, read from typeshed's stubs for the standard library."""

import ast
import copy
import functools
import io
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

lazy import niquests

ARCHIVE_URL = "https://github.com/python/typeshed/archive/refs/heads/main.tar.gz"
ARCHIVE_NAME = "typeshed.tar.gz"
COMPARISONS: dict[type[ast.cmpop], str] = {
    ast.Lt: "__lt__",
    ast.LtE: "__le__",
    ast.Gt: "__gt__",
    ast.GtE: "__ge__",
    ast.Eq: "__eq__",
    ast.NotEq: "__ne__",
}
ACCESSORS = {"setter", "deleter"}


@dataclass
class Typed:
    """One typed signature: a callable's parameters and return, or a value's type."""

    parameters: ast.arguments | None
    annotation: ast.expr | None

    def render(self, real_defaults: dict[str, ast.expr]) -> str:
        """Return the signature as text, with a real default wherever the stub wrote ``...``."""
        if self.parameters is None:
            return f": {ast.unparse(self.annotation)}" if self.annotation else ""
        parameters = self.parameters
        positional = [*parameters.posonlyargs, *parameters.args]
        defaults: list[ast.expr | None] = [None] * (len(positional) - len(parameters.defaults)) + parameters.defaults

        def one(parameter: ast.arg, default: ast.expr | None, stars: str = "") -> str:
            if default and is_ellipsis(default):
                default = real_defaults.get(parameter.arg, default)
            text = stars + parameter.arg
            if parameter.annotation:
                text += f": {ast.unparse(parameter.annotation)}"
            if default:
                text += f" = {ast.unparse(default)}" if parameter.annotation else f"={ast.unparse(default)}"
            return text

        parts = [one(parameter, default) for parameter, default in zip(positional, defaults, strict=True)]
        if parameters.posonlyargs:
            parts.insert(len(parameters.posonlyargs), "/")
        if parameters.vararg:
            parts.append(one(parameters.vararg, None, "*"))
        elif parameters.kwonlyargs:
            parts.append("*")
        parts += [
            one(parameter, default)
            for parameter, default in zip(parameters.kwonlyargs, parameters.kw_defaults, strict=True)
        ]
        if parameters.kwarg:
            parts.append(one(parameters.kwarg, None, "**"))
        returns = f" -> {ast.unparse(self.annotation)}" if self.annotation else ""
        return f"({', '.join(parts)}){returns}"

    def short(self, *, returns: bool = True) -> str:
        """Return the parameter names, and the return type unless overloads differ on it, for an index."""
        if self.parameters is None:
            return f": {ast.unparse(self.annotation)}" if self.annotation else ""
        parameters = self.parameters
        names = [parameter.arg for parameter in (*parameters.posonlyargs, *parameters.args)]
        if parameters.vararg:
            names.append(f"*{parameters.vararg.arg}")
        names += [parameter.arg for parameter in parameters.kwonlyargs]
        if parameters.kwarg:
            names.append(f"**{parameters.kwarg.arg}")
        result = f" -> {ast.unparse(self.annotation)}" if self.annotation and returns else ""
        return f"({', '.join(names)}){result}"

    def without_first(self) -> Typed:
        """Return a constructor's signature as the class's: no ``self``, no return."""
        parameters = copy.deepcopy(self.parameters) or ast.arguments()
        if parameters.posonlyargs:
            del parameters.posonlyargs[0]
        elif parameters.args:
            del parameters.args[0]
        return Typed(parameters, None)


def is_ellipsis(node: ast.expr) -> bool:
    """Return whether a default is the stub placeholder ``...``."""
    return isinstance(node, ast.Constant) and node.value is ...


def real_defaults(signature: str | None) -> dict[str, ast.expr]:
    """Return parameter name -> default from an introspected signature, where it parses."""
    if not signature:
        return {}
    try:
        function = ast.parse(f"def function{signature}: ...").body[0]
    except SyntaxError:
        # A default like <object object at ...> is not an expression.
        return {}
    if not isinstance(function, ast.FunctionDef):
        return {}
    parameters = function.args
    positional = [*parameters.posonlyargs, *parameters.args]
    with_default = positional[len(positional) - len(parameters.defaults) :]
    defaults = {parameter.arg: default for parameter, default in zip(with_default, parameters.defaults, strict=True)}
    for parameter, default in zip(parameters.kwonlyargs, parameters.kw_defaults, strict=True):
        if default:
            defaults[parameter.arg] = default
    return defaults


def value_type(annotation: ast.expr) -> ast.expr | None:
    """Return a value's type without its ``Final`` or ``ClassVar`` wrapper, or None for a bare one."""
    if isinstance(annotation, ast.Subscript) and decorator_name(annotation.value) in {"Final", "ClassVar"}:
        return value_type(annotation.slice)
    return None if decorator_name(annotation) in {"Final", "ClassVar", "TypeAlias"} else annotation


def decorator_name(node: ast.expr) -> str:
    """Return a decorator's last name: ``overload`` for ``@typing.overload``."""
    if isinstance(node, ast.Call):
        return decorator_name(node.func)
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


@dataclass
class Reader:
    """Reads stubs as they apply to one Python version, on any system."""

    version: tuple[int, int]
    signatures: dict[str, list[Typed]] = field(default_factory=dict)

    def read(self, module: str, source: str) -> None:
        """Record every signature one stub file declares."""
        self.block(ast.parse(source).body, module)

    def applies(self, test: ast.expr) -> bool | None:
        """Return whether a condition holds for the version, or None when it is about something else."""
        if isinstance(test, ast.BoolOp):
            parts = [self.applies(value) for value in test.values]
            decided = all if isinstance(test.op, ast.And) else any
            return None if None in parts else decided(parts)
        if (
            isinstance(test, ast.Compare)
            and ast.unparse(test.left) == "sys.version_info"
            and isinstance(test.comparators[0], ast.Tuple)
        ):
            wanted = tuple(ast.literal_eval(test.comparators[0]))
            compare = COMPARISONS.get(type(test.ops[0]))
            return bool(getattr(self.version[: len(wanted)], compare)(wanted)) if compare else None
        # sys.platform and the like: every system's names are kept, the first definition winning.
        return None

    def block(self, statements: list[ast.stmt], prefix: str) -> None:
        """Record the signatures in a run of statements, following the version checks."""
        for statement in statements:
            if isinstance(statement, ast.If):
                holds = self.applies(statement.test)
                if holds is not False:
                    self.block(statement.body, prefix)
                if holds is not True:
                    self.block(statement.orelse, prefix)
            elif isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef):
                self.function(statement, f"{prefix}.{statement.name}")
            elif isinstance(statement, ast.ClassDef):
                self.klass(statement, f"{prefix}.{statement.name}")
            elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                annotation = value_type(statement.annotation)
                if annotation:
                    self.signatures.setdefault(f"{prefix}.{statement.target.id}", [Typed(None, annotation)])

    def function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> None:
        """Record a function, a method, one overload of either, or a property's type."""
        decorators = {decorator_name(decorator) for decorator in node.decorator_list}
        if decorators & ACCESSORS:
            return
        if decorators & {"property", "cached_property"}:
            self.signatures.setdefault(name, [Typed(None, node.returns)])
        elif "overload" in decorators:
            overloads = self.signatures.setdefault(name, [])
            typed = Typed(node.args, node.returns)
            if all(ast.dump(typed.parameters or node) != ast.dump(other.parameters or node) for other in overloads):
                overloads.append(typed)
        else:
            self.signatures.setdefault(name, [Typed(node.args, node.returns)])

    def klass(self, node: ast.ClassDef, name: str) -> None:
        """Record a class's members, then the class itself as its constructor."""
        self.block(node.body, name)
        constructors = self.signatures.get(f"{name}.__init__") or self.signatures.get(f"{name}.__new__") or []
        if constructors:
            self.signatures[name] = [constructor.without_first() for constructor in constructors]


@dataclass
class Typeshed:
    """Reads typeshed from a directory's copy of its archive, or else from GitHub."""

    directory: Path | None = None

    @functools.cached_property
    def archive(self) -> bytes:
        """Return typeshed's main branch as a tar archive."""
        local = self.directory / ARCHIVE_NAME if self.directory else None
        if local and local.exists():
            return local.read_bytes()
        retries = niquests.RetryConfiguration(total=4, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
        response = niquests.Session(retries=retries, timeout=60).get(ARCHIVE_URL)
        response.raise_for_status()
        return response.content or b""

    @functools.cached_property
    def commit(self) -> str | None:
        """Return the commit the archive was made from, which GitHub writes into it."""
        with tarfile.open(fileobj=io.BytesIO(self.archive)) as archive:
            return archive.pax_headers.get("comment")

    def stubs(self) -> dict[str, str]:
        """Return module name -> stub source for the standard library."""
        stubs: dict[str, str] = {}
        with tarfile.open(fileobj=io.BytesIO(self.archive)) as archive:
            for member in archive:
                _, _, path = member.name.partition("/stdlib/")
                extracted = archive.extractfile(member) if path.endswith(".pyi") else None
                if extracted:
                    parts = Path(path).with_suffix("").parts
                    module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
                    stubs[module] = extracted.read().decode()
        return dict(sorted(stubs.items()))

    def signatures(self, version: str) -> dict[str, list[Typed]]:
        """Return name -> typed signatures, as the stubs apply to one Python version."""
        major, minor = version.split(".")
        reader = Reader((int(major), int(minor)))
        for module, source in self.stubs().items():
            reader.read(module, source)
        return reader.signatures
