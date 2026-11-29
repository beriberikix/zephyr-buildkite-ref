#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate the Buildkite pipeline for this Zephyr app (JSON on stdout).

    python3 .buildkite/generate.py | jq .          # inspect locally
    PLAN_CHANGED_FILES="boards/frdm_k64f.overlay" python3 .buildkite/generate.py

Tiers:  emulation (twister shards)  ->  per-board build  ->  per-board HIL.
HIL steps wait for emulation, so scarce hardware only sees code that already passed.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CFG = yaml.safe_load((HERE / "boards.yml").read_text())

# Pinned to the latest releases as of 2026-11 (checked with git ls-remote).
DOCKER_PLUGIN = "docker#v5.14.0"
COLLECTOR_PLUGIN = "test-collector#v1.12.0"
ARTIFACTS_PLUGIN = "artifacts#v1.11.0"


def _image() -> str:
    if os.environ.get("ZEPHYR_CI_IMAGE"):
        return os.environ["ZEPHYR_CI_IMAGE"]
    lines = (HERE / "ci-image").read_text().splitlines()
    return next(l.strip() for l in lines if l.strip() and not l.startswith("#"))


IMAGE = _image()
ORG = os.environ.get("BUILDKITE_ORGANIZATION_SLUG", "local-org")

# Retry only infrastructure failures (agent lost / stopped), never test failures.
RETRY = {
    "automatic": [
        {"exit_status": -1, "limit": 2},
        {"signal_reason": "agent_stop", "limit": 2},
    ]
}


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def log(msg: str) -> None:
    print(f"[generate] {msg}", file=sys.stderr)


def slug(board: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", board)


def matches(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, p) for p in patterns)


# --------------------------------------------------------------------------- #
# Change detection and planning
# --------------------------------------------------------------------------- #

def is_pr() -> bool:
    return env("BUILDKITE_PULL_REQUEST", "false") != "false"


def is_fork_pr() -> bool:
    pr_repo = env("BUILDKITE_PULL_REQUEST_REPO")
    return is_pr() and bool(pr_repo) and pr_repo != env("BUILDKITE_REPO")


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def changed_files() -> list[str] | None:
    """Files changed vs the merge base, or None meaning 'run everything'."""
    override = env("PLAN_CHANGED_FILES")
    if override:
        return [f for f in re.split(r"[,\n]", override) if f.strip()]

    if env("BUILDKITE_SOURCE") == "schedule":
        return None

    base = env("BUILDKITE_PULL_REQUEST_BASE_BRANCH") if is_pr() else ""
    if not base:
        default = env("BUILDKITE_PIPELINE_DEFAULT_BRANCH")
        if not default or env("BUILDKITE_BRANCH") == default:
            return None  # default branch: always full
        base = default

    _git("fetch", "--no-tags", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}")
    mb = _git("merge-base", "HEAD", f"origin/{base}")
    if mb.returncode != 0:
        log("no merge base found, falling back to a full run")
        return None
    diff = _git("diff", "--name-only", mb.stdout.strip(), "HEAD")
    if diff.returncode != 0:
        return None
    return [f for f in diff.stdout.splitlines() if f]


def plan(changed: list[str] | None) -> tuple[set[str], bool, str]:
    """Returns (boards to build, run emulation tier?, human-readable reason)."""
    boards = CFG["boards"]
    if changed is None:
        return set(boards), True, "full run (default branch, schedule or no merge base)"

    relevant = [f for f in changed if not matches(f, CFG.get("ignore_paths", []))]
    if not relevant:
        return set(), False, "only docs/ignored files changed"

    picked: set[str] = set()
    for f in relevant:
        hits = [b for b, spec in boards.items() if matches(f, spec.get("paths", []))]
        if not hits:
            return set(boards), True, f"global change ({f})"
        picked.update(hits)
    return picked, False, f"board-scoped change: {', '.join(sorted(picked))}"


# --------------------------------------------------------------------------- #
# Step builders
# --------------------------------------------------------------------------- #

def west_hash() -> str:
    """Key the persistent west workspace by manifest so PRs that bump Zephyr
    don't corrupt the cache other jobs are using."""
    return hashlib.sha256((ROOT / "west.yml").read_bytes()).hexdigest()[:12]


