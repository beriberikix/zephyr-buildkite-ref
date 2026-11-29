#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Drive and time POC builds through the Buildkite REST API (stdlib only).

    ci/poc/bkapi.py create --branch b --commit SHA [--message m] [--env K=V ...]
                           [--pr N --pr-base main --pr-repo URL]     -> prints build number
    ci/poc/bkapi.py wait N             block until build N finishes, print summary
    ci/poc/bkapi.py show N [--json]    summary (or raw JSON) of build N
    ci/poc/bkapi.py unblock N          approve every blocked step in build N
    ci/poc/bkapi.py set-steps FILE     replace the pipeline's UI-defined steps

Reads BUILDKITE_API_TOKEN and BUILDKITE_ORGANIZATION_SLUG from the environment,
or from $ZCI_TOKEN_FILE (default ~/.config/zephyr-ci/agent.env). Never prints them.
Raw build JSON is saved to .zci/runs/<N>.json for the report.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

PIPELINE = os.environ.get("ZCI_PIPELINE", "zephyr-buildkite-ref")
ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / ".zci" / "runs"
TERMINAL = {"passed", "failed", "canceled", "skipped", "not_run", "blocked"}


def _load_env() -> None:
    f = Path(os.environ.get("ZCI_TOKEN_FILE", Path.home() / ".config/zephyr-ci/agent.env"))
    if os.environ.get("BUILDKITE_API_TOKEN") or not f.exists():
        return
    for line in f.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def api(method: str, path: str, body: dict | None = None):
    org = os.environ["BUILDKITE_ORGANIZATION_SLUG"]
    url = f"https://api.buildkite.com/v2/organizations/{org}/pipelines/{PIPELINE}{path}".rstrip("/")
    req = urllib.request.Request(url, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Authorization", f"Bearer {os.environ['BUILDKITE_API_TOKEN']}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path}: HTTP {e.code}: {e.read().decode()[:300]}")


def ts(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def secs(a: str | None, b: str | None) -> str:
    x, y = ts(a), ts(b)
    return f"{(y - x).total_seconds():6.1f}" if x and y else "     -"


def summary(b: dict) -> str:
    out = [f"#{b['number']} {b['state']}  branch={b['branch']}  commit={b['commit'][:7]}  "
           f"total={secs(b.get('started_at'), b.get('finished_at'))}s  {b['web_url']}",
           f"{'state':<10} {'wait':>6} {'run':>6}  {'agent':<30} label"]
    for j in b.get("jobs", []):
        if j.get("type") == "waiter":
            continue
        label = j.get("name") or j.get("label") or j.get("step_key") or j.get("type")
        extra = []
        if j.get("soft_failed"):
            extra.append("soft_failed")
        if j.get("retried"):
            extra.append(f"retried({j.get('retry_type')})")
        if j.get("retries_count"):
            extra.append(f"retry#{j['retries_count']}")
        if j.get("exit_status") not in (None, 0):
            extra.append(f"exit={j['exit_status']}")
        agent = (j.get("agent") or {}).get("name", "")
        out.append(f"{j.get('state', ''):<10} {secs(j.get('runnable_at'), j.get('started_at'))} "
                   f"{secs(j.get('started_at'), j.get('finished_at'))}  {agent:<30} {label} {' '.join(extra)}")
    return "\n".join(out)


def save(b: dict) -> None:
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / f"{b['number']}.json").write_text(json.dumps(b, indent=2))


def main() -> int:
    _load_env()
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("--branch", required=True)
    c.add_argument("--commit", default="HEAD")
    c.add_argument("--message", default="POC scenario")
    c.add_argument("--env", action="append", default=[])
    c.add_argument("--pr")
    c.add_argument("--pr-base")
    c.add_argument("--pr-repo")
    st = sub.add_parser("set-steps")
    st.add_argument("file")
    ub = sub.add_parser("unblock")
    ub.add_argument("number", type=int)
    for name in ("wait", "show"):
        s = sub.add_parser(name)
        s.add_argument("number", type=int)
        s.add_argument("--json", action="store_true")
    a = p.parse_args()

    if a.cmd == "create":
        body = {"commit": a.commit, "branch": a.branch, "message": a.message,
                "env": dict(kv.split("=", 1) for kv in a.env)}
        if a.pr:
            body.update(pull_request_id=int(a.pr), pull_request_base_branch=a.pr_base or "main")
            if a.pr_repo:
                body["pull_request_repository"] = a.pr_repo
        b = api("POST", "/builds", body)
        print(b["number"])
        return 0

    if a.cmd == "set-steps":
        p = api("PATCH", "/", {"configuration": Path(a.file).read_text()})
        print("steps updated:", p.get("web_url"))
        return 0

    if a.cmd == "unblock":
        b = api("GET", f"/builds/{a.number}")
        for j in b["jobs"]:
            if j.get("type") == "manual" and j.get("state") == "blocked":
                api("PUT", f"/builds/{a.number}/jobs/{j['id']}/unblock", {})
                print("unblocked:", j.get("label"))
        return 0

    while True:
        b = api("GET", f"/builds/{a.number}")
        if a.cmd == "show" or b.get("finished_at") or b["state"] in ("blocked",):
            break
        time.sleep(5)
    save(b)
    print(json.dumps(b, indent=2) if getattr(a, "json", False) else summary(b))
    return 0


if __name__ == "__main__":
    sys.exit(main())
