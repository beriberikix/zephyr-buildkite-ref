# POC report: Zephyr app CI on Buildkite vs GitHub Actions

Date: 2026-11-28. Every number here was measured in this POC unless marked otherwise. Raw build JSON is in `.zci/runs/` (gitignored; produced by `ci/poc/bkapi.py`).

## What ran

| Item | Status |
|---|---|
| Buildkite org `jonathan-beri`, Default cluster, self-hosted queues `build` and `hil`, pipeline `zephyr-buildkite-ref` | ran |
| Local agents on an Apple-silicon Mac (Docker Desktop 8 CPU / 8 GB): `build` spawn 2, `hil` `board=simboard` spawn 1 | ran |
| CI image `zephyr-app-ci:v4.5.0-sdk1.0.1-r2` built locally | ran |
| Emulation (`native_sim/native/64`, `qemu_x86`, 3 shards), 4 board builds, memory annotation | ran, green |
| HIL in `sim` mode (QEMU `qemu_cortex_m3` on the `hil` queue) | ran, green |
| HIL in `device` mode on real hardware (Phase 4) | **not run**: no board attached, and Docker Desktop on macOS can't pass USB through. Needs a Linux host. |
| Scenarios 1–8 on Buildkite | ran (results below) |
| Scenario 9, Test Engine | suites `zephyr-emu` and `zephyr-hil` created. **Upload not verified**: tokens not yet in `secrets.d` at the time of writing. |
| GitHub Actions `ci.yml` in a private repo, hosted `ubuntu-24.04` runners | ran: cold, warm, scenarios 1, 2, 6, 7b, 8 |
| GitHub Actions: fork PR, runner loss, self-hosted HIL | **not run** (private repo with no forks; hosted runners can't be killed; no self-hosted runner). Documented behavior only. |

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
| 9 | Test Engine | suites created; upload pending tokens | n/a |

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
   - The upstream CI image is 7.6 GB compressed for amd64. The purpose-built image is about 0.7 GB compressed (3.1 GB unpacked).

## Comparison

**Where Buildkite was clearly better in this POC**

- **Persistent agents make Zephyr fast.** A warm workspace and ccache on the agent turn every job into seconds of real work.
  - The same full run took 58 s on Buildkite and 5m 35s on GitHub Actions.
  - Each GitHub Actions job spent about 2 minutes on setup, because `action-zephyr-setup` re-fetches west modules every time.
  - Self-hosted GitHub Actions runners would close most of this gap, but you then own the same agent fleet you would with Buildkite.
- **Dynamic pipelines.** `pipeline upload` adds exactly the jobs a change needs. GitHub Actions has to declare every job and skip the ones with empty matrices; skipped jobs show raw names like `build ${{ matrix.board }}`.
- **HIL lock cost.** Both platforms serialized the HIL jobs. On Buildkite the lock is held for about 7 s; on GitHub Actions for about 2.5 minutes per job, because the setup runs inside the locked job. With one physical board, that's roughly 20× more board time per job.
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

**Costs and caveats not measured**

- Buildkite pricing. Check the current per-user and hosted-agent pricing for your plan.
- The operating cost of the agent hosts.
- Real-hardware HIL timing (flash and probe) on either platform.

## POC-to-team changes

1. **A Linux HIL host** for `device` mode. Install the udev rules and a hardware map, and run one agent per board under a service manager (systemd) instead of `agentctl`. Validate flashing, `pre-exit` cleanup and power cycling there.
2. **Build agents:**
   - Linux hosts or an autoscaling group with the CI image pre-pulled.
   - Keep the named-volume caches, and add a prune job for `zci-ws-*` volumes from old manifests (about 1.8 GB each).
3. **Repository:** move from `file://` to the real Git host, with webhook-triggered builds. Configure GitHub's "Allow builds from third-party forked repositories" deliberately, and keep the bootstrap fork gate.
4. **Secrets:** move tokens from files under `$HOME` to a secrets manager, or Buildkite cluster secrets. Revoke the unused POC API token.
5. **Image:**
   - Push `zephyr-app-ci` to a registry, and build it in CI when `ci/image/**` changes.
   - Pin the base by digest; it already is.
   - Bump it with each Zephyr release.
6. **Test Engine:** finish the token setup and confirm uploads. Then use the flaky data to decide when to drop `flaky: true`.
7. **Monitoring:** alert on lost agents, HIL queue depth and lock wait time. Lock waits are invisible in Buildkite's job "wait" field.

## Open questions

- Is real-hardware HIL in this team's scope near term? Most of Buildkite's advantage here, the lock and the persistent HIL host, matters most once a board is attached.
- Would the team accept self-hosted GitHub Actions runners? Comparing those against Buildkite agents is the like-for-like test this POC didn't run.
- Buildkite plan and cost for the expected number of users and agents.
- Do fork PRs need to run at all, or only after a maintainer applies a label?
