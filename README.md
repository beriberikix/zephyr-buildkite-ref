# Zephyr app CI on Buildkite: reference layout

A Zephyr application repo (west "T2" topology: this repo is both the manifest and the app) with emulation, build and hardware-in-the-loop (HIL) tiers on Buildkite, plus a GitHub Actions workflow that uses the same plan for comparison. Everything in this README was run end to end against a Buildkite org with local agents. See `POC-REPORT.md` for measurements and what was not exercised.

Pinned: Zephyr **v4.5.0**, Zephyr SDK **1.0.1**, buildkite-agent **4.13.0**, plugins `docker#v5.14.0`, `artifacts#v1.11.0`, `test-collector#v1.12.0`.

## How a build flows

```
[fork gate]* ─> upload ─> plan ─> emu x3 shards ──┐
                            │                      ├──> hil <board>   (hil queue, one job per board, org-wide lock)
                            └──> build <board> ────┘
                                     └──> memory report (annotation)
  * Buildkite-side step, only for fork PRs
```

1. **fork gate** (fork PRs only) is a `block` step defined in Buildkite, not in the repo (`.buildkite/bootstrap.yml`). It stops before *any* repo code runs on an agent.
2. **plan** runs `generate.py`, diffs against the merge base, picks boards and tiers, and uploads the real pipeline as JSON.
3. **emu** runs `twister` on `native_sim/native/64` and `qemu_x86` in N parallel shards (`--subset`).
4. **build** compiles the app once per board. For boards with HIL it also builds the HIL tests (`twister --build-only`) and bundles them.
5. **hil** waits for its build *and* for emulation, then runs `twister --test-only --device-testing` on the board's agent. Nothing is compiled on the rig.
6. **report** posts per-board memory usage to the build page.

Plans: default branch and scheduled builds run everything. Docs-only changes run a no-op step. A change that only touches `boards/<x>*` builds (and HIL-tests) just that board. Any other file is treated as global.

## HIL modes

`boards.yml` sets `hil.mode` per board:

- **`device`**: flash and test the real board through a twister hardware map. Two ways to reach the board from the container:
  - **Device passthrough** (Linux host; ran on a Raspberry Pi 4 for `esp32c6_devkitc` over its UART, `frdm_mcxa153` through its MCU-Link with pyocd, and `nrf52840dk` through its J-Link OB with OpenOCD): the probe and a stable `/dev/hil/<board>/serial` from the udev rules. This is the default `devices` list in `boards.yml`. The container also gets the `dialout` group.
  - **RFC2217 serial bridge** (any host, used on the POC Mac for `esp32c6_devkitc`): `agent/hil-serial-bridge` runs esptool's RFC2217 server on the host, bound to 127.0.0.1. The hardware map's `id` is `rfc2217://host.docker.internal:2217?ign_set_control`, which twister passes to the esp32 runner as `--esp-device`. Its `serial_pty` is `.buildkite/scripts/hil/reset-console.py`. The board sets `devices: []`. This works for boards flashed over their UART (Espressif). Boards that need a debug probe (J-Link, CMSIS-DAP) still need passthrough.
  - Docker Desktop's USB/IP support attached the ESP32-C6's CP2102N as `/dev/ttyUSB0` in the VM. Serial data worked, but esptool's DTR/RTS reset into the ROM loader failed every time, while the same probe works natively on macOS. It also needs a privileged helper container, so the POC doesn't use it.
- **`sim`**: same queue, same bundle handoff, same lock, same `--device-testing` code path, but the "board" is QEMU. The build step records Zephyr's own QEMU command for the image (`sim-run.sh`). A no-op `--flash-command` stages it, and `--device-serial-pty` boots it.

> **`sim` mode validates CI plumbing, not hardware.** It shows that jobs reach the right agent, the bundle arrives intact, the lock serializes, results are reported and retries behave. It says nothing about flashing, probes, USB, serial or timing on real silicon.

## Layout

```
.buildkite/
  bootstrap.yml       the pipeline's Buildkite-side steps (fork gate + upload); apply with ci/poc/bkapi.py set-steps
  pipeline.yml        repo bootstrap: the plan step
  generate.py         dynamic pipeline generator (also --format=gha for GitHub Actions)
  boards.yml          boards, path scoping, HIL mapping and mode, emulation shards
  ci-image            pinned CI image tag
  scripts/            plan, build, twister-emu, hil, annotate, lib.sh; sim/ = QEMU stand-in for a board;
                      hil/reset-console.py = console relay for bridged boards
.github/workflows/ci.yml   same plan and scripts on GitHub Actions
agent/
  agentctl            install/start/stop/kill/status/logs for local agents, no root
  hil-serial-bridge   host-side RFC2217 bridge for a UART-flashed board (loopback only)
  config/             agent config templates (common + build/hil)
  hooks/              environment, pre-command (power-cycle), pre-exit (release probe/serial)
  *.example           udev rules, hardware map, power-cycle script for device-mode hosts
ci/image/             CI image: Dockerfile, pinned Python deps, build script
ci/poc/bkapi.py       create, wait for and time builds via the REST API
west.yml, CMakeLists.txt, prj.conf, src/     minimal app
tests/emu/smoke       ztest on native_sim/native/64 and qemu_x86
tests/hil/console     console-harness test on real boards (esp32c6, frdm_mcxa153, nrf52840dk ran;
                      qemu_cortex_m3 in sim mode)
```

