from dataclasses import replace
import json

import pytest

from apply_harness.adapters.browser import SafePatch
from apply_harness.adapters.generic_cli import GenericCLI
from apply_harness.adapters.mock import MockBrowserAdapter, MockModelRunner, MemoryNotifier
from apply_harness.adapters.notifier import SafeEvent
from apply_harness.adapters.playwright_cdp import PlaywrightCDP
from apply_harness.intent import PreSubmitCheck
from apply_harness.prompt_builder import build, resolve
from apply_harness.types import Job

A = Job("Example A", "Example Role A", "https://jobs.example.com/positions/demo-a")


def test_no_live_adapters():
    assert GenericCLI().propose(b"", b"") == "unsupported"
    browser = PlaywrightCDP()
    assert browser.observe() == browser.fill(None) == browser.read_receipt() == "unsupported"
    assert not hasattr(browser, "submit_once")


def test_local_resolution():
    browser = MockBrowserAdapter(A, "a", lambda: 1)
    fields = browser.allowed
    prefix, context = build(A, fields)
    proposal = MockModelRunner().propose(prefix, context)
    patch = resolve(proposal, fields, {"name": "Alex Example"})
    assert browser.fill(patch).fields == (("full_name", "Alex Example"),)
    assert b"Alex" not in prefix + context
    assert "name" not in json.loads(context) and not hasattr(browser, "submit_once")
    assert browser.calls == 0


@pytest.mark.parametrize("field,value", [
    ("click", "x"), ("full_name", "x\n"), ("email", "x"), ("unknown", "x"),
])
def test_bad_patch(field, value):
    browser = MockBrowserAdapter(A, "a", lambda: 1)
    initial = browser.observe()
    with pytest.raises(ValueError):
        browser.fill(SafePatch(field, value))
    assert initial == browser.observe() and not browser.calls


def test_unsafe_snapshots():
    browser = MockBrowserAdapter(A, "a", lambda: 1)
    for changes in (dict(visible=False), dict(action="key"), dict(wall="captcha"),
                    dict(source="x"), dict(unit="x"), dict(title="x")):
        snap = replace(browser.observe(), **changes)
        assert PreSubmitCheck.evaluate(snap, A, "a", 1).verdict in {"BLOCK", "UNKNOWN"}


def test_redacted_event():
    sink = MemoryNotifier()
    with pytest.raises(ValueError):
        sink.emit(SafeEvent("untrusted text"))
    assert sink.emit(SafeEvent("handoff")) == "delivered"
    assert sink.events == [SafeEvent("handoff")]
