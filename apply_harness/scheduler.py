"""One local attempt per tick. Only the mock browser factory is registered."""
from .adapters.mock import MemoryNotifier, MockBrowserAdapter, MockModelRunner, mock_approval
from .adapters.notifier import SafeEvent
from .intent import PreSubmitCheck, execute
from .ledger import UnsafeStore
from .policy import plan
from .prompt_builder import build, resolve
from .types import Job


class Scheduler:
    def __init__(self, ledger, clock, *, scenarios=None, profile=None, runner=None, notifier=None):
        self.ledger, self.clock = ledger, clock
        self.scenarios = dict(scenarios or {})
        self.profile = profile if profile is not None else {"name": "Alex Example"}
        self.runner = runner if runner is not None else MockModelRunner()
        self.notifier = notifier if notifier is not None else MemoryNotifier()
        self.delivery = "unknown"
        self.calls = 0

    def notify(self, kind):
        try:
            result = self.notifier.emit(SafeEvent(kind))
            self.delivery = result if result in ("delivered", "failed") else "unknown"
        except Exception:
            self.delivery = "failed"

    def tick(self, jobs):
        jobs = tuple(jobs)
        try:
            try:
                recovered = self.ledger.recover(self.clock())
            except BlockingIOError:
                return None
            for _ in recovered:
                self.notify("unconfirmed")
            for _ in range(3):
                queued = plan(self.ledger.read(), jobs, self.clock())
                if not queued.choices:
                    return None
                handle = self.ledger.claim(queued, jobs, self.clock())
                if handle:
                    break
            else:
                return None
            if not self.ledger.begin(handle):
                return None
            job = Job(**self.ledger.read()["attempts"][handle]["job"])
            browser = MockBrowserAdapter(job, handle, self.clock, self.scenarios.get(job.key, "confirmed"))
            try:
                self._run(handle, job, browser)
            finally:
                self.calls += browser.calls
            state = self.ledger.read()["attempts"][handle]["state"]
            if state in {"confirmed", "unconfirmed", "stalled", "handoff", "prior"}:
                self.notify(state)
            return handle
        except (OSError, UnsafeStore):
            self.notify("storage")
            raise

    def _run(self, handle, job, browser):
        page = browser.observe()
        if page.wall:
            self.ledger.park(handle, page.wall, browser.allowed)
            return
        try:
            proposal = self.runner.propose(*build(job, browser.allowed))
            patch = resolve(proposal, browser.allowed, self.profile)
            page = browser.fill(patch)
        except (ValueError, TypeError, KeyError):
            self.ledger.stall(handle)
            return
        except (TimeoutError, ConnectionError):
            self.ledger.fail(handle, self.clock(), collection=True)
            return
        if page.wall:
            self.ledger.park(handle, page.wall, browser.allowed)
            return
        if self.ledger.review(handle):
            check = PreSubmitCheck.evaluate(page, job, handle, self.clock())
            approval = mock_approval(browser, check, self.clock())
            execute(self.ledger, handle, browser, check, approval, self.clock)
