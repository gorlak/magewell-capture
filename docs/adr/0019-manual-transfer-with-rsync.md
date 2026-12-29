# ADR-0019: Transfer recordings manually with rsync

- **Status:** Accepted
- **Date:** 2026-06-17
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commits `d026a97`, `0f6fcc9`, `4de06da`; `DECISIONS.md`
  "Transfer workflow: manual, view-page-triggered"

## Context

Finished recordings need to reach long-term storage, typically a CIFS (Samba)
network mount.

The first design, one day earlier, copied each recording to the destination
automatically as soon as it was extracted, and deleted the local file once the
copy succeeded. That sends recordings nobody has looked at, gives no chance to
skip a bad take, and removes the only local copy.

Network mounts also constrain the copy tool. On CIFS, rsync's default method of
writing to a temporary file and renaming it fails with `EPERM`, and so do
attempts to set ownership and permissions.

## Decision

We will make transfer a deliberate act by the operator. The operator plays the
recording on the `/view` page and, if it is good, presses **Transfer**.

The server copies the file to the storage directory (ADR-0018) with `rsync
--inplace`. It does not use `--archive`.

A transfer never deletes the source. Local files are removed only through the
delete controls on the index page.

The view page polls `GET /api/recording/<name>/transfer` while a transfer
runs. The server reports progress by sampling the size of the destination file
every 500 ms, and on completion reports size, elapsed time and average rate.

## Consequences

- Only reviewed recordings reach storage.
- rsync verifies what it copies with checksums, which a plain `cp` does not.
- Each transferred recording exists twice until the operator deletes the local
  copy, which adds to disk pressure on the capture box.
- With `--inplace`, an interrupted transfer leaves a partial file under the
  final name at the destination.
- rsync must be installed on the capture box and in CI.
- Transfers are started one recording at a time, from that recording's view
  page. There is no bulk or unattended transfer.

## Implementation

As of commit `4adadd6`.

- The route is `/api/recording/<name>/transfer` in `HTTPServer._handle()` in
  `scripts/monitor.py`. A POST starts `AppContext._transfer_recording()` as a
  background task. It answers 412 when the storage directory is missing, 409
  when a transfer of that file is already running, and 404 when the file does
  not exist. A GET returns the current state.
- The copy is `rsync --inplace <file> <storage directory>` with no other
  options. rsync's stderr is kept for the error message.
- `_poll()`, inside `_transfer_recording()`, samples the destination file's
  size every 0.5 seconds and works out a rate over the last 3 seconds.
- State is kept in `AppContext._transfers[<name>]`: `running` with `pct` and
  `rate_mbps`, `done` with `size_mb`, `elapsed_s` and `avg_mbps`, or `failed`
  with `error`.
- `scripts/web/view.html` polls the GET route. It starts at 250 ms and backs
  off to at most 5 seconds while the percentage is unchanged.
- A transfer has no time limit. A 300-second limit on rsync was removed in
  commit `4de06da`.
- **Tests:** none.
- **Gaps:**
  - Transfer state is held in memory. After a restart the page no longer
    shows that a recording was transferred.
  - The route accepts session file names as well as recording names.
  - The route checks names less strictly than the others (ADR-0021).
