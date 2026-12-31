# cpython-compendium

What the Python standard library exposes, set against what [docs.python.org](https://docs.python.org) documents.

Every night a GitHub Actions matrix asks each supported Python, on Linux, macOS and Windows, what its standard library contains. The answers are merged into one list and compared with the documentation's own index, giving the names that exist but are not documented.

## Pipeline

| Step       | Command                                                    | Reads                                                                  | Writes                                                                                       |
| ---------- | ---------------------------------------------------------- | ---------------------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| Introspect | `python compendium/introspect.py`                          | the running interpreter                                                | `stdlib_api.jsonl`, one record per module, class, function, method and value                 |
| Union      | `compendium union CELLS_DIR`                               | one dump per OS and version, named `stdlib_api_<os>_py<version>.jsonl` | `stdlib_api_union.jsonl`, one record per name with the cells it was seen in                  |
| Coverage   | `compendium coverage stdlib_api_union.jsonl`               | the union and each version's `objects.inv`                             | `official_docs_coverage_by_version.json` and `official_docs_gap_<version>.jsonl`             |
| Data       | `compendium data stdlib_api_union.jsonl --cells CELLS_DIR` | the union, the dumps, each version's `objects.inv` and typeshed's stubs                  | `data/`: the files the site is built from and offers for download, listed in `manifest.json` |

The introspection step is a single file that uses only the standard library, because it runs on every interpreter in the matrix. The other steps need the Python in `pyproject.toml`.

The nightly run uploads the data files to an R2 bucket. The site at [cpython-compendium.letsbuilda.dev](https://cpython-compendium.letsbuilda.dev/) is built from that bucket, so it can be rebuilt without running the introspection again.

The introspect, union and coverage steps each append a Markdown report to `$GITHUB_STEP_SUMMARY`, or to `--md-summary PATH`.

## Run it

```console
uv sync
uv run python compendium/introspect.py -o cells/stdlib_api_linux_py3.15.jsonl
uv run compendium union cells
uv run compendium coverage stdlib_api_union.jsonl
uv run compendium data stdlib_api_union.jsonl --cells cells
```

Then build the site from those files, as described under [Site](#site).

To cover more than one version, run the first command under each interpreter, for example with `uv run --no-project --python 3.13 compendium/introspect.py`, changing the file name to match.

## Site

The site is a static [Astro](https://docs.astro.build) build on a Cloudflare Worker, built and deployed with Cloudflare's `cf` CLI from `cloudflare.config.ts`. Cloudflare Workers Builds deploys `main`. Every page is built ahead of time; the one live route, `src/pages/data/[...key].ts`, answers `/data/<name>` from the R2 bucket `cpython-compendium`.

The build reads the data files from `data/`. Write them with `compendium data` as above, or fetch the published ones from the bucket with `npm run data`. Use the Node version in `.nvmrc`, then:

```console
npm ci
npm run build    # build from data/
npm run check    # lint, type check, build: what CI runs
npm run dev      # local server, with a local copy of the bucket
```

The reusable parts are components in `src/components`. The prose is in content collections under `src/content`:

| Folder    | One file per                                              | Shown                                |
| --------- | --------------------------------------------------------- | ------------------------------------ |
| `notes/`  | name, called after it, such as `notes/json/json.dumps.md` | under that name's entry              |
| `guides/` | top-level module, such as `guides/json.md`                | above the module's reference         |
| `tasks/`  | task, with `title` and `summary` in its front matter      | as a page of its own under `/tasks/` |

A name with a note counts as written up on the site's own coverage page, `/meta/compendium/`.

### Cloudflare and GitHub settings

- An R2 bucket named `cpython-compendium`.
- The Worker `cpython-compendium`, connected to this repository in Workers Builds with build command `npm run data`, deploy command `npm run deploy` and, for other branches, `npm run deploy:preview`. Both deploy commands build first. Previews read the same bucket.
- Repository secrets `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY`, an R2 API token with write access to the bucket, and repository variable `CLOUDFLARE_ACCOUNT_ID`. The nightly run uses them to sync the data files to the bucket.
- Repository secret `CLOUDFLARE_DEPLOY_HOOK_URL`, a Workers Builds deploy hook for `main`, which the nightly run calls so the site picks up the new files.

## Records

A dump record:

| Field                                             | Meaning                                                                                                                       |
| ------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `qualname`                                        | The canonical dotted name: the module that defines the entity, or the one that exports it when the defining module is private |
| `kind`                                            | `module`, `class`, `exception`, `function`, `method`, `property`, `descriptor` or `data`                                      |
| `module`, `parent`                                | The module it is recorded under, and the module or class that holds it                                                        |
| `signature`, `sig_source`                         | The signature, and whether it came from `inspect` or `__text_signature__`                                                     |
| `doc_own`, `doc_resolved`, `doc_firstline`, `doc` | Whether it has its own docstring, an inherited one, the first line, and the whole text                                        |
| `aliases`                                         | Every other name the same object is reachable under                                                                           |
| `is_dunder`                                       | Whether it is a `__dunder__` member                                                                                           |

The union adds:

| Field              | Meaning                                                                                            |
| ------------------ | -------------------------------------------------------------------------------------------------- |
| `cells`, `n_cells` | Where the name was seen, such as `linux-py3.14`                                                    |
| `added_in`         | The first version with the name; `<=3.10` means it was already there at the oldest version checked |
| `removed_in`       | The version after the last one with the name                                                       |
| `presence_gaps`    | Versions in between where it was missing                                                           |

Two runs of the same interpreter write the same bytes. Signatures carry no memory addresses, `os.environ` and `sys.executable` appear by name, and the install location appears as `<prefix>`.

## Develop

```console
uv run nox
```

runs the linters, the type checkers and the tests.
