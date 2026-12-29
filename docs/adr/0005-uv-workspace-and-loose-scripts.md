# ADR-0005: Organise the repository as a uv workspace with loose scripts

- **Status:** Accepted
- **Date:** 2026-05-21
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commit `d06f8a3`; `DECISIONS.md` "Architecture decisions" §5;
  `pyproject.toml`

## Context

This is a single-purpose appliance with one maintainer. The usual way of
working is to log in to the capture box over SSH, edit, and run. The project
has two kinds of code: a reusable wrapper around the Magewell SDK, and capture
logic that changes often while the pipeline is being tuned.

## Decision

We will treat the repository as the source of truth and keep every built
artifact (the shared library, wheels, the virtual environment) out of git and
reproducible from it.

The repository is a uv workspace:

- uv is installed with `pipx install uv`.
- One virtual environment, `.venv`, lives at the repository root.
- `uv sync` installs every workspace member in editable mode.

The SDK wrapper is a workspace package, `packages/magewell`. It is generic to
Magewell devices. If device-specific features are ever needed they go in a
submodule such as `magewell.usb`, not in a renamed package.

The capture logic is a set of plain scripts in `scripts/`, run with the virtual
environment's Python. It is not packaged.

## Consequences

- An edit to a script takes effect on the next run, with no build or install
  step.
- The scripts are not importable as a package. The tests add `scripts/` to
  `sys.path` in `tests/conftest.py`.
- Both scripts begin with a shebang line that names the virtual environment's
  Python by an absolute path on the original machine. On any other machine
  they must be started through `.venv/bin/python`, as the Makefile and README
  do.
- Setting up a machine requires pipx and uv.
- The original plan expected the monitor to become a second workspace package
  (`packages/streammonitor`). It became a script instead (ADR-0012).

## Implementation

As of commit `4adadd6`.

- The root `pyproject.toml` has `[tool.uv.workspace]` with
  `members = ["packages/*"]` and no `[project]` table. It also holds the
  `dev` dependency group (pytest, pytest-asyncio, websockets) and the pytest
  settings. `uv.lock` is committed.
- `packages/magewell/pyproject.toml` defines the one workspace package:
  setuptools, a `src/` layout, Python 3.11 or newer.
- The scripts are `scripts/capture.py` and `scripts/monitor.py`, with the
  shared module `scripts/capture_shared.py` and the web pages in
  `scripts/web/`.
- `tests/conftest.py` inserts `scripts/` into `sys.path`.
- **Tests:** none of its own. The layout is exercised by every test run and
  by CI.
- **Gaps:** `monitor.py` imports `websockets` at run time, but the package is
  declared only in the `dev` dependency group. It is installed because
  `uv sync` includes that group by default. A sync without the group would
  break the monitor.
