# Zephyr CI on Buildkite, with real-hardware tests

A worked example of CI for a Zephyr application: emulation tests, per-board builds and hardware-in-the-loop (HIL) tests on real boards, driven by Buildkite with self-hosted agents. The same plan and scripts also run on GitHub Actions, for comparison.

Everything here ran end to end. [`POC-REPORT.md`](POC-REPORT.md) has the measurements, the comparison with GitHub Actions, and every problem found along the way.

Tested with Zephyr **v4.5.0**, Zephyr SDK **1.0.1**, buildkite-agent **4.13.0**, and the plugins `docker#v5.14.0`, `artifacts#v1.11.0` and `test-collector#v1.12.0`. The hardware: an ESP32-C6-DevKitC, an NXP FRDM-MCXA153 and a Nordic nRF52840 DK on a Raspberry Pi 4.

## What you'll build

```
[fork gate]* ─> upload ─> plan ─> emu x3 shards ──┐
                            │                      ├──> hil <board>   (hil queue, one job per board, org-wide lock)
                            └──> build <board> ────┘
                                     └──> memory report (annotation)
  * Buildkite-side step, only for fork PRs
```

1. **fork gate** (fork PRs only): a `block` step defined in Buildkite, not in the repo (`.buildkite/bootstrap.yml`). It stops the build before *any* repo code runs on an agent.
2. **plan**: `generate.py` diffs the change against its merge base, picks boards and tiers, and uploads the real pipeline as JSON.
3. **emu**: twister on `native_sim/native/64` and `qemu_x86`, in parallel shards (`--subset`).
4. **build**: the app, once per board. For boards with HIL it also builds the HIL tests (`twister --build-only`) and bundles them.
5. **hil**: waits for its build *and* for emulation, then runs `twister --test-only --device-testing` on the agent attached to that board. Nothing is compiled on the test host.
6. **report**: per-board memory usage, posted to the build page.

The plan scopes work to the change. Default-branch and scheduled builds run everything; docs-only changes run a no-op step; a change that only touches `boards/<x>*` builds and tests just that board. Any other file counts as global.

On an 8-CPU Mac with warm caches, a full run takes about a minute. A real-board HIL job takes 51–73 s, of which about 3–7 s is flashing and testing.

## Before you start

- Docker (Docker Desktop on macOS works).
- Python 3.
- buildkite-agent 4.13 or later (`brew install buildkite/buildkite/buildkite-agent@4` on macOS, or the release binary on Linux).
- A Buildkite account.
- For real-hardware tests: a Linux machine with Docker that the boards plug into (a Raspberry Pi 4 works), root on it once for udev rules, and the boards.

Nothing on your workstation needs root.

## Step 1: Fork and look at the plan

Fork this repo, or copy it into your own, and clone it. It's a west "T2" workspace: this repo is both the manifest (`west.yml`) and the application.

The planner runs without Buildkite:

```sh
python3 -m pip install 'PyYAML>=6,<7'     # or use ~/.zephyr-ci/venv after step 4
python3 .buildkite/generate.py | jq '.steps[] | {key, label, depends_on}'
PLAN_CHANGED_FILES="boards/qemu_cortex_m3_ti_lm3s6965.overlay" python3 .buildkite/generate.py | jq '.steps[].key'
PLAN_CHANGED_FILES="README.md" python3 .buildkite/generate.py --format=gha
```

The first prints the full pipeline. The second shows a board-scoped plan: one build and one HIL job, no emulation. The third shows a docs-only plan, in the format GitHub Actions uses.

Boards, path rules, HIL settings and emulation shards all live in [`.buildkite/boards.yml`](.buildkite/boards.yml). Add a board there, never in pipeline YAML.

## Step 2: Build the CI image

```sh
ci/image/build.sh
```

This builds `zephyr-app-ci:<tag>` for your machine's architecture, where the tag is the one in `.buildkite/ci-image`. It starts from `ghcr.io/embeddedcontainers/zephyr` (pinned by digest) and adds:

- the arm, x86_64 and RISC-V toolchains;
- ccache 4.14, because Zephyr v4.5 silently ignores ccache older than 4.12;
- esptool and pyocd, plus the CMSIS pack for the MCXA153;
- Debian's OpenOCD, which can talk to current J-Link OB probes (the SDK's can't; see "Board recipes" below).

