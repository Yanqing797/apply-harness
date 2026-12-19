"""Last review, atomic intent publication, and a single process-local capability."""
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import os
import threading
from typing import Tuple

from .ledger import ensure, identity, read_private, write_private
from .types import Job, canonical, digest, encode


@dataclass(frozen=True)
class Snapshot:
    source: str
    unit: str
    title: str
    version: int
    fields: Tuple[Tuple[str, str], ...] = ()
    attachments: Tuple[str, ...] = ()
    action: str = "submit"
    visible: bool = True
    wall: str = ""

    @property
    def fingerprint(self):
        return digest(asdict(self))


@dataclass(frozen=True)
class PreSubmitCheck:
    verdict: str
    key: str
    attempt: str
    ref: str
    page: str
    action: str
    issued: int
    expires: int

    @classmethod
    def evaluate(cls, snapshot, job, attempt, now):
        verdict = "PASS"
        if (snapshot.wall or snapshot.source != canonical(job.url) or
                (snapshot.unit, snapshot.title) != (job.unit, job.title) or not job.detail):
            verdict = "BLOCK"
        elif (snapshot.action not in {"apply", "submit"} or snapshot.visible is not True
              or type(snapshot.version) is not int or snapshot.version < 1):
            verdict = "UNKNOWN"
        ref = digest([job.key, attempt, snapshot.fingerprint, verdict, now])
        return cls(verdict, job.key, attempt, ref, snapshot.fingerprint, digest(snapshot.action),
                   now, now + 60)


@dataclass(frozen=True)
class Approval:
    attempt: str
    ref: str
    accepted: bool
    at: int
    issuer: object = field(repr=False)


@dataclass(frozen=True)
class ActionResult:
    acted: bool


_SEAL = object()


class OneUseGrant:
    """Even a stale page consumes the attempt. Grants cannot be reconstructed from disk."""
    def __init__(self, seal, browser, check, clock, ledger, version):
        if seal is not _SEAL:
            raise PermissionError()
        self._lock = threading.Lock()
        self._used = False
        self._browser = browser
        self._check = check
        self._clock = clock
        self._pid = os.getpid()
        self._ledger = ledger
        self._version = version

    def __copy__(self):
        raise TypeError()

    def __reduce__(self):
        raise TypeError()

    def consume(self, browser):
        with self._lock:
            if self._used or os.getpid() != self._pid:
                return False
            # Read the page before taking the writer lock. The following decision
            # orders the start of this action against record() and defer_until().
            check = self._check
            if (browser is not self._browser or browser.attempt != check.attempt
                    or not check.issued <= self._clock() <= check.expires
                    or browser.observe().fingerprint != check.page):
                self._used = True
                return False
            with self._ledger.locked() as current:
                allowed = self._ledger.allow_action(current, self._version, check, self._clock())
                self._used = True
                return allowed


def authorized(browser, job, handle, check, approval, now):
    from .adapters.mock import MockBrowserAdapter, valid_approval

    if (type(browser) is not MockBrowserAdapter or type(check) is not PreSubmitCheck
            or type(approval) is not Approval or not valid_approval(browser, approval)
            or not approval.accepted or check.verdict != "PASS" or approval.ref != check.ref
            or approval.at < check.issued or not approval.at <= now <= check.expires
            or approval.attempt != handle or browser.attempt != handle):
        return False
    return check == PreSubmitCheck.evaluate(browser.observe(), job, handle, check.issued)


def execute(ledger, handle, browser, check, approval, clock, checkpoint=lambda _: None):
    """Mock is the only audited factory. Keep all browser calls outside the ledger lock."""
    with ledger.executor():
        state = ledger.read()
        row = state["attempts"][handle]
        job = Job(**row["job"])
        if row["state"] != "review":
            return False
        if not authorized(browser, job, handle, check, approval, clock()):
            from .adapters.mock import MockBrowserAdapter

            if type(browser) is MockBrowserAdapter and browser.observe().wall in {"captcha", "login", "challenge"}:
                ledger.park(handle, browser.observe().wall, browser.allowed)
            else:
                ledger.revise(handle)
            return False
        now = clock()
        intent = dict(schema=1, attempt=handle, job=row["job"], key=job.key,
                      source=canonical(job.url), check=check.ref, action=check.action,
                      check_digest=digest(asdict(check)), at=now, **identity(job, row),
                      utc=datetime.fromtimestamp(now, timezone.utc).isoformat())
        with ledger.locked() as current:
            if not ledger.arm(current, state["version"], handle, check, approval, now):
                return False
            checkpoint("armed")
            folder = ledger.folder(handle, create=True)
            write_private(folder, "submit_intent.json", encode(intent))
            ensure(read_private(folder, "submit_intent.json") == encode(intent))
            armed_version = current["version"]
        checkpoint("intent")
        version = ledger.mark_verifying(handle, clock(), armed_version)
        if version is None:
            return False
        grant = OneUseGrant(_SEAL, browser, check, clock, ledger, version)
        checkpoint("verifying")
        ensure(read_private(folder, "submit_intent.json") == encode(intent))
        try:
            result = browser.port.submit_once(grant)
            checkpoint("action")
            proof = browser.read_receipt() if result.acted else None
        except Exception:
            proof = None
        checkpoint("before_record")
        confirmed = ledger.record(handle, proof, clock())
        checkpoint("recorded")
        return confirmed