## Run it locally (macOS or Linux, no root)

Prerequisites: Docker, Python 3, buildkite-agent 4.13+ (`brew install buildkite/buildkite/buildkite-agent@4`).

1. **CI image**: `ci/image/build.sh` builds `zephyr-app-ci:<tag from .buildkite/ci-image>` on `ghcr.io/embeddedcontainers/zephyr`. The current tag (r6) took 115 s on the POC Mac and is 4.6 GB unpacked (arm, x86_64 and RISC-V toolchains, flashing tools).
2. **Buildkite org**, in a cluster:
   - Self-hosted queues `build` and `hil`.
   - An agent token limited to those queues.
   - A pipeline whose repository is this checkout's `file://` URL. Its steps are `.buildkite/bootstrap.yml`. Every step must name a queue, or it goes to the cluster's default queue (hosted, in a new org).
3. **Token file**: put the token in `~/.config/zephyr-ci/agent.env` (mode 600):
   ```
   BUILDKITE_AGENT_TOKEN=...
   BUILDKITE_ORGANIZATION_SLUG=...
   BUILDKITE_API_TOKEN=...        # optional: only for ci/poc/bkapi.py; never passed to agents
   ```
4. **Agents**: `agent/agentctl install && agent/agentctl start`. This runs `build` (spawn 2) and `hil-simboard` (spawn 1) under `~/.zephyr-ci`. Hooks are copied into `hooks-path`; repo hooks are disabled.
5. **Test Engine** (optional): put the suite tokens in `~/.zephyr-ci/secrets.d/test-engine.env` (mode 600) as `BK_TEST_ENGINE_TOKEN_EMU` and `BK_TEST_ENGINE_TOKEN_HIL`. Without them, the collector plugin is left out of the pipeline.

Try the planner without Buildkite:

```sh
python3 .buildkite/generate.py | jq '.steps[] | {key, label, depends_on}'
PLAN_CHANGED_FILES="boards/qemu_cortex_m3_ti_lm3s6965.overlay" python3 .buildkite/generate.py | jq '.steps[].key'
PLAN_CHANGED_FILES="README.md" python3 .buildkite/generate.py --format=gha
```

## Device-mode HIL host

**Linux, device passthrough** (what runs the ESP32-C6, FRDM-MCXA153 and nRF52840 DK on the Raspberry Pi 4):

- **Packages** (root): Docker and git. Add the agent user to the `docker` group, which is root-equivalent.
- **Agent binary**: buildkite-agent in `$HOME` (no root).
- **Code**:
  - The repo must be readable from the host.
  - The POC uses a read-only deploy key, plus `git config --global url."git@github.com:<org>/<repo>.git".insteadOf "file:///…"` because the pipeline points at the Mac's `file://` checkout.
  - With a real Git host, just use the pipeline URL.
- **Agents**: one per board, tagged `queue=hil,board=<agent_board>`, `spawn=1`. On the Pi: `ZCI_HIL_BOARDS="esp32c6 frdm_mcxa153 nrf52840dk" ZCI_REPO_REGEX='^<pipeline repo URL>/?$' agent/agentctl install`, then `agentctl start hil-<board>` for each. `agentctl` doesn't survive a reboot; use systemd for a real host.
- **udev rules** (`agent/99-hil.rules.example`, root) give each board a stable `/dev/hil/<board>/serial`, and give libusb probes' USB nodes to `dialout`.
- **Hardware map**: `~/.zephyr-ci/hil/hwmap.yml`, one entry per board (`agent/hwmap.example.yml`; start from `west twister --generate-hardware-map`). Platforms must be fully qualified (`nrf52840dk/nrf52840`).
- **Test Engine**: the HIL suite token in the host's own `~/.zephyr-ci/secrets.d/test-engine.env`. The plan decides from the build agent's environment whether to add the collector, so a HIL host without the token fails its jobs.
- **Probe-flashed boards** (pyocd over CMSIS-DAP, e.g. FRDM-MCXA153):
  - A udev rule gives the probe's USB node to `dialout` (`agent/99-hil.rules.example`).
  - The hardware map's `id` is the probe serial.
  - If pyocd has no built-in target, add `runner_params: [--tool-opt=--pack=/opt/cmsis-packs/<pack>]`. The image ships the MCXA153 pack; add others to `ci/image/Dockerfile`.
