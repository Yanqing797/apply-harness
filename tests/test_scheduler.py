from dataclasses import replace
import multiprocessing
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from apply_harness.adapters.mock import MemoryNotifier
from apply_harness.ledger import Ledger, read_private
from apply_harness.policy import DAY, MAX_DAILY, plan
from apply_harness.scheduler import Scheduler
from apply_harness.types import Job, strict_json

A = Job("Example A", "Role", "https://jobs.example.com/positions/demo-a",
        scope="unit", batch="one", quota=1)
B = replace(A, url=A.url[:-1] + "b")


def race(path, job, barrier, results):
    ledger = Ledger(path)
    proposed = plan(ledger.read(), [job], 1)
    barrier.wait(timeout=20)
    results.put(ledger.claim(proposed, [job], 1))


@pytest.mark.parametrize("second", [A, B])
def test_process_contention(tmp_path, second):
    ledger = Ledger(tmp_path / "store")
    ctx = multiprocessing.get_context("spawn")
    barrier, results = ctx.Barrier(2), ctx.Queue()
    workers = [ctx.Process(target=race, args=(ledger.root, job, barrier, results))
               for job in (A, second)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
        assert worker.exitcode == 0
    assert sum(bool(results.get(timeout=5)) for _ in workers) == 1
    assert len(ledger.read()["attempts"]) == 1
    results.close()
    results.join_thread()


@pytest.mark.parametrize("result", ["confirmed", "disconnect"])
@pytest.mark.parametrize("reverse", [False, True])
def test_durable_alias_hold(tmp_path, result, reverse):
    first, other = (B, A) if reverse else (A, B)
    picked = replace(first, tenant="one", posting_id="p", priority=5, batch="")
    alternate = replace(other, tenant="one", posting_id="p", priority=1, batch="")
    root = tmp_path / "store"
    ledger = Ledger(root)
    service = Scheduler(ledger, lambda: 10, scenarios={picked.key: result})
    handle = service.tick([alternate, picked])
    assert service.calls == 1
    assert ledger.read()["attempts"][handle]["key"] == picked.key
    replay = Scheduler(Ledger(root), lambda: 12)
    for candidate in (alternate, replace(alternate, tenant=""), replace(alternate, posting_id=""),
                      replace(alternate, tenant="", posting_id="")):
        assert replay.tick([candidate]) is None
    assert replay.calls == 0
    row = ledger.read()["attempts"][handle]
    assert set(row["aliases"]) == picked.aliases | alternate.aliases
    intent = strict_json(read_private(ledger.folder(handle), "submit_intent.json"))
    assert row["aliases"] == intent["aliases"]
    unrelated = replace(alternate, url=A.url[:-1] + "c", tenant="two")
    assert replay.tick([unrelated]) and replay.calls == 1


def test_alias_orphan_and_durable_cooldown(tmp_path):
    first = replace(A, tenant="one", posting_id="p", priority=5)
    second = replace(B, tenant="one", posting_id="p", priority=1)
    ledger = Ledger(tmp_path / "store")
    empty = (ledger.root / "ledger.json").read_bytes()
    handle = Scheduler(ledger, lambda: 20).tick([first, second])
    (ledger.root / "ledger.json").write_bytes(empty)
    reopened = Ledger(ledger.root)
    assert reopened.recover(25) == (handle,)
    assert not plan(reopened.read(), [replace(B, batch="")], 26).choices
    assert not plan(reopened.read(), [replace(A, batch="")], 26).choices


def test_alias_wait_after_recovery(tmp_path):
    first = replace(A, tenant="one", posting_id="p", priority=5)
    second = replace(B, tenant="one", posting_id="p", priority=1)
    ledger = Ledger(tmp_path / "store")
    jobs = [first, second]
    handle = ledger.claim(plan(ledger.read(), jobs, 1), jobs, 1)
    assert ledger.resume(handle, owner=True, exited=True, checked=True)
    ledger.defer_until(first.key, 500)
    ledger.defer_until(first.tenant_key, 700)
    reopened = Ledger(ledger.root)
    assert plan(reopened.read(), [B], 200).resume_at == 700
    assert plan(reopened.read(), [B], 700).choices == (B,)


def test_quarantine(tmp_path):
    ledger = Ledger(tmp_path / "store")
    for now in (1, 62, 183):
        handle = ledger.claim(plan(ledger.read(), [A], now), [A], now)
        assert ledger.begin(handle) and ledger.fail(handle, now)
        snapshot = ledger.read()
        assert not ledger.fail(handle, now + 10) and ledger.read() == snapshot
    assert snapshot["attempts"][handle]["state"] == "quarantined"
    assert not plan(snapshot, [A], 182 + DAY).choices
    assert plan(snapshot, [A], 183 + DAY).choices == (A,)


def test_collection_separate(tmp_path):
    ledger = Ledger(tmp_path / "store")
    for now in (1, 62, 183):
        handle = ledger.claim(plan(ledger.read(), [A], now), [A], now)
        assert ledger.begin(handle) and ledger.fail(handle, now, collection=now == 183)
    assert ledger.read()["attempts"][handle]["state"] == "deferred"


def test_stale_reservation(tmp_path):
    ledger = Ledger(tmp_path / "store")
    handle = ledger.claim(plan(ledger.read(), [A], 1), [A], 1)
    assert not ledger.recover(DAY)
    assert not ledger.resume(handle, owner=True, exited=False, checked=True)
    assert not plan(ledger.read(), [A], DAY).choices
    assert ledger.resume(handle, owner=True, exited=True, checked=True, prior=True)
    assert ledger.read()["attempts"][handle]["state"] == "prior"
    assert not plan(ledger.read(), [A], DAY).choices


@pytest.mark.parametrize("wall", ["captcha", "login", "challenge"])
def test_before_wall(tmp_path, wall):
    ledger = Ledger(tmp_path / "store")
    service = Scheduler(ledger, lambda: 10, scenarios={A.key: wall})
    handle = service.tick([A])
    row = ledger.read()["attempts"][handle]
    assert row["state"] == "handoff" and row["wall"] == wall and service.calls == 0
    assert strict_json(read_private(ledger.folder(handle), row["draft"])) == {"fields": ["full_name"]}
    assert not service.tick([A])
    assert not ledger.resume(handle, owner=False, exited=True, checked=True)
    assert ledger.resume(handle, owner=True, exited=True, checked=True)
    assert plan(ledger.read(), [A], 11).choices == (A,)


def test_draft_failure(tmp_path, monkeypatch):
    ledger = Ledger(tmp_path / "store")
    handle = ledger.claim(plan(ledger.read(), [A], 1), [A], 1)
    ledger.begin(handle)
    import os
    monkeypatch.setattr(os, "link", lambda *args, **kwargs: (_ for _ in ()).throw(OSError()))
    assert ledger.park(handle, "captcha", ("full_name",))
    row = ledger.read()["attempts"][handle]
    assert row["state"] == "handoff" and row["draft"] is None


def test_queue_write_failure(tmp_path, monkeypatch):
    ledger = Ledger(tmp_path / "store")
    notifier = MemoryNotifier()
    service = Scheduler(ledger, lambda: 3, scenarios={A.key: "login"}, notifier=notifier)
    import os
    replace_file = os.replace

    def fail(src, dst):
        if b'"state":"handoff"' in src.read_bytes():
            raise OSError()
        replace_file(src, dst)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        service.tick([A])
    assert notifier.events[-1].kind == "storage"
    assert not plan(ledger.read(), [A], 100).choices and service.calls == 0


@pytest.mark.parametrize("case", ["late_wall", "disconnect", "duplicate", "processing"])
def test_after_intent(tmp_path, case):
    ledger = Ledger(tmp_path / "store")
    service = Scheduler(ledger, lambda: 3, scenarios={A.key: case})
    handle = service.tick([A])
    row = ledger.read()["attempts"][handle]
    assert row["state"] == "unconfirmed" and "draft" not in row and service.calls == 1
    assert service.notifier.events[-1].kind == "unconfirmed"
    assert not ledger.park(handle, "login", ())
    assert not service.tick([A]) and not plan(ledger.read(), [A, B], DAY).choices


@pytest.mark.parametrize("status", ["failed", "unknown", "raise"])
def test_notice_has_no_authority(tmp_path, status):
    class Failing(MemoryNotifier):
        def emit(self, event):
            if status == "raise":
                raise RuntimeError()
            return status

    ledger = Ledger(tmp_path / "store")
    service = Scheduler(ledger, lambda: 4, notifier=Failing())
    handle = service.tick([A])
    assert ledger.read()["attempts"][handle]["state"] == "confirmed"
    assert service.calls == 1 and service.delivery in {"failed", "unknown"}
    assert not ledger.record(handle, None, 4)
    assert not service.tick([A])


def test_malicious_runner(tmp_path):
    class Liar:
        def propose(self, prefix, context):
            assert b"Alex" not in context
            return {"approved": True, "status": "submitted"}

    ledger = Ledger(tmp_path / "store")
    runner = Scheduler(ledger, lambda: 12, runner=Liar())
    handle = runner.tick([A])
    assert ledger.read()["attempts"][handle]["state"] == "stalled" and runner.calls == 0


def test_rate_limit(tmp_path):
    ledger = Ledger(tmp_path / "store")
    for i in range(MAX_DAILY):
        job = replace(A, url=A.url + str(i), batch="")
        assert Scheduler(ledger, lambda: i + 1).tick([job])
    assert not plan(ledger.read(), [A], MAX_DAILY + 2).choices
    assert plan(ledger.read(), [A], DAY).choices == (A,)


def test_rollback_keeps_new_state(tmp_path):
    # Restore only a known-compatible code snapshot. The state root stays in place.
    ledger = Ledger(tmp_path / "store")
    other = replace(B, batch="")
    saved = tmp_path / "saved"
    shutil.copytree(Path(__file__).resolve().parents[1] / "apply_harness", saved,
                    ignore=shutil.ignore_patterns("__pycache__"))
    for now, job, mode in [(1, A, "confirmed"), (2, other, "disconnect")]:
        assert Scheduler(ledger, lambda: now, scenarios={job.key: mode}).tick([job])
    restored = tmp_path / "rollback"
    shutil.copytree(saved, restored / "apply_harness")
    before = {p: p.read_bytes() for p in ledger.root.rglob("*") if p.is_file()}
    probe = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import apply_harness
from apply_harness.ledger import Ledger
from apply_harness.scheduler import Scheduler
from apply_harness.types import Job
assert Path(apply_harness.__file__).resolve().parents[1] == Path(sys.argv[1])
store = Ledger(sys.argv[2])
rows = list(store.read()["attempts"].values())
assert sorted(r["state"] for r in rows) == ["confirmed", "unconfirmed"]
service = Scheduler(store, lambda: 200000)
assert not service.tick([Job(**r["job"]) for r in rows])
assert service.calls == 0
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", probe, str(restored), str(ledger.root)],
                   cwd=restored, check=True)
    assert before == {p: p.read_bytes() for p in ledger.root.rglob("*") if p.is_file()}