def docker_plugin(devices: list[str] | None = None, env_extra: list[str] | None = None) -> dict:
    cfg = {
        "image": IMAGE,
        "workdir": "/workdir/app",  # the checkout is mounted here
        # Caches are Docker named volumes, not host paths: no root needed to create
        # them, nothing to configure per host, and on macOS the Zephyr tree lives in
        # the VM's filesystem instead of a slow bind mount. They are per Docker
        # daemon, so every agent on one host shares them.
        "volumes": [
            f"zci-ws-{west_hash()}:/workdir",  # persistent west workspace, keyed by west.yml
            "zci-ccache:/ccache",               # persistent ccache (CCACHE_DIR in the image)
        ],
        # Run as the agent's UID/GID so the checkout never gets root-owned files and
        # the agent's next `git clean` works. The image is built for an arbitrary UID.
        "propagate-uid-gid": True,
        "environment": [
            "BUILDKITE_PARALLEL_JOB",
            "BUILDKITE_PARALLEL_JOB_COUNT",
            *(env_extra or []),
        ],
    }
    if devices:
        cfg["devices"] = devices
        # Serial nodes are root:dialout 0660 and the container runs as the agent's
        # UID with no supplementary groups. The name resolves in the image's
        # /etc/group (Debian: 20), which must match the host's dialout GID
        # (Debian, Ubuntu, Raspberry Pi OS: 20).
        cfg["additional-groups"] = ["dialout"]
    return {DOCKER_PLUGIN: cfg}


def collector(files: str, token_env: str, allow_empty: bool = False) -> list[dict]:
    """Test Engine upload, only if the suite token is configured.

    test-collector's pre-exit hook exits 1 when its token variable is unset, which
    fails an otherwise green job. The plan step runs with the same agent
    environment hook (secrets.d) as the test jobs, so its env is the right check.
    Every agent that runs these jobs (including remote HIL hosts) needs the token.

    It also exits 1 when no file matches. allow_empty sets missing-error to 0 for
    jobs that can legitimately produce no report (an emu shard whose twister
    --subset selected no tests); HIL jobs keep the default, since a HIL job
    without a report is a real failure.
    """
    if not os.environ.get(token_env):
        return []
    cfg = {"files": files, "format": "junit", "api-token-env-name": token_env}
    if allow_empty:
        cfg["missing-error"] = 0
    return [{COLLECTOR_PLUGIN: cfg}]


def with_deps(step: dict, *deps) -> dict:
    flat = [d for group in deps for d in (group if isinstance(group, list) else [group])]
    if flat:
        # Always use the object form so it can be mixed with allow_failure entries;
        # the docs only show string-only or object-only lists.
        step["depends_on"] = [d if isinstance(d, dict) else {"step": d} for d in flat]
    return step


def emu_step(gate: list[str]) -> dict:
    e = CFG["emulation"]
    step = {
        "label": ":test_tube: twister emu %N/%t",  # %n is 0-based, %N 1-based
        "key": "emu",
        "command": ".buildkite/scripts/twister-emu.sh " + " ".join(e["platforms"]),
        "parallelism": e["shards"],
        "agents": {"queue": "build"},
        "plugins": [
            docker_plugin(),
            *collector("twister-out/emu-*/twister.xml", "BK_TEST_ENGINE_TOKEN_EMU", allow_empty=True),
        ],
        "artifact_paths": ["twister-out/emu-*/twister.json", "twister-out/emu-*/twister.xml"],
        "timeout_in_minutes": 20,
        "retry": RETRY,
    }
    return with_deps(step, gate)


def build_step(board: str, hil: bool, gate: list[str]) -> dict:
    s = slug(board)
    artifacts = [
        f"build/{s}/zephyr/zephyr.elf",
        f"build/{s}/zephyr/zephyr.hex",
        f"build/{s}/zephyr/zephyr.bin",
        f"build/{s}/build.log",
    ]
    if hil:
        artifacts.append(f"hil-bundle-{s}.tar.gz")
    step = {
        "label": f":hammer_and_wrench: build {board}",
        "key": f"build-{s}",
        "command": f".buildkite/scripts/build.sh '{board}' {s}" + (" hil" if hil else ""),
        "agents": {"queue": "build"},
        "plugins": [docker_plugin()],
        "artifact_paths": artifacts,
        "timeout_in_minutes": 25,
        "retry": RETRY,
    }
    return with_deps(step, gate)


