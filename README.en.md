<h1 align="center">Apply Harness · Reliable Human-in-the-Loop Application Framework</h1>
<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong></p>
<p align="center">
  <img src="docs/assets/python.svg" alt="Python 3.9+">
  <a href="scripts/privacy_audit.py"><img src="docs/assets/privacy.svg" alt="Zero-PII Verified"></a>
  <a href="LICENSE"><img src="docs/assets/license.svg" alt="MIT License"></a>
  <br>
  Zero-PII covers automated checks on public source files only. See the <a href="scripts/privacy_audit.py">privacy audit script</a>.
</p>

![Forms change. Verify the receipt and keep the decision with the applicant.](docs/assets/hero-banner.svg)

What breaks when a careers portal reorders fields? If the network drops right after clicking submit, is it ever safe to retry?

Apply Harness separates volatile UI adaptation from irreversible submission safety: **models may suggest field mappings, while job identity, concurrency limits, per-job approval, and receipt verification remain under deterministic local code.** Version 0.1 is a zero-dependency offline simulation framework that verifies policy, ledger, intent publication, and receipt validation without connecting to live sites.

**[Open the 4-Failure Offline Interactive Sandbox (ZH)](docs/showcase/index.html)** · [Architecture & State Machine](docs/ARCHITECTURE.md) · [Ethics & Compliance](docs/ETHICS_AND_COMPLIANCE.md) · [Contributing & Release Audit](CONTRIBUTING.md)

> Open `docs/showcase/index.html` locally in any modern browser to explore the zero-external-dependency interactive sandbox and redacted run ledger; viewing the link inside a code host displays its source.

---

## 1. Product Boundaries & Human-in-the-Loop Design (Product Lens)

Unattended "auto-apply" bots fail applicants in three high-cost ways: duplicate submissions across mirrored links that consume unit quotas, silent mis-fills after form changes, and anti-abuse lockouts from brute-forcing logins or sliders. Apply Harness enforces a **strict at both ends, flexible in the middle** human-in-the-loop boundary:

| Portal Failure Mode | Risk with Rigid Scripts | Apply Harness Behavior | Applicant Safeguard |
| --- | --- | --- | --- |
| **Duplicate entry / aliased URL** | Submits twice and burns limited unit slots | Canonicalizes origins and builds an alias graph; conflicts downgrade to preview-only (`preview` / `locked`) | Zero duplicate quota loss |
| **Form drift / new required control** | Writes values into wrong boxes and submits | Runner proposes approved local references only; unknown controls halt in `stalled` for human review | Blocks mis-filled submissions |
| **Login wall or slider before submit** | Retry loops, lost progress, or account blocks | Saves approved field keys into a minimal draft, transitions to `handoff`, and pauses; never bypasses challenges | Compliant handoff, zero evasion |
| **Disconnect right after submit** | Retries on timeout and double-submits | Persists an immutable intent before acting; retains an `unconfirmed` read-only hold until a matching receipt arrives | Zero retry double-submits |

### Why Per-Job Approval and Concurrency = 1?

- **Explicit authority boundary**: The model acts strictly as a field-mapping advisor with no access to the submission port and no ability to mint approval.
- **Timing governs recoverability**: Challenges before an action yield a resumable draft; anything after a potential action switches permanently to read-only receipt verification.

---

## 2. Auditability, Isolation & Governance Guarantees (Enterprise & Regulated Tech Lens)

Designed for environments that demand verifiable least-privilege isolation, deterministic persistence, and auditable releases:

| Governance Control | Implemented Mechanism | Code & Verification Entry |
| --- | --- | --- |
| **Least Privilege & Separation of Duties** | Fixed UTF-8 schema prefix + allowed field keys only (zero raw profile, attachments, or session state sent to the runner); `OneUseGrant` is strictly in-memory, PID-bound, uncopyable, unpicklable, and single-use | [prompt_builder.py](apply_harness/prompt_builder.py) · [intent.py](apply_harness/intent.py) |
| **Atomic Local Ledger & Crash Recovery** | Single-writer advisory POSIX locks, enforced `0700` dir / `0600` file modes, temp-file `fsync` + atomic rename, daily ceilings & cooldowns; immutable `submit_intent.json` published before acting and recovered on startup | [ledger.py](apply_harness/ledger.py) · [policy.py](apply_harness/policy.py) |
| **Seven-Field Receipt Verification** | Accepts only observations read across the trusted boundary, verifying origin, kind, status, job key, attempt, action digest, a 900-second window, and raw-byte SHA-256; missing proof never implies absence | [evidence.py](apply_harness/evidence.py) |
| **Zero-Dependency & Zero-PII Release Gate** | Runtime uses Python 3.9+ standard library exclusively; reproducible USTAR archive validation and automated privacy scanning run across Python 3.9, 3.11, and 3.14 under `umask 022` and `077` | [privacy_audit.py](scripts/privacy_audit.py) · [ci.yml](.github/workflows/ci.yml) |

---

## 3. Architecture & Core Engineering Invariants (Senior Systems Lens)

### Check Identity First, Verify Evidence Last

![Policy checks origin and ledger. The executor fills fields before a separate review, approval and evidence step.](docs/assets/architecture.svg)

