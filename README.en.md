<h1 align="center">Apply Harness · A framework for campus applications</h1>
<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong></p>
<p align="center">
  <img src="docs/assets/python.svg" alt="Python 3.9+">
  <a href="scripts/privacy_audit.py"><img src="docs/assets/privacy.svg" alt="Zero-PII Verified"></a>
  <a href="LICENSE"><img src="docs/assets/license.svg" alt="MIT License"></a>
  <br>
  Zero-PII covers automated checks on public files only. See the <a href="scripts/privacy_audit.py">audit script</a>.
</p>

![Forms change. Verify the receipt and keep the decision with the applicant.](docs/assets/hero-banner.svg)

What happens when a careers portal moves a field? If the connection drops just after submission, is it safe to try again?

**Let the model suggest field mappings. Keep job identity, approval and evidence under program control.** Version 0.1 simulates three outcomes locally. It cannot apply to a live site.

**[Interactive demo in Chinese](docs/showcase/index.html)** · [Architecture](docs/ARCHITECTURE.md) · [Responsible use](docs/ETHICS_AND_COMPLIANCE.md)
Open the HTML file locally. GitHub displays its source.

## Strict at both ends, flexible in the middle

| Portal change | Risk with a fixed script | Harness behavior |
| --- | --- | --- |
| Another link to the same opening | A second application | Check origin, aliases and ledger. Preview conflicts only. |
| A new or reordered field | A value in the wrong box | Allow approved references only. Stop on unknown mappings. |
| A login or slider before submission | A loop or lost progress | Try to save field identifiers, pause for the owner and recheck before resuming. |
| A disconnect after the action | A retry on timeout | Keep a hold. Verify read-only until a matching receipt arrives. |

### Check identity first and evidence last

![Policy checks origin and ledger. The executor fills fields before a separate review, approval and evidence step.](docs/assets/architecture.svg)

The model has no access to the submission port. Page changes invalidate review. The mock checks visibility and a content digest. Visual review of a live page would require a separate integration.

### Timing determines whether work can resume

![Hand off before the action. Verify read-only afterward.](docs/assets/lifecycle-state.svg)

Drafts retain only approved field identifiers. A failed save is recorded explicitly. Local locking prevents repeat attempts but cannot guarantee exactly-once delivery by a remote service.

### Replace the model and browser independently

![Separate permissions for field proposals, browser operations, visual review and submission.](docs/assets/adapter-matrix.svg)

## Run the mock in three minutes

From the source root, use Python 3.9+ on a local POSIX filesystem with file locking. The standard library is enough. No account, browser, network or model is required.

~~~sh
python3 -B -m apply_harness demo --dry-run
python3 -B -m apply_harness demo
~~~

~~~text
mode=mock planned=3 dry_run=1
mode=mock confirmed=1 handoff=1 unconfirmed=1
mock_submit_calls=2 replay_submit_calls=0 external_calls=0
~~~

The first command previews the plan without writing. The second creates a temporary ledger. A gets a verified receipt, B stops at login and C disconnects after the action. Reopening the ledger and replaying the queue causes zero new submissions. Normal exit removes temporary data.

~~~sh
run_dir="$(mktemp -d)" &&
  python3 -B -m apply_harness demo --json > "$run_dir/run.json" &&
  printf '%s\n' "$run_dir/run.json"
~~~

The command prints the path to a file in a new temporary directory. Drop it on the demo page. The file size limit is 2 MiB. The export contains only fictional IDs and states. For a custom [run log](docs/showcase/run.schema.json), supply one outcome per row with an optional synthetic platform label. An empty array clears the dashboard. Malformed rows or extra fields reject the entire file. Never import a raw ledger.

## Extend the example

**Change the queue.** Preserve the [three-job fixture](config/jobs.example.json). This in-memory example removes the last job, raises the priority of the first, then restores the last job. The planner prints 2 and 3.

~~~python
import json
from pathlib import Path
from apply_harness.types import load_jobs
from apply_harness.policy import plan

data = json.loads(Path("config/jobs.example.json").read_bytes())
last = data["jobs"].pop()
data["jobs"][0]["priority"] = 10
for batch in (data["jobs"], data["jobs"] + [last]):
    jobs, rejected = load_jobs(json.dumps({"jobs": batch}))
    assert not rejected
    print(len(plan(dict(version=0, attempts={}, cooldowns={}), jobs, 1).choices))
~~~

**Capture platform behavior.** Test label aliases, changing controls and handoff points on synthetic pages alongside the [browser adapter](apply_harness/adapters/browser.py). Map reviewed aliases to allowed fields. Reject unknown origins and stop at unfamiliar controls. Configuration must never load executable code.

**Bring a model.** Implement the [ModelRunner](apply_harness/adapters/runner.py) method `propose` with a fixed prefix and minimal context for a local model or an OpenAI-compatible service. Return only `field` and `source`. The [local validator](apply_harness/prompt_builder.py) resolves references. Inject a `runner` into [Scheduler](apply_harness/scheduler.py) for synthetic tests. A multimodal reviewer may flag discrepancies but cannot approve an action. The live integration stubs return `unsupported`.

## Responsible use and privacy

Use truthful data for your own applications. Review each job and respect site terms, access limits and rate limits. **Never bypass CAPTCHAs, sliders, login or anti-abuse controls.** Stop if permission is unclear. Commercial proxy applications, spam and unattended submissions are out of scope. Mock approval cannot authorize a live action.

Zero-PII Verified means the public source passed this version of the repository scanner. All fixtures are fictional. Human review remains necessary. Keep profiles, original receipts and credentials outside the checkout. See [contribution and release checks](CONTRIBUTING.md) and [security reporting](SECURITY.md).