def hil_step(board: str, spec: dict, gate: list[str], after_emu: bool) -> dict:
    s = slug(board)
    ab = spec["hil"]["agent_board"]
    mode = spec["hil"].get("mode", "device")
    if mode not in ("device", "sim"):
        raise SystemExit(f"{board}: hil.mode must be 'device' or 'sim', not {mode!r}")
    # Device mode passes the probe and the board's stable serial symlink through
    # (Linux host with agent/99-hil.rules). A board reached over the network
    # instead, e.g. through agent/hil-serial-bridge, sets `devices: []`.
    devices = None
    if mode == "device":
        devices = spec["hil"].get("devices", ["/dev/bus/usb", f"/dev/hil/{ab}/serial"])
    step = {
        "label": f":electric_plug: hil {board}",
        "key": f"hil-{s}",
        "command": f".buildkite/scripts/hil.sh '{board}' {s}",
        "agents": {"queue": "hil", "board": ab},
        # One job per physical board, org-wide. The group name is shared across
        # pipelines on purpose: two pipelines must not drive the same DK at once.
        "concurrency": 1,
        "concurrency_group": f"{ORG}/hil-{ab}",
        "env": {"HIL_MODE": mode},
        "plugins": [
            # Download on the host: the agent binary can't run inside the container
            # on non-Linux hosts, and this keeps the agent token out of the container.
            {ARTIFACTS_PLUGIN: {"download": f"hil-bundle-{s}.tar.gz", "step": f"build-{s}"}},
            docker_plugin(devices=devices, env_extra=["HIL_MODE", "HWMAP"]),
            *collector(f"twister-hil/{s}/twister.xml", "BK_TEST_ENGINE_TOKEN_HIL"),
        ],
        "artifact_paths": [
            f"twister-hil/{s}/twister.json",
            f"twister-hil/{s}/twister.xml",
            f"twister-hil/{s}/**/handler.log",
        ],
        "timeout_in_minutes": 15,
        "retry": RETRY,
        "soft_fail": bool(spec["hil"].get("flaky")),
    }
    return with_deps(step, f"build-{s}", ["emu"] if after_emu else [], gate)


def report_step(build_keys: list[str], gate: list[str], reason: str) -> dict:
    step = {
        "label": ":bar_chart: memory report",
        "key": "report",
        "command": ".buildkite/scripts/annotate.sh",
        "agents": {"queue": "build"},
        "env": {"PLAN_REASON": reason},
        "depends_on": [{"step": k, "allow_failure": True} for k in build_keys]
                      + [{"step": g} for g in gate],
    }
    return step


# --------------------------------------------------------------------------- #

def main() -> int:
    changed = changed_files()
    picked, run_emu, reason = plan(changed)
    log(f"plan: {reason}")
    if changed is not None:
        log(f"changed files: {changed}")

    selected = {b: spec for b, spec in CFG["boards"].items() if b in picked}
    hil_allowed = (not is_pr()) or CFG.get("hil_on_pr", True)

    steps: list[dict] = []
    gate: list[str] = []

    # Fork PRs are gated BEFORE this script runs, by the block step in the
    # pipeline's Buildkite-side steps (.buildkite/bootstrap.yml). A gate emitted
    # here would come from the fork's own copy of this file, so it could not be
    # trusted. Build #8 of the POC showed the fork's plan step ran on our agent
    # before the old generated gate.
    if is_fork_pr():
        log("fork PR: already approved at the bootstrap gate")

    if run_emu:
        steps.append(emu_step(gate))

    hil_boards = {b: s for b, s in selected.items()
                  if hil_allowed and s.get("hil") and s["hil"].get("enabled", True)}

    if "--format=gha" in sys.argv:
        # Same plan, as GitHub Actions job outputs (one key=value per line) for
        # dynamic matrices. GHA cannot add jobs at runtime, so ci.yml declares every
        # job and skips the ones whose matrix comes back empty.
        e = CFG["emulation"]
        out = {
            "reason": reason,
            "emu": json.dumps(run_emu),
            "emu_platforms": " ".join(e["platforms"]),
            "emu_shards": json.dumps(list(range(1, e["shards"] + 1)) if run_emu else []),
            "boards": json.dumps([{"board": b, "slug": slug(b), "hil": b in hil_boards}
                                  for b in selected]),
            "hil": json.dumps([{"board": b, "slug": slug(b), "mode": s["hil"].get("mode", "device"),
                                "agent_board": s["hil"]["agent_board"],
                                "flaky": bool(s["hil"].get("flaky"))}
                               for b, s in hil_boards.items()]),
        }
        for k, v in out.items():
            print(f"{k}={v}")
        return 0

    for board in selected:
        steps.append(build_step(board, board in hil_boards, gate))
    for board, spec in hil_boards.items():
        steps.append(hil_step(board, spec, gate, after_emu=run_emu))
    if selected:
        steps.append(report_step([f"build-{slug(b)}" for b in selected], gate, reason))

    if not steps:
        # Explicit queue: without one the job goes to the cluster's default queue,
        # which in a fresh Buildkite cluster is a hosted one.
        steps.append({"label": ":zzz: nothing to build", "command": f"echo '{reason}'",
                      "agents": {"queue": "build"}})

    json.dump({"steps": steps}, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