- **J-Link-flashed boards** (OpenOCD, e.g. nRF52840 DK; no SEGGER software):
  - A udev rule gives the J-Link's USB node to `dialout`, as for CMSIS-DAP probes.
  - The hardware map uses `runner: openocd` with `--openocd=/usr/bin/openocd` (Debian's build in the image) and `--cmd-pre-init=adapter serial <serial>` in `runner_params`. Quote the `id`: J-Link serials have leading zeros.
  - The SDK's own OpenOCD can't see current J-Link OB probes (USB PID 0x1024, libjaylink 0.3.1), so don't drop the `--openocd` override.
- **Power**: with three bus-powered boards, the Pi 4 logged under-voltage during HIL jobs. Two flashes timed out once when three jobs ran at once (#24); the same three passed together in #26. Use the official 5.1 V/3 A supply and a powered USB hub.
- **UART-flashed boards** (Espressif): in the hardware map, use `serial_pty` with `reset-console.py` and `flash_before: true`, not `serial:` (see `agent/hwmap.example.yml`). Twister holding the tty during flashing breaks esptool.
- **Power cycling** (optional): `~/.zephyr-ci/hil/power-cycle.sh` for your power-control hardware (`agent/power-cycle.example.sh`). Without it, the pre-command hook logs that it isn't power-cycling.
- **Enable the board** in `boards.yml` (remove `enabled: false`).

**Any host, Espressif board over the RFC2217 bridge** (what ran on the POC Mac):

1. `~/.zephyr-ci/venv/bin/python3 -m pip install 'esptool>=5,<6'`
2. Run `agent/hil-serial-bridge /dev/cu.usbserial-XXXX 2217` and keep it running. It listens on loopback only, has no authentication, and serves one connection at a time.
3. Add the board's entry from `agent/hwmap.example.yml` to `~/.zephyr-ci/hil/hwmap.yml`.
4. Start the agent: `ZCI_HIL_BOARDS="simboard esp32c6" agent/agentctl install && agent/agentctl start hil-esp32c6`.

On GitHub Actions a device-mode board runs only if its `agent_board` is listed in the repo variable `ZCI_DEVICE_HIL_RUNNERS`, with a matching `[self-hosted, hil, <agent_board>]` runner. Otherwise the plan drops it. The runner goes on the same Linux HIL host (Docker, udev rules, `~/.zephyr-ci/hil/hwmap.yml`), and the job runs `hil.sh` in the CI container exactly as Buildkite does; this ran for the nRF52840 DK. Don't let Buildkite and GitHub Actions drive the same board: their locks don't see each other.

## Design choices worth knowing

- **Caches are Docker named volumes.** Nothing needs root, and nothing lives on a slow macOS bind mount.
  - The west workspace volume (`zci-ws-<west.yml hash>`) is keyed by manifest, so a Zephyr bump gets a fresh workspace. Old volumes need pruning; each is about 1.8 GB.
  - `flock` serializes `west update` across concurrent containers.
  - ccache is one shared volume. `build.sh` reports per-job hits via a ccache stats log, because `ccache -s` is cumulative.
- **ccache ≥ 4.12.** Zephyr v4.5 silently ignores older ccache unless `CCACHE_IGNOREOPTIONS` is set. The image ships ccache 4.14; the GitHub Actions workflow sets the variable.
- **Files stay yours.** Containers run as the agent's UID (`propagate-uid-gid`), so `git clean` works with no chown step.
- **Hardware lock.** `concurrency: 1` with group `<org>/hil-<board>`, shared across pipelines on purpose. Buildkite sets `runnable_at` when the lock is acquired, so lock waits don't show in the job's wait time.
- **Retries are for infrastructure only.** Automatic retry on `exit_status: -1` (agent lost) and `signal_reason: agent_stop`, never on test failures. Buildkite needed about 2.5–3.5 min to declare a SIGKILLed agent lost.
- **Flaky boards.** `flaky: true` makes the HIL step `soft_fail`.
- **Fork PRs.** Gated in `.buildkite/bootstrap.yml` with `blocked_state: running`. Two reasons:
  - A gate generated by `plan` would come from the fork's own code, after that code already ran.
  - The default `blocked_state: passed` reports an unapproved fork PR as green.

  Better still: don't build forks on HIL hosts at all, and send them to ephemeral agents.
- **Agent hardening.**
  - `no-local-hooks=true`, plus `allowed-repositories` and `allowed-plugins` regexes.
  - `no-local-hooks` silently turns plugins **off** unless `no-plugins=false` is set explicitly, so it is set.
  - Plugin allowlist entries match the normalized source (`github.com/buildkite-plugins/docker-buildkite-plugin#v…`), not `docker#`.
- **Test Engine.** The collector's `pre-exit` hook fails the job when its token variable is unset, and when no report file matches. `generate.py` only adds the plugin when the token is present, and lets emulation shards upload nothing (an empty `--subset` writes no report). HIL jobs must produce a report.

## Extensions

- Size deltas against the default branch in `annotate.sh` (download the last main build's `build.log` artifacts).
- Selection by Kconfig or module changes (`west list` plus `git diff` on `west.yml`) instead of path rules.
- Autoscaled `build` agents (Elastic CI Stack or Buildkite hosted agents), with HIL hosts staying on bare metal.
- SEGGER's `jlink` runner (licensed J-Link software). J-Link boards ran through OpenOCD instead; the RFC2217 bridge covers only UART-flashed boards.
