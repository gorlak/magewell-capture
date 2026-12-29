# ADR-0003: Build the native library locally from the vendored static archive

- **Status:** Accepted
- **Date:** 2026-05-21
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commit `d06f8a3`; `DECISIONS.md` "Architecture decisions" §3;
  `packages/magewell/build_lib.sh`

## Context

The ctypes binding (ADR-0002) needs a shared library, `libMWCapture.so`.
Magewell distributes a static archive (`libMWCapture.a`) and, in some releases,
a prebuilt shared library.

The prebuilt shared library from SDK 3.3.1.0 does not declare its own
dependencies on `libasound`, `libudev` and `libv4l2` (it has no `DT_NEEDED`
entries for them). Loading it from Python requires loading those three
libraries first with `RTLD_GLOBAL`, which is fragile.

## Decision

We will build `libMWCapture.so` on each machine from the vendored static
archive, using the script `packages/magewell/build_lib.sh`. The script links
with the same library list as Magewell's own `gen_shared.sh` (`-lpthread -ldl
-ludev -lasound -lv4l2`), so the result records its dependencies properly.

The output goes to `packages/magewell/src/magewell/_lib/` and is ignored by
git. It is rebuilt per machine.

The script links against the system's runtime libraries through temporary
symlinks on `LIBRARY_PATH`. No `-dev` packages are required.

## Consequences

- The library loads with a plain `ctypes.CDLL` call and no preloading.
- Every machine, and the CI job, must run `build_lib.sh` once before the
  `magewell` package works.
- The build needs `g++` and the runtime packages `libasound2`, `libudev1` and
  `libv4l-0`. The archive needs glibc 2.17, GLIBCXX 3.4 and CXXABI 1.3 or
  newer.
- As committed, the script hard-codes Debian's multiarch library directories
  for x86_64 and aarch64, so it works only on Debian-family systems.
- The SDK's USB path uses V4L2 and udev, not libusb.

## Implementation

As of commit `4adadd6`.

- `packages/magewell/build_lib.sh` does the build. It takes the SDK version
  from `SDK_VER` (default `3.3.1.1515`), maps `uname -m` to the SDK's `x64`
  or `arm64` directory, unpacks the archive with `ar x` in a temporary
  directory, and links the objects with `g++ -shared -fPIC -O2` and the
  library list given in the Decision.
- The temporary symlinks are `libasound.so`, `libudev.so` and `libv4l2.so`.
  They point at `libasound.so.2`, `libudev.so.1` and `libv4l2.so.0` in the
  system library directory. The script ends by printing the `NEEDED` entries
  of the result.
- The output is `packages/magewell/src/magewell/_lib/libMWCapture.so`. It is
  ignored by the `**/_lib/*.so` line in `.gitignore` and declared as package
  data in `packages/magewell/pyproject.toml`.
- CI runs the script as its own step before `uv sync`, after installing
  `g++`, `libasound2t64`, `libudev1` and `libv4l-0`
  (`.github/workflows/test.yml`).
- **Tests:** `test_library_loads_and_binds` in
  `packages/magewell/tests/test_sdk.py` fails if the library has not been
  built.
- **Gaps:** the Makefile does not run the script. On a fresh checkout,
  `make install` or `make run` starts a monitor that cannot load the library,
  so every capture uses the fallback format (ADR-0001). The script also does
  not check that the three runtime libraries exist before linking to them.
