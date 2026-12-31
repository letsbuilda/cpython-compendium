# cpython-docs-compendium

What the Python standard library exposes, set against what [docs.python.org](https://docs.python.org) documents.

Every night a GitHub Actions matrix asks each supported Python, on Linux, macOS and Windows, what its standard library contains. The answers are merged into one list and compared with the documentation's own index, giving the names that exist but are not documented.

## Pipeline

| Step | Command | Reads | Writes |
| --- | --- | --- | --- |
| Introspect | `python src/cpython_docs_compendium/introspect.py` | the running interpreter | `stdlib_api.jsonl`, one record per module, class, function, method and value |
| Union | `compendium union CELLS_DIR` | one dump per OS and version, named `stdlib_api_<os>_py<version>.jsonl` | `stdlib_api_union.jsonl`, one record per name with the cells it was seen in |
| Coverage | `compendium coverage stdlib_api_union.jsonl` | the union and each version's `objects.inv` | `official_docs_coverage_by_version.json` and `official_docs_gap_<version>.jsonl` |
| Site | `compendium site stdlib_api_union.jsonl --cells CELLS_DIR` | the union, the dumps and each version's `objects.inv` | `site/`: a reference page per top-level module, and a Meta section with the coverage numbers |

The introspection step is a single file that uses only the standard library, because it runs on every interpreter in the matrix. The other steps need the Python in `pyproject.toml`.

The nightly run publishes the site to [docs.letsbuilda.dev/cpython-docs-compendium](https://docs.letsbuilda.dev/cpython-docs-compendium/).

The introspect, union and coverage steps each append a Markdown report to `$GITHUB_STEP_SUMMARY`, or to `--md-summary PATH`.

## Run it

```console
uv sync
uv run python src/cpython_docs_compendium/introspect.py -o cells/stdlib_api_linux_py3.15.jsonl
uv run compendium union cells
uv run compendium coverage stdlib_api_union.jsonl
uv run compendium site stdlib_api_union.jsonl --cells cells
```

Open `site/index.html` to browse the result.

To cover more than one version, run the first command under each interpreter, for example with `uv run --no-project --python 3.13 src/cpython_docs_compendium/introspect.py`, changing the file name to match.

## Records

A dump record:

| Field | Meaning |
| --- | --- |
| `qualname` | The canonical dotted name: the module that defines the entity, or the one that exports it when the defining module is private |
| `kind` | `module`, `class`, `exception`, `function`, `method`, `property`, `descriptor` or `data` |
| `module`, `parent` | The module it is recorded under, and the module or class that holds it |
| `signature`, `sig_source` | The signature, and whether it came from `inspect` or `__text_signature__` |
| `doc_own`, `doc_resolved`, `doc_firstline`, `doc` | Whether it has its own docstring, an inherited one, the first line, and the whole text |
| `aliases` | Every other name the same object is reachable under |
| `is_dunder` | Whether it is a `__dunder__` member |

The union adds:

| Field | Meaning |
| --- | --- |
| `cells`, `n_cells` | Where the name was seen, such as `linux-py3.14` |
| `added_in` | The first version with the name; `<=3.10` means it was already there at the oldest version checked |
| `removed_in` | The version after the last one with the name |
| `presence_gaps` | Versions in between where it was missing |

Two runs of the same interpreter write the same bytes. Signatures carry no memory addresses, `os.environ` and `sys.executable` appear by name, and the install location appears as `<prefix>`.

## Develop

```console
uv run nox
```

runs the linters, the type checkers and the tests.
