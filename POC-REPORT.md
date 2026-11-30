# POC report: Zephyr app CI on Buildkite vs GitHub Actions

Dates: 2026-11-28 to 2026-11-29. Every number here was measured in this POC unless marked otherwise. Raw build JSON is in `.zci/runs/` (gitignored; produced by `ci/poc/bkapi.py`).

## Summary

**What was built.** A Zephyr application repo with three CI tiers driven by one planner (`.buildkite/generate.py`): emulation (twister on `native_sim` and QEMU, sharded), per-board builds with memory reports, and hardware-in-the-loop (HIL) tests. The same plan and scripts run on Buildkite and on GitHub Actions.

**What it showed.**
- **Speed comes from persistent agents, not the platform's scheduler.** A warm full run took 58 s on Buildkite's self-hosted agents and 5m 35s on GitHub's hosted runners. About 2 minutes of every GitHub Actions job is setup (`west update`, SDK and pip restore); compiling takes 10–16 s on both. The hardware isn't comparable (8-CPU Mac against 2-vCPU VMs).
- **Real-hardware HIL works on Buildkite with unprivileged containers.** Three boards with three different flashing methods passed on a Raspberry Pi 4: UART with esptool, CMSIS-DAP with pyocd, and J-Link with OpenOCD (no SEGGER software). They ran together in one build (#26). Each job holds its board for 51–69 s, of which about 7 s is flashing and testing.
- **Buildkite's pipeline model fits HIL better.** Jobs are added at runtime, a lost agent's job is retried automatically, a flaky board soft-fails without a red check, and fork PRs stop before any repo code runs.
- **GitHub Actions needs no infrastructure for the build and emulation tiers** and cost about $0.16 per warm full run in billable minutes. Buildkite list prices are in "Pricing" below: this POC fits the Free plan, and a team would pay about $30 per active user per month on Pro. The cost of running agent hosts was not measured.
- **The reference design needed 19 fixes** to work end to end, all committed (see "Problems found").

- **On the same HIL host, GitHub Actions matched Buildkite.** A self-hosted runner on the Pi ran the nRF52840 DK job in the same container: 64 s and 80 s per job, against 66 s and 73 s on Buildkite. Flashing and testing took about 3 s on both. So the speed gap is hosted against self-hosted runners, not the platform.

**Not settled.** Power cycling, SEGGER's own tools, scheduled builds, fork PRs on GitHub Actions, and Buildkite's actual price for the team: open-source pricing and how webhook-triggered contributors count as users.

**Recommendation.** Either platform can run this CI, HIL included, once the agents or runners are self-hosted next to the boards. The choice comes down to the pipeline model and cost, not speed.
- **Buildkite** if HIL is central and grows past a few boards: runtime job generation, automatic retry of lost agents, soft-fail without a red PR check, and a fork gate before any code runs. These were all measured here, and each needs a workaround on GitHub Actions.
- **GitHub Actions** if the team wants one platform it already pays for: hosted runners for build and emulation, and self-hosted runners only on the HIL hosts. The HIL job here needed about 20 lines of workflow.

Next step: get a Buildkite quote for the team's size (the open points are under "Pricing"), then run a two-week pilot on one real team repo with one Linux HIL host on whichever platform wins on cost. Use the CI image from a registry, run agents or runners under systemd, and give the boards a powered USB hub.

## What ran

| Item | Status |
|---|---|
| Buildkite org `jonathan-beri`, Default cluster, self-hosted queues `build` and `hil`, pipeline `zephyr-buildkite-ref` | ran |
| Local agents on an Apple-silicon Mac (Docker Desktop 8 CPU / 8 GB): `build` spawn 2, `hil` `board=simboard` spawn 1 | ran |
| HIL host: Raspberry Pi 4 (4 GB, Debian 13 arm64, Docker 26.1.5 from Debian), one `hil` agent per board: `esp32c6`, `frdm_mcxa153`, `nrf52840dk`, spawn 1 each | ran (#20–#26) |
| CI image `zephyr-app-ci:v4.5.0-sdk1.0.1-r6` built locally (r2 for the early builds; r3–r6 added RISC-V, esptool, pyocd and its pack, and Debian's OpenOCD) | ran |
| Emulation (`native_sim/native/64`, `qemu_x86`, 3 shards), 4 board builds, memory annotation | ran, green |
| HIL in `sim` mode (QEMU `qemu_cortex_m3` on the `hil` queue) | ran, green |
| HIL in `device` mode on real hardware (Phase 4) | **ran, green** on an ESP32-C6-DevKitC, two ways:<br>• Linux passthrough on a Raspberry Pi 4 (#21, #22)<br>• the Mac through a host-side RFC2217 serial bridge (#18, #19)<br>Docker Desktop USB/IP was tried first: it attached, but couldn't reset the chip into its ROM loader.<br>Also **ran, green** on an NXP FRDM-MCXA153 flashed through its MCU-Link (CMSIS-DAP) with pyocd, on the Pi (#23).<br>Also **ran, green** on an nRF52840 DK flashed through its J-Link OB with Debian's OpenOCD, on the Pi (#24). All three ran at once and passed in #26. The same in #24 timed out two flashes, with the Pi logging under-voltage; both passed when retried alone. |
| Scenarios 1–8 on Buildkite | ran (results below) |
| Scenario 9, Test Engine | **ran, green** (#26). `zephyr-emu` received 2 passing executions per build (#25, #26). `zephyr-hil` received 4 from #26: three on the Pi, one sim. The first attempt (#25) failed an empty emu shard; see problem 19. The HIL token also has to be on every remote HIL host. |
| GitHub Actions `ci.yml` in a private repo, hosted `ubuntu-24.04` runners | ran: cold, warm, scenarios 1, 2, 6, 7b, 8 |
| GitHub Actions self-hosted runner on the Pi, real-board HIL (nRF52840 DK) | **ran, green** (runs 46319196542, 46321141118). Same CI container, workspace volume, devices and hardware map as the Buildkite step. |
| GitHub Actions: fork PR, runner loss | **not run** (private repo with no forks; hosted runners can't be killed). Documented behavior only. |

## Measurements

### Full run, all tiers

| | Buildkite, local agents | GitHub Actions, hosted |
|---|---|---|
| Cold (empty caches) | 2m 11s (#1)¹ | 6m 35s (run 46173292082) |
| Warm | **58–60 s** (#2, #3, #6) | **5m 35s** (run 46173934249) |
| Sum of job run time, warm | 88 s (#3) | 1,284 s = 27 billable min (run 46173934249) |
| Per-job environment setup, warm | ~3 s `west update` (persistent volume) | 1m 56s–2m 33s `action-zephyr-setup` (west modules fetched every job) |
| Board build, warm, job total | 9–15 s | 2m 15s–3m 02s (build step itself 10–16 s) |
| Emu shard, warm, job total | 10–13 s | 2m 38s–2m 51s (twister step 3–22 s) |
| HIL job, warm (sim) | 7–9 s, test 1.3 s | 2m 13s, test step 4 s |
| HIL job, real FRDM-MCXA153, Pi passthrough (pyocd) | 70.4 s (#23, run alongside the ESP32-C6 job on the same Pi). Flash command to pass 14.7 s; pyocd erased 24,576 bytes and programmed 18,688 bytes at 11.6 kB/s | not run |
| HIL job, real nRF52840 DK, Pi passthrough (OpenOCD, J-Link OB) | 160.4 s (#24, concurrent with the other two Pi boards). Flash command to pass 7.8 s; OpenOCD wrote 20,744 bytes in 0.85 s | not run on hosted runners |
| HIL job, real nRF52840 DK, alone, same Pi and container | **66.3 s, 73.1 s** (#28, #27). Flash command to pass 2.7–3.2 s | **self-hosted runner: 64 s, 80 s** (runs 46319196542, 46321141118). Runner "Set up job" 13 s and 30 s; flash command to pass 2.8 s |
| HIL job, one Pi board alone, #24 retries | ESP32-C6 68.8 s, flash command to pass 7.1 s. MCXA153 68.5 s, flash command to pass 6.9 s | not run |
| HIL job, real ESP32-C6, Pi passthrough | 50.6 s (#21), 57.7 s (#22), 73.8 s (#23, concurrent with the MCXA153 job). Flash command 6.2 s, of which the write is 2.4 s; serial attach to pass 0.8 s | not run: hosted runners can't reach the board; the self-hosted runner was set up for the nRF52840 DK only |
| HIL job, real ESP32-C6, Mac RFC2217 bridge | 75.5 s (#18), 75.7 s (#19). Flash command about 41 s, of which the write is 5.0 s; serial attach to pass about 27 s | not run |
| ccache, nrf52840dk, warm | 123/123 hits | 123/123 hits (only with `CCACHE_IGNOREOPTIONS`) |
| Queue wait, warm | up to 28 s (7 jobs on 2 build agents) | ~1–3 s to pick up a hosted runner |

¹ Build #1 failed in teardown (the test-collector issue, fixed in `7925048`), after all compile and test work had completed. Cold `west update` was about 45 s of each emu shard's 1m 6s.

Hardware is not comparable, and that is part of the result. The Buildkite agents ran on an 8-CPU Mac with caches persisting between jobs. GitHub's private-repo hosted runner is 2 vCPU / 8 GB, and each job is a fresh VM. Most of the GitHub Actions gap is setup, not compile: about 2 minutes of `west update`, SDK restore and pip per job, against 10–16 s of real build work.

### Scenarios

| # | Scenario | Buildkite | GitHub Actions |
|---|---|---|---|
| 1 | Docs-only change | #4: 8.5 s, only `:zzz: nothing to build` | PR #1: 12 s, only `plan` |
| 2 | Board-only change (qemu_cortex_m3 overlay) | #5: 32.5 s, build, HIL and report; no emu | PR #2: 5m 07s, same jobs |
| 3a | `src/` change | #6: 56 s, full run | not run (equivalent to the warm full run) |
| 3b | `west.yml` change | #7: 1m 46s, full. New manifest hash means a new workspace volume and a cold `west update` (58 s); ccache still warm | not run |
| 4 | Default branch | #2, #3: full runs | push to `main`: full run |
| 4 | Scheduled | **not run**. `BUILDKITE_SOURCE=schedule` can't be set through the API, and I didn't create a schedule | not run (cron is in `ci.yml`) |
| 5 | Fork PR | gated before any repo code runs, approval via API, then 29 s run (#11). Same-repo PR control: no gate, board-scoped plan from the diff (#12) | not run |
| 6 | Lock serialization (two concurrent builds, two simboard agents) | #13/#14: second HIL held about 8.5 s until the first finished, while a second agent sat idle | PR #2 + PR #3: second HIL held until the first finished (`queue: max`); lock held about 2.5 min per job, of which about 5 s is the test |
| 7a | Agent killed mid-job | #15: SIGKILL at 16:30:25; lost jobs auto-retried at 16:33:00 and 16:34:00 (about 2.5–3.5 min detection); build passed | no built-in automatic retry (docs); not run |
| 7b | Real test failure | #16: failed, `exit=1`, **not** retried; HIL skipped | PR #4: failed, HIL skipped, no retry |
| 8 | Flaky HIL | #17: HIL failed and shown as `soft_failed`; build passed | PR #5: run "success", but the HIL job shows as a **failed check** on the PR |
| 9 | Test Engine | #26: `zephyr-emu` 2 passing executions, `zephyr-hil` 4. #25 first failed an empty emu shard (problem 19) | n/a |

## Real-hardware HIL (Phase 4)

Three boards, three flashing methods: an ESP32-C6-DevKitC-1 over its CP2102N UART (`10c4:ea60`), an NXP FRDM-MCXA153 over its MCU-Link (CMSIS-DAP), and a Nordic nRF52840 DK over its J-Link OB. All three ran on a Raspberry Pi 4. The ESP32-C6 ran on the Mac first.

**Linux passthrough on a Raspberry Pi 4 (the intended production path).**
- Setup:
  - Debian 13 packages `git` and `docker.io`; the user is in the `docker` group, which is effectively root on that host.
  - A udev rule keyed on the CP2102N serial number gives `/dev/hil/esp32c6/serial`.
  - buildkite-agent 4.13.0 is installed in `$HOME`, checked against the release SHA-256.
  - The CI image is copied from the Mac with `docker save | ssh docker load` (both arm64): 416 s (r3), 228 s (r4), 174 s (r5), 681 s (r6).
  - Code comes from the private GitHub repo through a read-only deploy key. A Pi-only `url.insteadOf` maps the pipeline's `file://` URL, so the Mac agents are unchanged. (Since #29 the pipeline builds from the public GitHub URL, and that mapping is gone.)
- The container gets `--device /dev/bus/usb --device /dev/hil/esp32c6/serial --group-add dialout`. No privileged container and no bridge.
- First run (#20) failed. Twister held the tty while esptool flashed and swallowed the first byte of the stub's `OHAI` greeting: "Failed to start stub flasher. Unexpected response: b'HAI'". The fix is the same `flash_before: true` plus a reset-on-open console relay (`reset-console.py`) used for the bridge.
- #21 and #22 then passed. `handler.log` shows the image's compile time from the same build, then `HIL READY`.
- Flash command 6.2 s, write 2.4 s at 921,600 baud, serial attach to pass 0.8 s.
- The rest of the 51–58 s job is setup and teardown, derived from the job and twister timestamps: about 24–28 s before twister starts flashing, and 15–27 s after the pass.
- So the Mac bridge's extra cost was RFC2217 overhead, not the board: about 35 s on flashing and 26 s on the console.

**Probe-flashed board: FRDM-MCXA153 on the same Pi (#23).**
- The board's onboard MCU-Link (`1fc9:0143`, CMSIS-DAP v3) flashes over SWD with pyocd 0.46.1: the `pyocd` runner, `--target=mcxA153` from Zephyr's `board.cmake`, `--dev-id` set to the probe's serial.
- The console is the MCU-Link's VCOM, `/dev/hil/frdm_mcxa153/serial`. Twister holds it as plain `serial:`, which is fine here because flashing goes over SWD, not the UART.
- pyocd has no built-in MCXA153 target, so it needs NXP's CMSIS pack:
  - `NXP.MCXA153_DFP.26.09.00`, 1.3 MB, is in the image (r5), pinned by checksum.
  - The hardware map passes it with `runner_params: [--tool-opt=--pack=…]`.
  - That avoids pyocd's pack index (about 150 MB) and an unpinned latest download.
- Host access: one more udev rule gives this probe's USB node to `dialout`, plus a symlink rule for the VCOM. The container already runs with `--device /dev/bus/usb` and the `dialout` group.
- Evidence (#23): pyocd "Erased 24576 bytes (3 sectors), programmed 18688 bytes (146 pages)… at 11.63 kB/s", then the Zephyr boot banner and `HIL READY`. 1 of 1 passed. The ESP32-C6 job passed at the same time on the same Pi.
- Not tested: LinkServer (NXP's own, proprietary tool).

**J-Link-flashed board: nRF52840 DK on the same Pi (#24).**
- The DK's J-Link OB (`1366:1024`) flashes over SWD with OpenOCD's `jlink` driver. That uses the free libjaylink, so SEGGER's licensed J-Link software isn't needed on the host or in the image.
- The SDK's OpenOCD failed with "No J-Link device found". libusb enumerated the probe, but OpenOCD's bundled libjaylink 0.3.1 has no PID 0x1024 in its table. It was added in libjaylink 0.4.0, checked in the upstream source.
- Debian trixie's `openocd` 0.12.0 links the system libjaylink 0.4.0. It's in the image (r6), and the hardware map selects it with `--openocd=/usr/bin/openocd`.
- The `openocd` runner exports `--dev-id` only as a Tcl variable for board scripts, and the generic nRF5 setup ignores it. So the hardware map adds `--cmd-pre-init=adapter serial 000683612121`.
- Host access: the same two udev rules as the MCXA153 (USB node to `dialout`, VCOM symlink).
- Evidence (#24): "wrote 20744 bytes … in 0.852393s", then the Zephyr boot banner and `HIL READY`. 1 of 1 passed. A manual flash in a container took 1.2 s including verify.

**Three boards on one Pi (#24).**
- With all three Pi hardware jobs running at once, the esptool and pyocd flashes hung until twister's 60 s flash timeout. The nRF52840 DK passed in the same window.
- Retried one at a time, both passed (68.8 s and 68.5 s).
- The kernel logged "Undervoltage detected!" repeatedly, from the moment those jobs started, and `vcgencmd get_throttled` reports 0x50000: under-voltage and throttling occurred. The Pi powers all three boards over USB.
- Under-voltage is the likely cause; it isn't proven. Load on 4 cores and an SD card is the alternative explanation. Even idle, `docker run … true` takes about 17 s on this Pi.
- #26 then ran all three at once and passed (nRF 74.6 s, ESP32-C6 137.3 s, MCXA153 136.2 s), with one under-voltage event logged. So the failure is intermittent, not deterministic.
- Fix to try first: a proper supply and a powered USB hub. If flashes still time out under load, serialize HIL jobs per host as well as per board.

**Self-hosted GitHub Actions runner on the same Pi.**
- actions/runner 2.338.2 (linux-arm64, checksum checked against the release notes), registered to the repo with labels `hil,nrf52840dk`, run with `run.sh` (no service, no root).
- The workflow's device-mode HIL step runs `hil.sh` with `docker run`: the same image, `zci-ws-<hash>` workspace volume, `/dev/bus/usb` and serial devices, `dialout` group and host hardware map as the Buildkite docker plugin. Sim mode keeps `action-zephyr-setup` on hosted runners.
- Two runs passed: 64 s and 80 s per job, against 66 s and 73 s for Buildkite-only nRF builds (#27, #28) on the same host. Flash command to pass was 2.7–3.2 s on both platforms. The difference is the runner's "Set up job" (13 s, then 30 s) against Buildkite's checkout and plugin setup; neither was tuned.
- On both platforms about 10–35 s pass between twister's last line and the end of the step. That's container teardown on this Pi, not test time.
- **The two systems can't share a board safely.** Buildkite's concurrency group and GitHub's `concurrency` group each serialize only their own jobs. With both live, a push could make both flash the nRF52840 DK at once. For the test, the Buildkite agent for that board was stopped while GitHub jobs ran. After the test the runner was stopped and the `ZCI_DEVICE_HIL_RUNNERS` variable removed. A team running both needs a host-side lock, or one owner per board.
- GitHub recommends against self-hosted runners on public repositories, because fork PRs can run code on them. This repo is private. Buildkite's fork gate (problem 3) covers that case.

**The Mac: ESP32-C6 without Linux passthrough.** Zephyr target `esp32c6_devkitc/esp32c6/hpcore`, flashed with the `esp32` runner (esptool 5.7.0); the test is the console harness. Docker Desktop has no device passthrough, so two routes were tried.

**USB/IP (Docker Desktop's documented route).** Three attempts, then abandoned:
- The jiegec/usbip `host` example (commit `d5774284`) exported the CP2102N. A `--privileged --pid=host` helper container attached it, and Linux's `cp210x` driver created `/dev/ttyUSB0` in the VM.
- An unprivileged container then reached the chip over `--device /dev/ttyUSB0`: serial data flowed both ways, and the ROM boot message was read.
- Auto-reset into download mode failed every time: "Wrong boot mode detected (0xc)". This happened with both the `rusb` and `nusb` backends, and with a slower custom reset sequence.
- The server log shows the CP210x `SET_MHS` modem-line requests being forwarded. The same probe on macOS succeeds immediately.
- Likely cause, not proven: macOS keeps its own `AppleUSBSLCOM` driver attached (`/dev/cu.usbserial-*` stays present during the export), so two hosts drive the modem lines.
- It also needs a privileged container, which this POC otherwise avoids.

**RFC2217 bridge (used).**
- `agent/hil-serial-bridge` runs esptool's `esp_rfc2217_server` on the host. It's patched to bind 127.0.0.1, because upstream binds all interfaces with no authentication.
- The hardware map gives twister `rfc2217://host.docker.internal:2217?ign_set_control` as the board id. Twister passes that id to the esp32 runner as `--esp-device`.
- `reset-console.py` relays the console as `serial_pty`, and `flash_before: true` serializes the bridge's single connection.
- No privileged container, no root, no USB in the container. The server performs the reset sequences on the host, so no modem-line timing crosses the network.
- Evidence (#19, from `handler.log`): the ROM banner, Zephyr's simple boot with the image's compile time (`22:31:58`, built in the same build), then `HIL READY`. 1 of 1 test passed.
- Scope: this covers UART-flashed boards. Boards flashed through a debug probe need device passthrough on a Linux host (below).

**Timing on the Mac bridge.**
- The HIL job holds the board's lock for about 76 s, against about 7 s in sim mode. Writing 143,808 bytes at 921,600 baud takes 5.0 s.
- The rest isn't optimized:
  - The runner and esptool each open an RFC2217 connection.
  - 27 s pass between serial attach and the pass line. Not investigated.
- The ROM logs "SHA-256 comparison failed… attempting to boot anyway" for the simple-boot image. It's non-fatal and wasn't investigated.

## Problems found in the reference design (all fixed and committed)

1. **`allowed-plugins` never matched.** The agent compares against the normalized source (`github.com/buildkite-plugins/docker-buildkite-plugin#v…`), not `docker#`.
2. **`no-local-hooks=true` silently disabled every plugin** (agent 4.13 `agent_start.go`), so the docker steps would have run on the bare host. Fixed with an explicit `no-plugins=false` (`697fc66`).
3. **Fork-PR gate came too late.** The generated `block` ran after `upload` and `plan` had already executed the fork's `.buildkite/` code on our agent (#8). The gate moved to the Buildkite-side steps (`.buildkite/bootstrap.yml`).
4. **A blocked fork PR reported green.** The default `blocked_state: passed` showed the build as passed while it waited (#9). Set to `running`.
5. **test-collector failed green jobs** when its token variable was unset (#1). The plugin is now added only when the token is present.
6. **Zephyr v4.5 silently ignores ccache < 4.12.**
   - Debian's 4.11 and Ubuntu 24.04's apt ccache both fall below it.
   - The image ships ccache 4.14.3. The workflow sets `CCACHE_IGNOREOPTIONS`.
   - `action-zephyr-setup` users on v4.5 get no compiler caching without that variable.
7. **A step without a queue went to the cluster's default queue**, which is a hosted queue in a new org (`nothing to build` step).
8. **Plain QEMU in sim-mode HIL rebuilt on the rig.** Twister's QEMU handler runs `ninja run`, which rebuilds a bundle from a different checkout. Sim mode now goes through `--device-testing` with a stand-in flash command and serial PTY: the same code path as device mode, and zero compiles on the rig.
9. **Smaller fixes:**
   - `%n` is 0-based (`%N` is 1-based).
   - `native_sim` is 32-bit and has no multilib on arm64, so the emulator target is `native_sim/native/64`.
   - `mktemp --suffix` is GNU-only.
   - `buildkite-agent` can't run inside a Linux container on a macOS host, so bundle download uses the artifacts plugin on the host.
   - The upstream CI image is 7.6 GB compressed for amd64. The purpose-built image was about 0.7 GB compressed (3.1 GB unpacked) before the RISC-V toolchain. With it (r3) it's 4.5 GB unpacked; compressed size not measured.
10. **Device-mode HIL hard-coded Linux devices.** `/dev/bus/usb` and `/dev/hil/<board>/serial` would fail `docker run` on any host without them. Now `hil.devices` in `boards.yml`, with that list as the default.
11. **`esp_rfc2217_server` stalls on macOS** before it accepts connections. It resolves `gethostname()` for a banner, which blocks for a long time, while clients time out in the listen backlog. It looks like "Remote does not seem to support RFC2217". The wrapper answers that lookup locally.
12. **GitHub Actions would queue device-mode HIL forever** with no matching self-hosted runner. The plan step now drops device boards that aren't listed in `vars.ZCI_DEVICE_HIL_RUNNERS`.
13. **`stat -f '%Lp'` first broke Linux hosts.** On GNU stat, `-f` means filesystem status and exits 0, so `agentctl` rejected a mode-600 token file. The environment hook would also have skipped every `secrets.d` file. GNU syntax is now tried first.
14. **Twister holding the board's UART during esptool flashing** corrupts the ROM-loader exchange (#20). For UART-flashed boards, the hardware map uses `flash_before: true` and `reset-console.py` instead of `serial:`.
15. **Device passthrough needs the `dialout` group** inside the container. The agent's UID alone can't open a `root:dialout 0660` tty. The generator now adds `additional-groups: [dialout]` whenever devices are passed through.
16. **`ADD --chmod=0644` also set the directory it created to 0644**, which isn't traversable, so the pack was unreadable for non-root jobs. The permissions `RUN` now resets the directory to 0755 (r5).
17. **pyocd pins `pylink-square<2`**, so adding it moved pylink from 2.1.0 to 1.7.0. Only SEGGER's jlink runner uses it, and that wasn't tested (the J-Link board ran through OpenOCD).
18. **The SDK's OpenOCD can't see current J-Link OB probes.** Its bundled libjaylink 0.3.1 predates USB PID 0x1024 and reports "No J-Link device found" for the nRF52840 DK. The image (r6) adds Debian's `openocd`, built against libjaylink 0.4.0.
19. **test-collector failed an empty emulation shard** (#25). Twister writes no `twister.xml` when `--subset 3/3` selects no tests, and the plugin exits 1 when no file matches. That blocked HIL. Emu steps now set `missing-error: 0`; HIL steps keep the default, because a HIL job without a report is a real failure.

## Comparison

**Where Buildkite was clearly better in this POC**

- **Persistent agents make Zephyr fast.** A warm workspace and ccache on the agent turn every job into seconds of real work.
  - The same full run took 58 s on Buildkite and 5m 35s on GitHub Actions.
  - Each GitHub Actions job spent about 2 minutes on setup, because `action-zephyr-setup` re-fetches west modules every time.
  - Self-hosted GitHub Actions runners would close most of this gap, but you then own the same agent fleet you would with Buildkite.
- **Dynamic pipelines.** `pipeline upload` adds exactly the jobs a change needs. GitHub Actions has to declare every job and skip the ones with empty matrices; skipped jobs show raw names like `build ${{ matrix.board }}`.
- **HIL lock cost.** Both platforms serialized the HIL jobs.
  - In sim mode, Buildkite holds the lock for about 7 s. GitHub Actions holds it for about 2.5 minutes per job, because the setup runs inside the locked job. With one physical board, that's roughly 20× more board time per job.
  - On real boards, Buildkite held it for 51–69 s per job on the Pi when the job ran alone (passthrough, all three boards) and about 76 s on the Mac (bridge). Only about 7 s of that is flashing and testing; the rest is checkout, `west update`, artifact download and container start.
  - A GitHub Actions self-hosted runner on the same Pi, running the same container, held the nRF52840 DK for 64–80 s against Buildkite's 66–73 s. The ~2 min hosted-runner setup doesn't apply there.
- **Infrastructure retries.** `retry.automatic` on `exit_status: -1` recovered a killed agent with no human involved (about 3 min to detect). GitHub Actions has no built-in automatic retry.
- **Soft-fail semantics.** Buildkite's `soft_fail` is a distinct state. GitHub's `continue-on-error` turns the run green but leaves a red check on the PR, which a required check would block on.
- **Fork gating before code runs.** A Buildkite-side `block` with `if: build.pull_request.repository.fork` holds the build before any agent work. GitHub Actions has approval policies at the repo level, which is good, but they're all-or-nothing per run.

**Where GitHub Actions was better or equal**

- **Zero infrastructure** for the build and emulation tiers. No agents, image or volumes to manage.
- **Equal path filtering** for the cases tested: docs-only and board-only took the same planner output.
- **Lock queueing now works.** `concurrency` with `queue: max` (May 2026) keeps up to 100 waiting jobs. The old one-pending limit no longer applies.
- **Lower idle cost for a small team** (not measured beyond billable minutes):
  - A warm full run used 27 billable minutes. At the documented $0.006/min for a 2-core Linux runner, that's about $0.16 per run.
  - The Pro plan's $18 monthly credit covers about 110 such runs.

**Pricing**

List prices from [buildkite.com/pricing](https://buildkite.com/pricing/), fetched 2026-11-29. The page is undated. These are list prices, not a quote.

- **The POC fits the Free plan.** It has 1 user, 5 self-hosted agents and a few Test Engine executions per build. Free allows 5 active users, 10 concurrent self-hosted jobs and 250k test executions a month.
- **A team would be on Pro.** It costs $30 per active user per month and includes 10 self-hosted agents, then $3.50 per agent per month, up to 250 agents. Pro allows up to 50 users. Enterprise is "Contact sales", with a 30-user minimum.
- An "active user" is anyone who logs in, uses the API or triggers a build in a month.
- Agent charges follow "sustained monthly usage", not peaks.

| Team (list price, Pro) | Agents | Per month |
|---|---|---|
| 10 engineers | ≤10 | $300 |
| 20 engineers | 20 | $600 + 10 × $3.50 = $635 |
| 40 engineers | 40 | $1,200 + 30 × $3.50 = $1,305 |

What matters for this design:

- **Every HIL board is an agent,** since each board has its own agent so it can be locked. A 20-board farm plus build agents goes past the 10 included agents, but user seats still dominate the bill.
- **Test Engine history is short below Enterprise.** Free keeps 24 hours, Pro 7 days and Enterprise 28 days. Pro also gets one flaky-test workflow. Seven days is thin for spotting intermittent HIL failures.
- **Retention:** builds are kept 30 days on Free, 90 days on Pro and 1 year on Enterprise. Artifacts are kept 30 days on Free and Pro.
- **Single sign-on and signed pipelines need Pro.** Activity log, private log storage, SCIM and pipeline templates are Enterprise only. If audit logging or keeping logs on your own storage is a requirement, that points to Enterprise.
- **Hosted agents** weren't used here. Linux is $0.004 per vCPU minute, and Pro includes 4,000 vCPU minutes a month.
- **Open source:** Buildkite offers "special pricing" with no public terms. It applies to this now-public repo if eligible.

Questions for Buildkite sales:

- Does a contributor whose PR triggers a build through the webhook count as an active user?
- What are the open-source terms?
- Is Pro billed monthly or annually? The page doesn't say.

For comparison:

- **GitHub Actions** cost about $0.16 per warm full run on hosted runners (above). No fee was charged for the self-hosted runner in this POC. GitHub's self-hosted runner pricing wasn't checked against its current page.
- **A fully self-hosted open-source CI** has no license fee. It needs a person to run the server, its database, upgrades, backups and single sign-on, and to provide test analytics. Buildkite's control plane can't be self-hosted; only the MIT-licensed agent and plugins are open source.

**Costs and caveats not measured**

- The operating cost of the agent hosts and of a self-hosted CI server.
- SEGGER's `jlink` runner on either platform. Real-hardware HIL on GitHub Actions ran for one board only.

## POC-to-team changes

1. **HIL hosts.**
   - Use Linux hosts with passthrough, as on the Raspberry Pi. It's faster than the Mac bridge and simpler. Keep the bridge only for boards that must stay on a Mac.
   - Run the agent under systemd, not `agentctl`, and replace the agent's `docker` group membership with something narrower if the host is shared.
   - Pre-pull the image from a registry instead of `docker save`. Copies to the Pi took 174–681 s.
   - Power each board from a powered hub, not the Pi. Three bus-powered boards caused under-voltage and flash timeouts when jobs overlapped (#24).
   - Still unvalidated:
     - `pre-exit` cleanup
     - power cycling
   - About 45–60 s of each Pi HIL job is setup and teardown around 7 s of board time: checkout, `west update`, artifact transfer, and about 17 s just to start a container on this Pi. A slimmer HIL workspace and faster host storage (SSD instead of SD card) are the next speed-ups.
2. **Build agents:**
   - Linux hosts or an autoscaling group with the CI image pre-pulled.
   - Keep the named-volume caches, and add a prune job for `zci-ws-*` volumes from old manifests (about 1.8 GB each).
3. **Repository:** done after the POC: since #29 the pipeline and all agents use the GitHub URL (`allowed-repositories` updated on both hosts). Push-triggered builds need the GitHub webhook. Buildkite's "Build pull requests from third-party forked repositories" is off by default; keep it off or rely on the bootstrap fork gate.
4. **Secrets:** move tokens from files under `$HOME` to a secrets manager, or Buildkite cluster secrets. Revoke the unused POC API token.
5. **Image:**
   - Push `zephyr-app-ci` to a registry, and build it in CI when `ci/image/**` changes.
   - Pin the base by digest; it already is.
   - Bump it with each Zephyr release.
6. **Test Engine:** uploads work (#26). Put suite tokens in a secrets manager or cluster secrets rather than per-host files, since every HIL host needs the HIL token. Then use the flaky data to decide when to drop `flaky: true`.
7. **Monitoring:** alert on lost agents, HIL queue depth and lock wait time. Lock waits are invisible in Buildkite's job "wait" field.

## Open questions

- Which boards does the team need under HIL? UART-flashed boards are proven on Linux and macOS hosts, CMSIS-DAP-flashed boards (pyocd) and J-Link OB boards (OpenOCD) on Linux. Concurrent jobs on one host, and SEGGER-only flows such as nrfutil and RTT, are the remaining gaps.
- Would the team accept self-hosted GitHub Actions runners for HIL? They matched Buildkite's speed here (one board, two runs each). The open part is operations: runner updates, the public-repo fork risk, and sharing boards between systems.
- Buildkite cost at the team's real size, and the sales questions under "Pricing".
- Do fork PRs need to run at all, or only after a maintainer applies a label?
