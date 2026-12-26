from dataclasses import replace
import os

import pytest

from apply_harness.adapters.mock import MockBrowserAdapter, mock_approval
from apply_harness.intent import PreSubmitCheck, execute
from apply_harness.ledger import Ledger, read_private
from apply_harness.policy import plan
from apply_harness.types import Job, strict_json

A = Job("Example A", "Example Role A", "https://jobs.example.com/positions/demo-a")


def ready(tmp_path, action="apply"):
    ledger = Ledger(tmp_path / "private")
    handle = ledger.claim(plan(ledger.read(), [A], 10), [A], 10)
    assert ledger.begin(handle)
    browser = MockBrowserAdapter(A, handle, lambda: 10, action=action)
    assert ledger.review(handle)
    check = PreSubmitCheck.evaluate(browser.observe(), A, handle, 10)
    approval = mock_approval(browser, check, 10)
    return ledger, handle, browser, check, approval


@pytest.mark.parametrize("failure", [
    "missing", "reject", "expired", "page", "action", "form", "attachment",
    "attempt", "origin", "image", "wall", "unknown", "forged",
])
def test_last_gate(tmp_path, failure):
    ledger, handle, browser, check, approval = ready(tmp_path)
    clock = lambda: 90 if failure == "expired" else 10
    if failure == "missing":
        approval = None
    elif failure == "reject":
        approval = replace(approval, accepted=False)
    elif failure == "attempt":
        approval = replace(approval, attempt="other")
    elif failure == "forged":
        approval = {"approved": True}
    elif failure == "unknown":
        check = replace(check, verdict="UNKNOWN")
    changes = {"action": {"action": "other"}, "page": {"version": 2},
               "form": {"fields": (("full_name", "changed"),)},
               "attachment": {"attachments": ("other",)}, "image": {"visible": False},
               "origin": {"source": "other"}, "wall": {"wall": "login"}}
    if failure in changes:
        browser.page = replace(browser.page, **changes[failure])
    assert not execute(ledger, handle, browser, check, approval, clock)
    assert browser.calls == 0


@pytest.mark.parametrize("where", ["armed", "intent", "action", "before_record", "recorded"])
def test_interrupt_and_restart(tmp_path, where):
    ledger, handle, browser, check, approval = ready(tmp_path)

    class Interruption(BaseException):
        pass

    def interrupt(at):
        if at == where:
            raise Interruption()

    with pytest.raises(Interruption):
        execute(ledger, handle, browser, check, approval, lambda: 10, interrupt)
    reopened = Ledger(ledger.root)
    reopened.recover(100)
    expected = "confirmed" if where == "recorded" else "unconfirmed"
    assert reopened.read()["attempts"][handle]["state"] == expected
    assert not plan(reopened.read(), [A], 200000).choices
    assert not execute(reopened, handle, browser, check, approval, lambda: 10)
    assert browser.calls == int(where not in {"armed", "intent"})


def competing_executor(root, handle, barrier, results):
    ledger = Ledger(root)
    browser = MockBrowserAdapter(A, handle, lambda: 10, action="apply")
    check = PreSubmitCheck.evaluate(browser.observe(), A, handle, 10)
    approval = mock_approval(browser, check, 10)
    barrier.wait(timeout=20)
    try:
        execute(ledger, handle, browser, check, approval, lambda: 10)
    except BlockingIOError:
        pass
    results.put(browser.calls)


