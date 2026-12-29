# ADR-0020: Manage the appliance with a Makefile and a systemd service

- **Status:** Accepted
- **Date:** 2026-06-17
- **Recorded:** 2026-12-29, retroactively (see ADR-0000)
- **Sources:** commit `0f6fcc9`; `DECISIONS.md` "Lifecycle management:
  Makefile + systemd service"; `docs/security.md` "Privilege model" and "Why not a
  Docker image?"; `Makefile`

## Context

Until this decision the project was operated with three shell scripts:
`setup.sh` and `teardown.sh` installed and removed the udev rule (ADR-0006),
and `run.sh` launched the monitor.

An appliance should start at boot and answer on the standard HTTP port. During
development the same machine also needs to run the monitor interactively,
without the two colliding.

Packaging the monitor as a Docker image was considered.

## Decision

We will manage the machine with a Makefile. It defines three states, CLEAN
(bare checkout), RUN (running interactively) and INSTALL (running as a
service), and these targets:

| Target | Effect |
|---|---|
| `make` or `make status` | Show whether the udev rule, the virtual environment and the service are present. |
| `make install` | Install the udev rule, sync the virtual environment, write and start the systemd service. Does nothing if the service is already running. |
| `make run` | Install the udev rule if missing, stop the service if running, and run the monitor in the foreground. |
| `make restart` | Restart the running service. Fails if it is not running. |
| `make clean` | Stop and remove the service and the udev rule, and delete generated files. |

The generated unit runs `monitor.py` from the checkout, as the user who ran
`make install`, on port 80. It holds one extra privilege,
`CAP_NET_BIND_SERVICE`, so that an unprivileged user can bind ports below
1024. It restarts on failure.

Interactive runs use ports 8090 and 8091 and need no privilege. The WebSocket
port is always the HTTP port plus one, so the service uses 80 and 81.

We will not use a container.

## Consequences

- `setup.sh`, `teardown.sh` and `run.sh` were deleted. A few messages still
  mention `./setup.sh` (ADR-0006).
- Root is needed only at install time, to write two files:
  `/etc/udev/rules.d/70-magewell.rules` and
  `/etc/systemd/system/magewell-capture.service`.
- `make install` will not bounce a running capture. Restarting has to be asked
  for by name.
- The unit contains the absolute path of the checkout. Moving the repository
  means reinstalling.
- The service runs from the owner's home directory as the owner. `docs/security.md`
  gives the reason: it writes recordings into the owner's files, and a
  dedicated system user would need grants for those paths and for the device
  nodes.
- `make clean` deletes `sessions/`, which holds captured sessions and
  recordings (ADR-0018).
- Docker was rejected because it would need host-specific device flags for the
  V4L2, ALSA, USB and HID nodes, the udev rule would still have to be
  installed on the host, and NVENC inside a container needs the NVIDIA
  Container Toolkit with a pinned driver version. For a single machine that is
  more machinery with no real gain in isolation.

## Implementation

As of commit `4adadd6`.

- The `Makefile` at the repository root has the targets `help`, `status`,
  `install`, `run`, `restart` and `clean`. `status` is the default goal. The
  paths it manages are `UDEV_DEST` (`/etc/udev/rules.d/70-magewell.rules`)
  and `SERVICE_FILE` (`/etc/systemd/system/magewell-capture.service`).
- `install` stops early if the service is active. Otherwise it runs
  `sudo -v`, installs the udev rule (ADR-0006), runs `uv sync --quiet`,
  writes the unit through `sudo tee`, and then reloads, enables and starts
  it.
- The unit sets `User=` to the invoking user (`SUDO_USER`, else `logname`,
  else `id -un`), `WorkingDirectory=` to the checkout, and `ExecStart=` to
  `.venv/bin/python scripts/monitor.py -p 80` with absolute paths. It also
  sets `Restart=on-failure`, `RestartSec=5`,
  `AmbientCapabilities=CAP_NET_BIND_SERVICE`, `KillSignal=SIGTERM` and
  `TimeoutStopSec=30`, and logs to the journal as `magewell-capture`.
- `run` asks for sudo only if the rule is missing or the service is active,
  then runs `scripts/monitor.py` in the foreground on the default port.
- `clean` stops and disables the service, removes the unit and the rule,
  and deletes `sessions/`, `.pytest_cache` and every `__pycache__`.
- **Tests:** none. CI does not run the Makefile.
- **Gaps:**
  - No target builds the native library (ADR-0003).
  - No target creates the `plugdev` group or adds the user to it (ADR-0006).
  - The unit has no sandboxing options. The service can read and write
    everything its user can.
