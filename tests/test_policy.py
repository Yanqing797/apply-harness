from dataclasses import asdict, replace
from datetime import datetime, timezone

import pytest

from apply_harness.policy import plan
from apply_harness.types import Job, load_jobs, parse_deadline

NOW = 10000
BASE = "https://jobs.example.com/positions/demo-a"
A = Job("Example A", "Role A", BASE, batch="one", scope="unit", quota=1)
B = replace(A, url=BASE[:-1] + "b", title="Role B")


def snapshot(*jobs):
    return {"version": 0, "attempts": {
        str(i): {"job": asdict(job), "state": "confirmed", "at": 0}
        for i, job in enumerate(jobs)}, "cooldowns": {}}


def test_encoded_identity_and_listing():
    alias = replace(A, url=BASE[:-1] + "%61")
    assert alias.key == A.key
    assert not plan(snapshot(), [replace(A, url=BASE.rsplit("/", 1)[0] + "/list")], NOW).choices
    with pytest.raises(ValueError):
        replace(A, url=BASE + "#redirect=" + BASE)


def test_canonical_url():
    other = BASE.replace("jobs.", "JOBS.").replace(".com", ".com:443")
    assert replace(A, url=other + "?utm_source=x").key == A.key
    for suffix in ("#one", "?role=one", "/More"):
        assert replace(A, url=BASE + suffix).key != A.key
    assert replace(A, url=BASE.upper()).key != A.key


def test_identity_and_conflict():
    first = replace(A, tenant="a", posting_id="1")
    same = replace(B, tenant="a", posting_id="1", batch="")
    other = replace(same, tenant="b")
    assert not plan(snapshot(first), [same], NOW).choices
    assert plan(snapshot(first), [other], NOW).choices == (other,)
    assert plan(snapshot(replace(first, tenant="")), [same], NOW).choices == (same,)
    assert not plan(snapshot(), [first, replace(first, posting_id="2")], NOW).choices
    assert not plan(snapshot(), [replace(A, url=BASE.rsplit("/", 1)[0])], NOW).choices


@pytest.mark.parametrize("change", [
    {"batch": ""}, {"batch": "two"}, {"scope": ""}, {"quota": None},
    {"unit": "Example AA"}, {"scope": "group", "group": "team"},
])
def test_no_inferred_quota(change):
    candidate = replace(B, **change)
    assert plan(snapshot(A), [candidate], NOW).choices == (candidate,)


def test_explicit_group_and_standby():
    full = replace(A, scope="group", group="team")
    same = replace(B, unit="Example B", scope="group", group="team")
    assert not plan(snapshot(full), [same], NOW).choices
    pending = snapshot(A)
    pending["attempts"]["0"]["state"] = "unconfirmed"
    assert not plan(pending, [B], NOW).choices
    assert plan(snapshot(A, A), [replace(B, quota=2)], NOW).choices == ()
    standby = replace(B, batch="two", priority=3)
    third = replace(B, url=BASE[:-1] + "c", unit="Example C", priority=5)
    assert plan(snapshot(A), [A, standby, third], NOW).choices == (third, standby)


def test_unique_quota_occupancy():
    first, second = replace(A, quota=2), replace(B, quota=2)
    assert plan(snapshot(first, first), [second], NOW).choices == (second,)
    assert not plan(snapshot(), [first, replace(first, tenant="a"), replace(first, tenant="b")],
                    NOW).choices


def test_equivalent_keys_share_longest_wait():
    first = replace(A, tenant="one", posting_id="p")
    second = replace(B, tenant="one", posting_id="p")
    state = snapshot()
    state["cooldowns"] = {first.key: 500, second.key: 400, first.tenant_key: 300}
    queued = plan(state, [first, second], 11)
    assert not queued.choices and queued.resume_at == 500
    assert plan(state, [first, second], 500).choices
    separate = replace(second, tenant="two", url=B.url + "x")
    unrelated = replace(separate, tenant="", posting_id="")
    assert plan(state, [first, separate], 11).choices == (separate,)
    assert plan(state, [first, unrelated], 11).choices == (unrelated,)


def test_targeted_wait():
    first = replace(A, tenant="alpha")
    state = snapshot()
    state["cooldowns"][first.tenant_key] = NOW + 4
    proposal = plan(state, [first, B], NOW)
    assert proposal.choices == (B,) and proposal.resume_at == NOW + 4
    assert plan(state, [first], NOW + 4).choices == (first,)


@pytest.mark.parametrize("url", [
    "http:" + BASE[6:], BASE.replace("jobs", "a@jobs"), BASE + "\n",
    BASE + "/../", BASE.replace(".com", ".com.invalid"), BASE + "%00",
    BASE + "?next=x", BASE + "\\", BASE + "%zz", BASE.replace(".com", ".com:8"),
])
def test_ambiguous_url(url):
    with pytest.raises(ValueError):
        replace(A, url=url)


def test_row_isolation():
    raw = '{"jobs":[{},{"title":"r","unit":"u","url":"' + BASE + '"}]}'
    jobs, rejected = load_jobs(raw)
    assert rejected == (1,) and len(jobs) == 1
    for text in ('{"jobs":[],"jobs":[]}', "{}", "[]", '{"jobs":[NaN]}', "x"):
        with pytest.raises(ValueError):
            load_jobs(text)
    for fields in ({"quota": True}, {"priority": -2}, {"scope": "x"},
                   {"batch": "x" * 300}, {"deadline": "soon"}, {"deadline": 2}):
        with pytest.raises(ValueError):
            replace(A, **fields)


def test_day_requires_zone():
    day = datetime.fromtimestamp(0, timezone.utc).date().isoformat()
    with pytest.raises(ValueError):
        parse_deadline(day)
    assert parse_deadline(day, "UTC") == 86399
    assert parse_deadline(day + "T00:01:00Z") == 60
    with pytest.raises(ValueError):
        parse_deadline(day + "T00:00:00")
    assert not plan(snapshot(), [replace(A, deadline=day, zone="UTC")], 86400).choices
