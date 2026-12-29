# ADR-0018: Keep sessions and storage in repo-local directories, with no config file

- **Status:** Accepted
- **Date:** 2026-06-17
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `d026a97`, `0f6fcc9`, `0233954`; `DECISIONS.md`
  "Transfer workflow" (storage configuration); `TODO.md`; `.gitignore`

## Context

The monitor needs two locations: a scratch directory for session files and
extracted recordings, and a destination for finished recordings. The
destination is usually a network mount whose path is private to one machine,
so it should not be committed.

On 2026-06-16 this was handled with a config file. The operator copied
`config.toml.TEMPLATE` to a git-ignored `config.toml` and set `transfer_dest`
in it. One day later that mechanism was replaced.

## Decision

We will use two git-ignored directories at the repository root.

| Directory | Purpose | Created by |
|---|---|---|
| `sessions/` | Scratch space for session files, recordings and their metadata | The monitor, on first use |
| `storage/` | Destination for transferred recordings | The operator, as a directory or as a symlink to the real target |

The command-line flags `--sessions-dir` and `--storage-dir` override the two
locations.

There is no config file.

If `storage/` does not exist when a transfer is requested, the API answers 412
with a message explaining how to create it.

## Consequences

- There is no config format to define, parse or document.
- The machine-specific path lives in a symlink, outside version control. For
  example: `ln -s /mnt/nas storage`.
- Captured data sits inside the checkout by default. `make clean` deletes
  `sessions/` along with other generated files (ADR-0020).
- The one-shot `capture.py` is unaffected. It still writes to `~/Downloads`
  unless given `--output-dir`.
- `docs/security.md` still refers to `transfer_dest` in `config.toml`, which no
  longer exists.

## Implementation

As of commit `4adadd6`.

- `_REPO_ROOT`, `_DEFAULT_SESSIONS_DIR` and `_DEFAULT_STORAGE_DIR` in
  `scripts/monitor.py` are derived from the script's own resolved path.
- `main()` defines `-o`/`--sessions-dir` and `--storage-dir`.
- `AppContext.start_ffmpeg()` creates the sessions directory when a capture
  starts.
- The transfer route in `HTTPServer._handle()` answers 412 when the storage
  directory does not exist.
- A transfer's status reports the resolved source and destination paths, so
  the view page shows where a symlinked `storage/` really points (commit
  `4adadd6`).
- `.gitignore` lists `sessions` and `storage`.
- No code reads a config file, and no `config.toml` or template exists.
- **Tests:** the tier 2 tests pass `--sessions-dir` with a temporary
  directory.
- **Gaps:** no test covers `--storage-dir` or the 412 response.
