# Zephyr app CI on Buildkite: reference layout

A starting point for a Zephyr application repo (west "T2" topology: this repo is the manifest and the app) with emulation, build and hardware-in-the-loop tiers.

## How a build flows

```
plan (host) ──> emu x3 shards ──┐
   │                            ├──> hil <board>   (hil queue, one job per physical board)
   └──> build <board> ──────────┘
            │
            └──> memory report (annotation)
```

1. **plan** runs `generate.py`, which diffs against the merge base, picks boards and tiers, and uploads the real pipeline as JSON.
2. **emu** runs `twister` on `native_sim` and `qemu_x86` in N parallel shards (`--subset`).
3. **build** compiles the app once per board with a warm west workspace and ccache. For boards with a rig it also builds the HIL tests (`twister --build-only`) and bundles the output.
4. **hil** waits for its build *and* for emulation, then on a board-attached agent runs `twister --test-only --device-testing`. Nothing is compiled on the rig.
5. **report** posts per-board memory usage to the build page.

Default branch and scheduled (nightly) builds run everything. Docs-only changes run nothing. A change that only touches `boards/<x>*` builds just that board. Any file that matches no board is treated as global.

## Layout

```
.buildkite/
  pipeline.yml        static bootstrap (the only hand-written pipeline YAML)
  generate.py         dynamic pipeline generator
  boards.yml          boards, path scoping, HIL mapping, emulation shards
  ci-image            pinned CI container image
  scripts/            plan, build, twister-emu, hil, annotate (+ shared lib.sh)
agent/                files you install on agent hosts (not used by jobs directly)
  hooks/              environment, pre-command (power-cycle), pre-exit (cleanup)
  buildkite-agent.cfg.example, 99-hil.rules.example, hwmap.example.yml,
  power-cycle.example.sh, Dockerfile
west.yml, CMakeLists.txt, prj.conf, src/     minimal app
tests/emu/smoke       ztest, runs on native_sim and qemu_x86
tests/hil/console     console-harness test, runs on real boards
```

## Try it without Buildkite

```sh
python3 .buildkite/generate.py | jq '.steps[] | {key, label, depends_on}'
PLAN_CHANGED_FILES="boards/frdm_k64f.overlay" python3 .buildkite/generate.py | jq '.steps[].key'
PLAN_CHANGED_FILES="README.md" python3 .buildkite/generate.py
```

## Adopting it

1. Create a pipeline whose step is `buildkite-agent pipeline upload` (or point it at `.buildkite/pipeline.yml`).
2. Agents. Build hosts: `queue=build`, `python3-yaml`, Docker, a few `spawn`s. One agent per board on HIL hosts: `queue=hil,board=<agent_board>`, `spawn=1`. Copy `agent/hooks/*` to the agent's `hooks-path`.
3. HIL hosts: install the udev rules so each board has a stable `/dev/hil/<board>/serial`, create `/etc/zephyr-hil/hwmap.yml` (generate it with `west twister --generate-hardware-map`), and provide `/etc/zephyr-hil/power-cycle.sh` for your power-control hardware.
4. Create two Test Engine suites (emulation, HIL) and put their API tokens in `/etc/buildkite-agent/secrets.d/*.env` as `BK_TEST_ENGINE_TOKEN_EMU` and `BK_TEST_ENGINE_TOKEN_HIL`.
5. Edit `boards.yml`, `west.yml` (pin a release or LTS tag, trim the module allowlist) and `ci-image`.

## Design choices worth knowing

- **Persistent caches, keyed safely.** The west workspace volume is keyed by a hash of `west.yml`, so a PR that bumps Zephyr gets its own workspace instead of corrupting the one other jobs use. ccache is shared. A `flock` serializes `west update` when jobs share a workspace.
- **Hardware lock.** `concurrency: 1` with a group named `<org>/hil-<board>` is shared across pipelines on purpose, so two pipelines never drive the same board. With one agent per board the queue already serializes, so the group matters once you add a second agent or pipeline for the same board.
- **Retries are for infrastructure only.** Automatic retry covers agent loss and agent stop, never test failures.
- **Flaky boards.** `flaky: true` in `boards.yml` makes the HIL step `soft_fail`, and Test Engine collects the data to decide when to promote it.
- **Fork PRs.** The generator puts a `block` step in front of *everything* for fork PRs. Better still, leave fork builds off, or send them to ephemeral or hosted agents. Never to HIL hosts without review.
- **Agent hardening.** The example agent config disables repo-provided hooks and restricts repositories and plugins.

## Verify before relying on it

I wrote this without access to a Buildkite org or Zephyr toolchain, so treat these as the first things to check:

- Plugin versions in `generate.py` (`docker#`, `test-collector#`) and the `ci-image` tag are placeholders. Pin to current releases.
- Twister flags and outputs against your Zephyr version's `twister --help`: `--build-only` then `--test-only --no-clean`, `--subset`, the hardware-map format, and where `twister.xml` and `twister.json` land.
- `allowed-repositories` and `allowed-plugins` syntax against your agent version's configuration docs.
- The `%n` label placeholder for parallel jobs.
- Running containers as root: scripts chown the checkout back to the agent user via `HOST_UID`/`HOST_GID`. Switch to the docker plugin's `propagate-uid-gid` if you prefer.
- Upstream Zephyr's own CI stays on GitHub Actions; this layout is for your application repo.

## Extensions

- Size deltas vs. the default branch: store sizes with `buildkite-agent meta-data` or download the last main build's `build.log` artifacts and diff in `annotate.sh`.
- Selection by Kconfig or module changes via `west list` plus `git diff` on `west.yml`, instead of path rules.
- Autoscaling `build` agents (Elastic CI Stack, or Buildkite hosted agents) while HIL hosts stay on bare metal.
- An agent reading failed-build logs and annotations through the Buildkite MCP server for an AI-assisted fix loop.

<!-- scenario 1: docs-only change -->