It took about two minutes on the test Mac and is 4.6 GB unpacked. Python dependencies are pinned in `ci/image/constraints.txt`; `ci/image/build.sh --lock` regenerates them when you bump Zephyr.

Every host that runs jobs needs this image. For a team, push it to a registry and pin it by digest. For a single machine, `docker save zephyr-app-ci:<tag> | gzip -1 | ssh host 'gunzip | docker load'` works, but took 3–11 minutes to a Raspberry Pi.

## Step 3: Set up Buildkite

In your Buildkite organization:

1. **Cluster and queues.** In a cluster, create two self-hosted queues: `build` and `hil`.
2. **Agent token.** Create an agent token for that cluster.
3. **Pipeline.** Create a pipeline whose repository is your fork's URL. Name it `zephyr-buildkite-ref`, or set `ZCI_PIPELINE` for the helper script below.
4. **Pipeline steps.** The steps defined in Buildkite (not in the repo) are versioned in `.buildkite/bootstrap.yml`: the fork gate plus the upload step. Paste that file into Pipeline Settings → Steps, or apply it with the API helper:

   ```sh
   ci/poc/bkapi.py set-steps .buildkite/bootstrap.yml
   ```

   Every step must name a queue. A step without one goes to the cluster's default queue, which in a new organization is a hosted queue.

5. **Webhook.** So that pushes and pull requests start builds, add the pipeline's webhook URL (Pipeline Settings → GitHub) to the GitHub repo as a webhook. Use content type JSON, with the `push` and `pull_request` events. Leave "Build pull requests from third-party forked repositories" off unless you rely on the fork gate.

6. **Token file.** Put the tokens in `~/.config/zephyr-ci/agent.env`, mode 600:

   ```
   BUILDKITE_AGENT_TOKEN=...
   BUILDKITE_ORGANIZATION_SLUG=...
   BUILDKITE_API_TOKEN=...        # optional: only for ci/poc/bkapi.py; never given to agents
   ```

## Step 4: Start the agents

```sh
ZCI_REPO_REGEX='^https://github\.com/<you>/zephyr-buildkite-ref(\.git)?$' agent/agentctl install
agent/agentctl start
agent/agentctl status
```

`install` creates `~/.zephyr-ci` with a Python venv, the agent hooks and one config per agent. `start` runs two `build` agents (`ZCI_BUILD_SPAWN`) and one `hil` agent tagged `board=simboard`, as your user. `ZCI_REPO_REGEX` must match the pipeline's repository URL. Without it, agents accept only this checkout's `file://` URL, which is handy for local-only experiments.

The agents are locked down: repo hooks are disabled, and only the allowed repository and three pinned plugins are accepted. See "Agent hardening" below.

`agentctl` is fine for trying this out, but it doesn't survive a reboot. Use systemd or launchd for a host you rely on.

## Step 5: Run your first build

Push a commit, or press "New Build" in Buildkite, or:

```sh
ci/poc/bkapi.py create --branch main --commit "$(git rev-parse HEAD)"
ci/poc/bkapi.py wait <number>
```

Expect the following:
- **First build:** about 2 minutes. Most of it is the first `west update` into a fresh workspace volume.
- **Later builds:** about a minute. The west workspace and ccache persist in Docker volumes.
- **Board-scoped change:** about 30 s.

The `hil qemu_cortex_m3/ti_lm3s6965` job runs in **sim mode**. It goes through the `hil` queue, the bundle handoff, the per-board lock and twister's device-testing path, but the "board" is QEMU. That proves the CI plumbing before you touch hardware. It says nothing about flashing, probes or serial on real silicon.

Things to try next:
- Change only `README.md`: the build runs one no-op step.
- Change only a file in `boards/`: just that board builds and tests.
- Start two builds at once: the second HIL job waits for the first, even with a free agent, because of the board's lock.
- Make a test fail: the build fails, isn't retried, and HIL is skipped.

## Step 6: Add a board

Add it to `.buildkite/boards.yml`:

