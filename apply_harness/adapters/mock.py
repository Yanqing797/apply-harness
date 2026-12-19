"""In-memory fixtures. Neither page fields nor model output choose a scenario."""
from dataclasses import replace

from ..evidence import Observation
from ..intent import ActionResult, Approval, OneUseGrant, Snapshot
from ..types import canonical, clean, digest, encode, strict_json
from .browser import SafePatch
from .notifier import SafeEvent


class MockModelRunner:
    def propose(self, prefix, context):
        if "full_name" not in strict_json(context)["fields"]:
            return {}
        return {"field": "full_name", "source": "profile.name"}


class MemoryNotifier:
    def __init__(self, status="delivered"):
        self.events = []
        self.status = status

    def emit(self, event):
        if type(event) is not SafeEvent:
            raise ValueError("invalid event")
        self.events.append(event)
        return self.status


class _MockPort:
    def __init__(self, browser):
        self.browser = browser

    def submit_once(self, grant):
        browser = self.browser
        if type(grant) is not OneUseGrant or not grant.consume(browser):
            return ActionResult(False)
        browser.calls += 1
        browser.last_grant = grant
        if browser.scenario == "disconnect":
            raise ConnectionError()
        if browser.scenario == "late_wall":
            browser.page = replace(browser.page, wall="login")
        return ActionResult(True)


class MockBrowserAdapter:
    allowed = ("full_name",)

    def __init__(self, job, attempt, clock, scenario="confirmed", action="submit"):
        self.job = job
        self.attempt = attempt
        self.clock = clock
        self.scenario = scenario
        self.calls = 0
        self.port = _MockPort(self)
        self._issuer = object()
        self.page = Snapshot(canonical(job.url), job.unit, job.title, 1, action=action,
                             wall=scenario if scenario in {"login", "captcha", "challenge"} else "")

    def observe(self):
        return self.page

    def fill(self, patch):
        if (type(patch) is not SafePatch or patch.field not in self.allowed
                or not clean(patch.value) or not patch.value or len(patch.value) > 128
                or self.page.wall or self.calls):
            raise ValueError("unsafe patch")
        self.page = replace(self.page, version=self.page.version + 1,
                            fields=((patch.field, patch.value),))
        return self.page

    def read_receipt(self):
        if not self.calls or self.page.wall or self.scenario == "disconnect":
            return None
        return Observation.from_bytes(encode({
            "source": self.page.source, "kind": "receipt", "key": self.job.key,
            "attempt": self.attempt, "observed_at": self.clock(), "action": digest(self.page.action),
            "status": "submitted" if self.scenario == "confirmed" else self.scenario,
        }))


def mock_approval(browser, check, now):
    if type(browser) is not MockBrowserAdapter or check.page != browser.observe().fingerprint:
        return None
    return Approval(browser.attempt, check.ref, True, now, browser._issuer)


def valid_approval(browser, approval):
    return browser._issuer is approval.issuer
