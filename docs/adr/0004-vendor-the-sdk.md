# ADR-0004: Vendor the Magewell SDK, version-stamped, with its license

- **Status:** Accepted
- **Date:** 2026-05-21
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commit `d06f8a3`; `DECISIONS.md` "Architecture decisions" §4 and
  "Known issues"; `ATTRIBUTIONS.md`; `docs/security.md`

## Context

The project cannot work without Magewell's MWCapture SDK, which is proprietary.
Two facts shaped how it is obtained.

**The license allows redistribution.** The notice in the SDK headers is a
permissive grant, in the style of the BSD and MIT licenses, that covers the
headers and the library. Use, publication, distribution and sublicensing are
permitted as long as the copyright notice is retained and the "as is"
disclaimer is included.

**The exact SDK version matters.** SDK 3.3.1.1313, taken from the
ReproNim/reprostim mirror, could not talk to this device (a Gen2 unit with
firmware `0x289f`). Its USB calls failed with `ENOENT` even when run as root,
because it targeted a USB interface the device does not expose. The official
3.3.1.1515 from magewell.com works.

## Decision

We will commit the SDK to the repository under
`packages/magewell/vendor/mwcapture-sdk-<version>/`. The directory holds the
static archives for x64 and arm64, the headers, and Magewell's `gen_shared.sh`.

Each vendored version also carries:

- `LICENSE.txt`, the verbatim license notice. This is the single copy of the
  notice in the repository.
- `SOURCE.txt`, recording where the files came from, their SHA-256 checksums,
  and the retrieval date.

A new SDK release goes into a new sibling directory, and the version pointer in
`build_lib.sh` is updated. Older versions stay in the repository.

Nothing is downloaded at build time or at run time.

## Consequences

- Builds are reproducible and work offline.
- The repository carries about 1.4 MB of binary archives.
- The license obligations are met by keeping `LICENSE.txt` beside the files
  and crediting Magewell in `ATTRIBUTIONS.md`. The SDK license covers only the
  vendored files. The project's own code is under the MIT license.
- A firmware update on the device, or an SDK upgrade, requires re-testing the
  probe against real hardware.
- The built shared library is not vendored. It is produced per machine
  (ADR-0003).

## Implementation

As of commit `4adadd6`.

- The vendored tree is `packages/magewell/vendor/mwcapture-sdk-3.3.1.1515/`.
  It contains `Lib/x64/libMWCapture.a`, `Lib/arm64/libMWCapture.a`, the
  headers under `Include/`, Magewell's `gen_shared.sh`, `LICENSE.txt` and
  `SOURCE.txt`. It is the only version in the repository.
- `SOURCE.txt` gives a SHA-256 checksum for each archive and records that
  they were retrieved from magewell.com on 2026-05-21.
- The version in use is chosen by `SDK_VER` in
  `packages/magewell/build_lib.sh`.
- Magewell is credited in `ATTRIBUTIONS.md`.
- **Tests:** none.
- **Gaps:** nothing compares the archives with the checksums in `SOURCE.txt`,
  either in the build script or in the tests.