```yaml
boards:
  my_board/my_soc:
    paths: ["boards/my_board*"]          # changes here build only this board
    hil: {agent_board: my_board, mode: device}
```

- No `hil:` key means build-only.
- `enabled: false` keeps the mapping but schedules no HIL job, for when no test host is online.
- `flaky: true` makes the HIL job soft-fail. It shows as failed but doesn't fail the build or leave a red check.
- Add the board to `platform_allow` in `tests/hil/console/testcase.yaml`.
- If it needs another west module (HAL), add that module to the `name-allowlist` in `west.yml`. This changes the workspace volume's name, so the next build does one cold `west update`.

## Step 7: Real hardware on a Linux host

This is how three boards ran on a Raspberry Pi 4 with Debian 13. Containers are not privileged: each job gets just the board's USB probe and serial port.

### 7.1 Host setup (once)

1. **Packages** (root): Docker and git. Add the agent's user to the `docker` group, which is root-equivalent on that host.
2. **Agent binary**: buildkite-agent in `$HOME`; no root needed. Check its SHA-256 against the release.
3. **CI image**: load it (step 2).
4. **Repository**: clone your fork. If the repo is private, use a read-only deploy key.

### 7.2 udev rules (root, once per board)

Give each board a stable name and let the container user open its devices. Find the serial numbers with `udevadm info -a -n /dev/ttyACM0 | grep serial` and `lsusb -v`. Adapt [`agent/99-hil.rules.example`](agent/99-hil.rules.example), install it as `/etc/udev/rules.d/99-hil.rules`, then run `udevadm control --reload && udevadm trigger`.

- The **serial port** gets a symlink, `/dev/hil/<agent_board>/serial`.
- A **debug probe driven over libusb** (CMSIS-DAP, J-Link) also needs its USB node given to `dialout`.

Jobs run as the agent's UID with the `dialout` group added. Its group ID must be the same on the host and in the image; it's 20 on Debian, Ubuntu and Raspberry Pi OS.

### 7.3 Hardware map

Create `~/.zephyr-ci/hil/hwmap.yml`, one entry per board. Start from `west twister --generate-hardware-map`, then adapt it with the recipes below; [`agent/hwmap.example.yml`](agent/hwmap.example.yml) has all three. Platform names must be fully qualified (`nrf52840dk/nrf52840`).

### 7.4 Agents

One agent per board, tagged `queue=hil,board=<agent_board>`:

```sh
ZCI_HIL_BOARDS="esp32c6 frdm_mcxa153 nrf52840dk" \
ZCI_REPO_REGEX='^https://github\.com/<you>/zephyr-buildkite-ref(\.git)?$' \
agent/agentctl install
for b in esp32c6 frdm_mcxa153 nrf52840dk; do agent/agentctl start hil-$b; done
```

Make sure `buildkite-agent` is on `PATH` for `agentctl`. If it isn't, the agent fails to start, and its jobs wait in the queue without an error.

### 7.5 Board recipes

By default a device-mode job gets `--device /dev/bus/usb --device /dev/hil/<agent_board>/serial`. Override that with `devices:` in `boards.yml`.

**UART-flashed (Espressif, e.g. ESP32-C6 with esptool)**
- `runner: esp32`, with `id` set to the serial path. Twister passes it to the runner as `--esp-device`.
- Use `serial_pty` with `.buildkite/scripts/hil/reset-console.py` and `flash_before: true`, not `serial:`. If twister holds the port while esptool flashes, the ROM loader handshake breaks ("Unexpected response: b'HAI'").

**CMSIS-DAP probe (e.g. FRDM-MCXA153 with pyocd)**
- `runner: pyocd`, with `id` set to the probe's USB serial. Twister passes it as `--dev-id`.
- If pyocd has no built-in target for the chip, add `runner_params: [--tool-opt=--pack=/opt/cmsis-packs/<pack>]`. The image ships the MCXA153 pack, pinned by checksum. Add others in `ci/image/Dockerfile`.
- The console is the probe's VCOM, as plain `serial:`.