def test_process_action_once(tmp_path):
    import multiprocessing

    ledger, handle, _, _, _ = ready(tmp_path)
    ctx = multiprocessing.get_context("spawn")
    barrier, results = ctx.Barrier(2), ctx.Queue()
    workers = [ctx.Process(target=competing_executor, args=(ledger.root, handle, barrier, results))
               for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
        assert worker.exitcode == 0
    assert sorted(results.get(timeout=5) for _ in workers) == [0, 1]
    assert ledger.read()["attempts"][handle]["state"] == "confirmed"
    results.close()
    results.join_thread()


def test_intent_and_once(tmp_path):
    ledger, handle, browser, check, approval = ready(tmp_path)
    assert execute(ledger, handle, browser, check, approval, lambda: 10)
    directory = ledger.folder(handle)
    data = strict_json(read_private(directory, "submit_intent.json"))
    assert data["attempt"] == handle and data["key"] == A.key and data["check"] == check.ref
    assert data["utc"].endswith("+00:00")
    assert not execute(ledger, handle, browser, check, approval, lambda: 10)
    assert browser.calls == 1
    assert not browser.port.submit_once(browser.last_grant).acted
    assert browser.calls == 1


@pytest.mark.parametrize("where", ["snapshot", "intent", "sync"])
def test_storage_failures(tmp_path, monkeypatch, where):
    ledger, handle, browser, check, approval = ready(tmp_path)
    original = os.fsync

    def broken(fd):
        raise OSError()

    def sabotage(at):
        if at == "armed" and where == "intent":
            monkeypatch.setattr(os, "link", lambda *a, **k: broken(0))
        if at == "armed" and where == "sync":
            monkeypatch.setattr(os, "fsync", broken)

    if where == "snapshot":
        monkeypatch.setattr(os, "fsync", broken)
    with pytest.raises(OSError):
        execute(ledger, handle, browser, check, approval, lambda: 10, sabotage)
    assert not browser.calls
    monkeypatch.setattr(os, "fsync", original)
    Ledger(ledger.root).recover(11)
    assert not plan(ledger.read(), [A], 200000).choices


def test_active_executor_cannot_be_recovered(tmp_path):
    ledger, handle, browser, check, approval = ready(tmp_path)
    with ledger.executor():
        with pytest.raises(BlockingIOError):
            ledger.recover(20)
        with pytest.raises(BlockingIOError):
            ledger.resume(handle, owner=True, exited=True, checked=True)
    assert execute(ledger, handle, browser, check, approval, lambda: 10)


@pytest.mark.parametrize("damage", ["removed", "changed", "linked"])
def test_intent_loss_before_action(tmp_path, damage):
    from apply_harness.ledger import UnsafeStore

    ledger, handle, browser, check, approval = ready(tmp_path)

    def sabotage(at):
        if at == "intent":
            file = ledger.folder(handle) / "submit_intent.json"
            if damage == "removed":
                file.unlink()
            elif damage == "changed":
                file.write_bytes(b"{}")
            else:
                os.link(file, file.parent / "second")

    with pytest.raises((OSError, UnsafeStore)):
        execute(ledger, handle, browser, check, approval, lambda: 10, sabotage)
    assert browser.calls == 0
    assert not plan(ledger.read(), [A], 20).choices


def test_review_challenge(tmp_path):
    ledger, handle, browser, check, approval = ready(tmp_path)
    browser.page = replace(browser.page, wall="captcha")
    assert not execute(ledger, handle, browser, check, approval, lambda: 10)
    assert ledger.read()["attempts"][handle]["state"] == "handoff" and not browser.calls


def test_alias_wait_at_arm(tmp_path):
    ledger = Ledger(tmp_path / "store")
    first = replace(A, tenant="one", posting_id="p", priority=5)
    second = replace(first, url=A.url[:-1] + "b", priority=1)
    jobs = [first, second]
    handle = ledger.claim(plan(ledger.read(), jobs, 10), jobs, 10)
    assert ledger.begin(handle) and ledger.review(handle)
    browser = MockBrowserAdapter(first, handle, lambda: 10)
    check = PreSubmitCheck.evaluate(browser.observe(), first, handle, 10)
    approval = mock_approval(browser, check, 10)
    ledger.defer_until(second.key, 30)
    assert not execute(ledger, handle, browser, check, approval, lambda: 10)
    assert browser.calls == 0


def interleave(root, handle, change):
    from apply_harness.types import HOST

    other = Ledger(root)
    if change == "external":
        assert other.read()["attempts"][handle]["state"] == "verifying"
        assert not other.record(handle, None, 11)
    else:
        other.defer_until(HOST if change == "wait" else "unrelated", 500)


@pytest.mark.parametrize("change", ["wait", "external", "version", "deadline", "valid"])
def test_atomic_grant(tmp_path, change):
    import multiprocessing
    from datetime import datetime, timezone

    ledger = Ledger(tmp_path / "private")
    when = datetime.fromtimestamp(10, timezone.utc).isoformat()
    job = replace(A, deadline=when)
    handle = ledger.claim(plan(ledger.read(), [job], 10), [job], 10)
    assert ledger.begin(handle) and ledger.review(handle)
    browser = MockBrowserAdapter(job, handle, lambda: 10)
    check = PreSubmitCheck.evaluate(browser.observe(), job, handle, 10)
    approval = mock_approval(browser, check, 10)
    now = 10
    ran = []

    def checkpoint(stage):
        nonlocal now
        target = "intent" if change == "wait" else "verifying"
        if stage != target:
            return
        ran.append(stage)
        if change == "deadline":
            now = 11
        elif change != "valid":
            ctx = multiprocessing.get_context("spawn")
            worker = ctx.Process(target=interleave, args=(ledger.root, handle, change))
            worker.start()
            worker.join(timeout=15)
            assert worker.exitcode == 0

    result = execute(ledger, handle, browser, check, approval, lambda: now, checkpoint)
    assert ran and result == (change == "valid")
    assert browser.calls == int(change == "valid")
    assert (ledger.folder(handle) / "submit_intent.json").is_file()
    state = ledger.read()["attempts"][handle]["state"]
    assert state == ("confirmed" if change == "valid" else "unconfirmed")
    assert not plan(ledger.read(), [replace(job, deadline=None)], 900).choices


def test_recheck_at_consumption(tmp_path):
    from datetime import datetime, timezone

    ledger = Ledger(tmp_path / "private")
    job = replace(A, deadline=datetime.fromtimestamp(10, timezone.utc).isoformat())
    handle = ledger.claim(plan(ledger.read(), [job], 10), [job], 10)
    assert ledger.begin(handle) and ledger.review(handle)
    browser = MockBrowserAdapter(job, handle, lambda: 10)
    check = PreSubmitCheck.evaluate(browser.observe(), job, handle, 10)
    approval = mock_approval(browser, check, 10)
    after = []

    def checkpoint(point):
        if point == "verifying":
            after.extend([10, 11])

    def clock():
        return after.pop(0) if after else 10

    assert not execute(ledger, handle, browser, check, approval, clock, checkpoint)
    assert not browser.calls and not after
    assert ledger.read()["attempts"][handle]["state"] == "unconfirmed"


def test_cooldown_after_review(tmp_path):
    ledger, handle, browser, check, approval = ready(tmp_path)
    ledger.defer_until(A.key, 3600)
    assert not execute(ledger, handle, browser, check, approval, lambda: 10)
    assert not browser.calls


def test_final_drift(tmp_path):
    ledger, handle, browser, check, approval = ready(tmp_path)

    def drift(point):
        if point == "intent":
            browser.page = replace(browser.page, version=9)

    assert not execute(ledger, handle, browser, check, approval, lambda: 10, drift)
    assert browser.calls == 0
    assert ledger.read()["attempts"][handle]["state"] == "unconfirmed"


def test_absence_requires_review_and_new_attempt(tmp_path):
    ledger, handle, browser, check, approval = ready(tmp_path)
    browser.scenario = "disconnect"
    assert not execute(ledger, handle, browser, check, approval, lambda: 10)
    browser.scenario = "absent"
    from apply_harness.evidence import Observation
    from apply_harness.types import encode

    raw = strict_json(browser.read_receipt().raw)
    raw["kind"] = "record"
    proof = Observation.from_bytes(encode(raw))
    for owner, exited, pending in [(False, True, False), (True, False, False), (True, True, True)]:
        assert not ledger.close_absent(handle, proof, 11, owner=owner, exited=exited, in_flight=pending)
    assert not ledger.close_absent(handle, None, 11, owner=True, exited=True, in_flight=False)
    assert ledger.close_absent(handle, proof, 11, owner=True, exited=True, in_flight=False)
    assert not plan(ledger.read(), [A], 20).choices
    assert not ledger.request_new(handle, owner=False)
    assert ledger.request_new(handle, owner=True)
    assert not ledger.request_new(handle, owner=True)
    fresh = ledger.claim(plan(ledger.read(), [A], 20), [A], 20)
    assert fresh and fresh != handle
    assert ledger.read()["attempts"][handle]["state"] == "closed_absent"
    assert not execute(ledger, fresh, browser, check, approval, lambda: 20)


def test_late_verified_receipt(tmp_path):
    ledger, handle, browser, check, approval = ready(tmp_path)
    browser.scenario = "disconnect"
    assert not execute(ledger, handle, browser, check, approval, lambda: 10)
    browser.scenario = "confirmed"
    receipt = browser.read_receipt()
    assert ledger.record(handle, receipt, 20)
    after = ledger.read()
    assert not ledger.record(handle, receipt, 25) and after == ledger.read()
    assert after["attempts"][handle]["state"] == "confirmed"
    assert read_private(ledger.folder(handle), "proof-" + receipt.checksum) == receipt.raw


def test_orphan_no_row(tmp_path):
    ledger, handle, browser, check, approval = ready(tmp_path)
    empty = Ledger(tmp_path / "empty")
    assert execute(ledger, handle, browser, check, approval, lambda: 10)
    (ledger.root / "ledger.json").write_bytes((empty.root / "ledger.json").read_bytes())
    assert ledger.recover(20) == (handle,)
    assert not plan(ledger.read(), [A], 200000).choices


def test_orphan_intent(tmp_path):
    ledger, handle, browser, check, approval = ready(tmp_path)
    old = (ledger.root / "ledger.json").read_bytes()
    assert execute(ledger, handle, browser, check, approval, lambda: 10)
    (ledger.root / "ledger.json").write_bytes(old)
    resumed = Ledger(ledger.root)
    assert resumed.recover(20) == (handle,)
    assert resumed.read()["attempts"][handle]["state"] == "unconfirmed"
    assert not plan(resumed.read(), [A], 200000).choices