- **Pure planning outside the lock, double-checked commit inside**: [policy.py](apply_harness/policy.py) computes candidate order and an input digest without holding the writer lock; [ledger.py](apply_harness/ledger.py) re-validates version, digest, and eligibility under lock before committing reservations and counters together.
- **Page-fingerprint invalidation**: `PreSubmitCheck` in [intent.py](apply_harness/intent.py) binds the reviewed snapshot digest, job identity, and action. Any edit or navigation invalidates approval before execution.

### Timing Determines Whether Work Can Resume

![Hand off before the action. Verify read-only afterward.](docs/assets/lifecycle-state.svg)

- Full 14-state lifecycle transitions and rollback rules are documented in [ARCHITECTURE.md](docs/ARCHITECTURE.md).
- Local locking reliably prevents repeat attempts, though it cannot substitute for remote exactly-once semantics; post-action uncertainty therefore stays locked until read-only verification resolves it.

### Decoupled Model, Browser & Submission Boundaries

![Separate permissions for field proposals, browser operations, visual review and submission.](docs/assets/adapter-matrix.svg)

| Module | Responsibility | Key Invariant |
| --- | --- | --- |
| [types.py](apply_harness/types.py) | Strict input validation, URL canonicalization, strict JSON parsing | Rejects duplicate keys, floats/NaN, unapproved origins, and redirect query keys |
| [policy.py](apply_harness/policy.py) | Alias-graph identity resolution, quota tracking, cooldowns, pure planner | Identity conflicts stay preview-only; no urgent bypass flag |
| [ledger.py](apply_harness/ledger.py) | Private POSIX directory checks, locking, atomic writes, orphan recovery | Refuses unsafe modes, unknown schemas, and checksum mismatches |
| [intent.py](apply_harness/intent.py) | Pre-submit check, immutable intent publication, one-use memory grant | Disk grants no authority; mock approval cannot authorize a live browser |
| [evidence.py](apply_harness/evidence.py) | Independent receipt & reviewed external absence verification | Separates raw bytes from digest; enforces the 900-second window |
| [scheduler.py](apply_harness/scheduler.py) | Single-attempt tick orchestration and safe enum notifications | Registers only the audited mock factory; live stubs return `unsupported` |

---

## 4. Three-Minute Offline Quickstart

Run from the source root with Python 3.9+ on a local POSIX filesystem supporting advisory locks (standard library only; no account, browser, model, or network required):

~~~sh
python3 -B -m apply_harness demo --dry-run
python3 -B -m apply_harness demo
~~~

~~~text
mode=mock planned=3 dry_run=1
mode=mock confirmed=1 handoff=1 unconfirmed=1
mock_submit_calls=2 replay_submit_calls=0 external_calls=0
~~~

The first command previews the plan without writing. The second runs three benchmark positions against a temporary ledger: A completes with a verified receipt (`confirmed`), B pauses at a pre-submit login wall (`handoff`), and C disconnects after acting (`unconfirmed`). Reopening and replaying the ledger yields `0` additional submits.

Export redacted run outcomes and drop the file onto the [offline interactive sandbox](docs/showcase/index.html) (2 MiB limit, parsed strictly in browser memory):

~~~sh
run_dir="$(mktemp -d)" &&
  python3 -B -m apply_harness demo --json > "$run_dir/run.json" &&
  printf '%s\n' "$run_dir/run.json"
~~~

Custom redacted logs must match [the run schema](docs/showcase/run.schema.json) (up to 5000 rows; required `id` and `state`, optional synthetic `platform`; an empty array clears the table, while malformed rows or extra fields reject the entire file). Never import a raw ledger.

---

## 5. Extending Queue, Adapters & Runners

**1. Customize queue inputs.** Keep the [three-job fixture](config/jobs.example.json) intact and manipulate an in-memory copy (this example removes the last job, boosts the first priority, then restores the last job, printing `2` and `3`):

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

**2. Validate portal behavior on synthetic pages.** Alongside [browser.py](apply_harness/adapters/browser.py) and [mock.py](apply_harness/adapters/mock.py), test label aliases, changing controls, and handoff points against synthetic fixtures. Reject unknown origins, halt on unfamiliar controls, and never allow configuration to execute code.

**3. Plug in a field-proposal runner.** Implement `ModelRunner.propose` on [ModelRunner](apply_harness/adapters/runner.py) using the fixed prefix and minimal context for a local model or compatible API. Return only `field` and `source` for [local validation](apply_harness/prompt_builder.py), then inject the runner into [Scheduler](apply_harness/scheduler.py) for synthetic tests. Live integration stubs ([playwright_cdp.py](apply_harness/adapters/playwright_cdp.py), [generic_cli.py](apply_harness/adapters/generic_cli.py)) remain disabled and return `unsupported` in v0.1.

---

## 6. Responsible Use & Privacy Boundaries

Use truthful data for your own applications, review each position individually, and respect site Terms of Service, access rules, and rate limits. **Never bypass CAPTCHAs, sliders, login walls, or anti-abuse controls.** Commercial proxy applications, bulk spam, and unattended submissions are explicitly out of scope, and mock approvals cannot authorize live actions.

Zero-PII Verified means this public source snapshot and its fictional fixtures passed the repository's automated scanner; human review remains essential. Keep personal profiles, original receipts, and credentials outside the checkout. See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) for testing, release-snapshot auditing, and security reporting.