**J-Link OB (e.g. nRF52840 DK with OpenOCD; no SEGGER software)**
- `runner: openocd`, with `runner_params: [--openocd=/usr/bin/openocd, "--cmd-pre-init=adapter serial <serial>"]`.
- Quote the `id`: J-Link serials have leading zeros.
- `/usr/bin/openocd` is Debian's build, linked against libjaylink 0.4.0. The SDK's OpenOCD bundles libjaylink 0.3.1, which doesn't know the J-Link OB's USB product ID 0x1024 and reports "No J-Link device found".
- The openocd runner passes `--dev-id` only to board scripts, and the generic nRF5 setup ignores it, hence the explicit `adapter serial`.

**Power.** Three bus-powered boards on a Pi 4 caused under-voltage warnings, and once two flashes timed out when all three jobs ran together. Use the official 5.1 V/3 A supply and a powered USB hub.

**Power cycling** (optional): put a script at `~/.zephyr-ci/hil/power-cycle.sh` for your switchable hub or relay (see `agent/power-cycle.example.sh`). The pre-command hook runs it before every device-mode job. Without it, the hook logs that it isn't power-cycling. This wasn't tested with real power hardware.

### 7.6 No Linux host? The RFC2217 bridge (Espressif only)

Docker Desktop on macOS can't pass USB devices through. Its USB/IP route attached the ESP32-C6 but couldn't reset it into the ROM loader. For UART-flashed boards, a host-side serial bridge works instead:

1. `~/.zephyr-ci/venv/bin/python3 -m pip install 'esptool>=5,<6'`
2. `agent/hil-serial-bridge /dev/cu.usbserial-XXXX 2217`, kept running. It listens on loopback only, has no authentication and serves one connection at a time.
3. In `boards.yml`, set `devices: []` for that board. In the hardware map, use the `rfc2217://host.docker.internal:2217?ign_set_control` entry from `agent/hwmap.example.yml`.
4. `ZCI_HIL_BOARDS="simboard esp32c6" agent/agentctl install && agent/agentctl start hil-esp32c6`

It's slower than passthrough: about 76 s per job against 51–58 s. Boards flashed through a debug probe still need a Linux host.

## Step 8: Test Engine (optional)

1. In Buildkite, create two Test Engine suites, for example `zephyr-emu` and `zephyr-hil`.
2. Copy each suite's token. Before the first results arrive, it's at the top right of the suite's setup page, labelled "Test Suite API Token".
3. On the build host, put both in `~/.zephyr-ci/secrets.d/test-engine.env`, mode 600:
   ```
   BK_TEST_ENGINE_TOKEN_EMU=...
   BK_TEST_ENGINE_TOKEN_HIL=...
   ```
4. Every HIL host needs `BK_TEST_ENGINE_TOKEN_HIL` in its own copy of that file.

The plan adds the test-collector plugin only when the token is present in its environment. The collector fails a job when its token is missing on that agent, and when no report file matches. Emulation shards are allowed to upload nothing, because an empty `--subset` writes no report. HIL jobs must produce one.

## Step 9: The same pipeline on GitHub Actions

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs the same plan (`generate.py --format=gha`) and scripts:
- Emulation, builds and sim-mode HIL run on hosted `ubuntu-24.04` runners with `action-zephyr-setup`.
- A device-mode board runs only if its `agent_board` is listed in the repository variable `ZCI_DEVICE_HIL_RUNNERS`. It needs a self-hosted runner labelled `[self-hosted, hil, <agent_board>]` on the HIL host, set up as in step 7.
- That job runs `hil.sh` in the same container, with the same workspace volume, devices and hardware map as Buildkite.

Measured on the Pi with the nRF52840 DK, the self-hosted runner took 64–80 s per job against Buildkite's 66–73 s. Hosted runners are much slower for build and emulation: about 2 minutes of setup per job.

Two cautions:
- Don't let Buildkite and GitHub Actions drive the same board. Each platform's lock serializes only its own jobs.
- GitHub recommends against self-hosted runners on public repositories, because fork PRs can run code on them.

## Reference

### Layout

