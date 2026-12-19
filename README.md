# Apply Harness

[中文说明](README_ZH.md) · [Architecture](docs/ARCHITECTURE.md) · [Responsible use](docs/ETHICS_AND_COMPLIANCE.md)

An offline example of personal form assistance with a human decision before each submission.
Run from source with Python 3.9 or 3.14 on a local POSIX file system. The demo uses the
standard library and fictional pages. It needs no account, network, browser, or model.

## Try three cases

From the extracted source directory, preview the plan and then run the simulation.

~~~sh
python -B -m apply_harness demo --dry-run
python -B -m apply_harness demo
~~~

~~~text
mode=mock planned=3 dry_run=1
~~~

~~~text
mode=mock confirmed=1 handoff=1 unconfirmed=1
mock_submit_calls=2 replay_submit_calls=0 external_calls=0
~~~

The preview has no side effects. The simulation uses a private temporary ledger and a
mock-only approval. One page returns a receipt. Another asks for login before submission.
The last one disconnects after the action. The harness reopens the same ledger, tries the
queue again and makes zero repeat calls. Temporary data is removed on normal exit.

A missing receipt leaves an unresolved lock. Check history in read-only mode. Only a
verified receipt can count as success. No local protocol can guarantee exactly-once
delivery by another service.

~~~mermaid
flowchart LR
    Jobs --> Policy --> Scheduler
    Scheduler <--> Ledger
    Scheduler --> Runner --> Proposal
    Proposal --> FieldGuard --> Browser
    Browser --> Review --> Human --> Intent
    Intent --> SubmitPort --> Evidence --> Ledger
    Browser -->|wall before intent| Handoff
    Ledger --> SafeEvent --> Notifier
~~~

## Extend locally

1. Implement `ModelRunner.propose` for approved field references only.
2. Implement `observe`, `fill` and `read_receipt` as separate, least-privileged capabilities.
3. Run the contract and crash tests, then review a fixed factory and its origin policy.
   Review the submission port and trusted human interface separately.

Version 0.1.0 has no live factory or unattended mode. Only the mock can use the simulated
approval. The browser and model integration stubs return `unsupported`. Keep runtime data
outside the source. Stop when permission is unclear or any challenge appears. Commercial
proxy submissions, spam, and attempts to circumvent site rules are prohibited uses.
See [testing and release checks](CONTRIBUTING.md) and [private reporting](SECURITY.md).
