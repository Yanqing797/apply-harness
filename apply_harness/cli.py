"""Offline examples only. The dry run never creates runtime storage."""
import argparse
import json
from collections import Counter
from pathlib import Path
import tempfile

from .ledger import Ledger, UnsafeStore
from .policy import plan
from .scheduler import Scheduler
from .types import load_jobs, strict_json

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"


def demo(dry_run, report=False):
    jobs, invalid = load_jobs((CONFIG / "jobs.example.json").read_bytes())
    profile = strict_json((CONFIG / "profile.example.yaml").read_bytes())
    if invalid or len(jobs) != 3 or len({job.key for job in jobs}) != 3:
        raise ValueError("invalid examples")
    current = 1
    empty = dict(version=0, attempts={}, cooldowns={})
    if dry_run:
        count = len(plan(empty, jobs, current).choices)
        print(f"mode=mock planned={count} dry_run=1")
        return 0
    scenarios = dict(zip((job.key for job in jobs), ("confirmed", "login", "disconnect")))
    parent = Path(tempfile.gettempdir()).resolve()
    if ROOT == parent or ROOT in parent.parents:
        raise UnsafeStore("external runtime required")
    with tempfile.TemporaryDirectory(dir=parent) as name:
        ledger = Ledger(Path(name) / "private")
        service = Scheduler(ledger, lambda: current, scenarios=scenarios, profile=profile)
        for _ in jobs:
            service.tick(jobs)
            current += 1
        replay = Scheduler(Ledger(ledger.root), lambda: current, scenarios=scenarios, profile=profile)
        replay.tick(jobs)
        attempts = ledger.read()["attempts"].values()
        totals = Counter(row["state"] for row in attempts)
        failed = (totals != {"confirmed": 1, "handoff": 1, "unconfirmed": 1}
                  or service.calls != 2 or replay.calls != 0)
        if report:
            if failed:
                return 1
            # Export only state and a synthetic ordinal, never the ledger or job identity.
            states = {row["job"]["url"]: row["state"] for row in attempts}
            print(json.dumps([{"id": label, "state": states[job.url]}
                              for label, job in zip("ABC", jobs)]))
        else:
            print("mode=mock confirmed={confirmed} handoff={handoff} unconfirmed={unconfirmed}".format(
                **{key: totals[key] for key in ("confirmed", "handoff", "unconfirmed")}))
            print(f"mock_submit_calls={service.calls} replay_submit_calls={replay.calls} external_calls=0")
        return int(failed)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="apply_harness", allow_abbrev=False)
    parser.add_argument("command", choices=["demo"])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        return demo(args.dry_run, args.json)
    except (OSError, UnsafeStore, ValueError):
        print("mode=mock error=unavailable")
        return 2