```
.buildkite/
  bootstrap.yml       the pipeline's Buildkite-side steps (fork gate + upload)
  pipeline.yml        repo bootstrap: the plan step
  generate.py         dynamic pipeline generator (also --format=gha for GitHub Actions)
  boards.yml          boards, path scoping, HIL mapping and mode, emulation shards
  ci-image            pinned CI image tag
  scripts/            plan, build, twister-emu, hil, annotate, lib.sh; sim/ = QEMU stand-in for a board;
                      hil/reset-console.py = console relay for UART-flashed boards
.github/workflows/ci.yml   same plan and scripts on GitHub Actions
agent/
  agentctl            install/start/stop/kill/status/logs for agents, no root
  hil-serial-bridge   host-side RFC2217 bridge for a UART-flashed board (loopback only)
  config/             agent config templates (common + build/hil)
  hooks/              environment, pre-command (power-cycle), pre-exit (release probe/serial)
  *.example           udev rules, hardware map, power-cycle script for HIL hosts
ci/image/             CI image: Dockerfile, pinned Python deps, build script
ci/poc/bkapi.py       create, wait for and time builds via the REST API
west.yml, CMakeLists.txt, prj.conf, src/     minimal app
tests/emu/smoke       ztest on native_sim/native/64 and qemu_x86
tests/hil/console     console-harness test for real boards (and qemu_cortex_m3 in sim mode)
```

### Design choices

- **Caches are Docker named volumes.** Nothing needs root, and nothing lives on a slow macOS bind mount.
  - The west workspace volume (`zci-ws-<hash of west.yml>`) is keyed by manifest, so a Zephyr bump gets a fresh workspace. Old volumes need pruning; each is about 1.8 GB.
  - `flock` serializes `west update` across concurrent containers.
  - ccache is one shared volume. `build.sh` reports per-job hits, because `ccache -s` is cumulative.
- **Files stay yours.** Containers run as the agent's UID (`propagate-uid-gid`), so `git clean` works with no chown step.
- **Hardware lock.** Each HIL step has `concurrency: 1` with group `<org>/hil-<board>`, shared across pipelines on purpose. Lock waits don't show in Buildkite's job wait time, because Buildkite sets `runnable_at` when the lock is acquired.
- **Retries are for infrastructure only.** Automatic retry on `exit_status: -1` (agent lost) and `signal_reason: agent_stop`, never on test failures. Buildkite took about 2.5–3.5 minutes to declare a killed agent lost.
- **Fork PRs** are gated in `.buildkite/bootstrap.yml` with `blocked_state: running`.
  - A gate generated by `plan` would come from the fork's own code, after that code already ran.
  - The default `blocked_state: passed` reports an unapproved fork PR as green.
  - Better still, don't build forks on HIL hosts at all.
- **Agent hardening.**
  - `no-local-hooks=true`, plus `allowed-repositories` and `allowed-plugins` regexes.
  - `no-local-hooks` silently turns plugins **off** unless `no-plugins=false` is set explicitly, so it is set.
  - Plugin allowlist entries must match the normalized source (`github.com/buildkite-plugins/docker-buildkite-plugin#v…`), not `docker#`.
- **Sim-mode HIL** uses twister's device-testing path with QEMU as the board. The build step records Zephyr's own QEMU command (`sim-run.sh`), a no-op `--flash-command` stages it, and `--device-serial-pty` boots it. Plain QEMU in twister would rebuild on the test host.

### Gotchas found along the way

[`POC-REPORT.md`](POC-REPORT.md#problems-found-in-the-reference-design-all-fixed-and-committed) lists 19 problems found while getting this to run, all fixed in this repo. The ones most likely to bite elsewhere:
- Zephyr v4.5 silently ignores ccache older than 4.12 (problem 6).
- `no-local-hooks` disables plugins (problem 2).
- Twister holding a UART during esptool flashing (problem 14).
- The SDK's OpenOCD can't see current J-Link OB probes (problem 18).

### Not covered

- SEGGER's own tools: the `jlink` runner, nrfutil and RTT. J-Link boards ran through OpenOCD instead.
- Power cycling with real hardware, scheduled builds, and fork PRs on GitHub Actions.
- Autoscaled build agents (Elastic CI Stack or Buildkite hosted agents), with HIL hosts staying on bare metal.
- Size deltas against the default branch, and selection by Kconfig or module changes instead of path rules.

## License

Apache License 2.0; see [LICENSE](LICENSE).
