from dataclasses import replace

import pytest

from apply_harness.evidence import Observation, verify
from apply_harness.types import Job, canonical, digest, encode

A = Job("Example A", "Role A", "https://jobs.example.com/positions/demo-a")
INTENT = dict(key=A.key, source=canonical(A.url), attempt="once", check="ref",
              at=100, action=digest("apply"))
CHECK = dict(key=A.key, attempt="once", ref="ref", action=digest("apply"), verdict="PASS")


def receipt(**extra):
    raw = dict(status="submitted", key=A.key, attempt="once", observed_at=105,
               source=canonical(A.url), kind="receipt", action=INTENT["action"])
    raw.update(extra)
    return Observation.from_bytes(encode(raw))


@pytest.mark.parametrize("change", [
    {"status": value} for value in ("not submitted", "duplicate", "draft", "processing",
                                    "success", "prior", "submitted later", 0)
] + [{"key": "other"}, {"attempt": "later"}, {"source": "elsewhere"}, {"action": "other"},
     {"observed_at": 99}, {"observed_at": 115}, {"kind": "model"}, {"kind": "instructions"}])
def test_refuse_claims(change):
    assert not verify(receipt(**change), INTENT, CHECK, 110)


def test_time_and_proof():
    obs = receipt()
    assert verify(obs, INTENT, CHECK, 110)
    assert verify(receipt(kind="record"), INTENT, CHECK, 110)
    assert not verify(receipt(observed_at=5000), INTENT, CHECK, 5000)
    assert not verify(replace(obs, raw=b"changed"), INTENT, CHECK, 110)
    assert not verify(obs, INTENT, dict(CHECK, ref="other"), 110)
    assert not verify(obs, INTENT, dict(CHECK, verdict="UNKNOWN"), 110)
    assert not verify({"status": "submitted"}, INTENT, CHECK, 110)
