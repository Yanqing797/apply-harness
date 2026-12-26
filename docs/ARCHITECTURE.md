# Architecture

## Agent-First field mapping

Labels, order and layout can change. The agent proposes a mapping from approved labels to
local references. Rules enforce identity, capabilities, and proof. The fixed UTF-8 prefix
contains a schema and ends with a delimiter. The separate sorted context contains a role
and allowed field identifiers. No raw page, attachment, account state or profile goes to
the runner. Resolve the proposal locally after exact schema validation. Prefix reuse
depends on the model service and has no role in authorization.

## Lifecycle

~~~mermaid
stateDiagram-v2
    [*] --> queued
    queued --> reserved: claim
    reserved --> filling: recheck
    filling --> handoff: challenge
    filling --> stalled: unsafe control
    filling --> deferred: safe failure
    deferred --> queued: eligible
    deferred --> quarantined: repeated failures
    quarantined --> queued: recheck on expiry
    filling --> review: draft ready
    review --> filling: edited or denied
    review --> handoff: challenge
    review --> armed: check and human approval
    armed --> verifying: persist intent before one action
    armed --> unconfirmed: interrupted
    verifying --> confirmed: verified receipt
    verifying --> unconfirmed: absent or conflicting proof
    unconfirmed --> confirmed: verified recovery
    unconfirmed --> closed_absent: reviewed external proof
    handoff --> queued: manual resume and recheck
    handoff --> prior: linked earlier submission
~~~

## Dispatch and storage

Use one private root for one person. The caller supplies trusted, validated tenant and
batch mappings. The policy preserves detail path case, query identity and fragments.
A canonical URL or verified host, tenant and posting tuple holds all aliases together.
A list or conflict is preview-only. Count unique confirmed jobs, prior records, live
reservations and uncertain attempts against an explicit unit or group in the same
known batch. Missing quota evidence leaves the other safety checks in force.

Plan outside the lock. Compare version, input digest and eligibility again under a
single writer lock. Commit the reservation and counters together. One active worker,
at least one second between reservations and at most twelve starts per UTC day are
local ceilings. Honor stricter site, tenant and job waits. Three safe failures in
one day quarantine a job for a day. Collection failures have a separate count.
Calendar dates need an explicit zone. Timestamps need an offset. No urgent bypass.

Use a local POSIX volume with advisory locks, exclusive file creation, atomic rename,
hard-link publication and directory sync. A new empty directory initializes the ledger.
The root and attempt directories require mode 0700, regular files 0600 and one link.
Refuse unsafe storage, unknown schemas and missing snapshots. The checksum detects
accidental corruption. The operating system account and local code are trusted.
No support for shared network drives or a hostile process with the same identity.

## The irreversible boundary

1. A known challenge before intent saves only progress and field references, then pauses
   for the owner. A missing draft is explicit. A queue error leaves the lock intact.
   Check for earlier records and confirm that the old executor exited before resuming.
2. Review origin, unit, role, fields, attachments and action, including a direct first
   button. A visible review and separate one-use approval bind the attempt, page version,
   action, content digest and expiry. An edit or navigation invalidates the check.
3. Persist the armed state and consume approval under lock. Sync a private temporary
   file, publish a new immutable intent without overwriting, then sync the directory.
   An execution lease outlives the writer lock. Recheck the live page at the port.
   A single in-memory grant can cause one matching action. Disk grants no authority.
4. Read an independent receipt. Compare source, job, attempt, action, time window,
   explicit result and original bytes. Store the proof separately from its digest.
   Digest equality checks integrity only. A prior record is linked separately.
5. Recover armed attempts and orphan intents before new work. Until verified, retain an
   unresolved hold even after a disconnect or a new challenge. Never automatically
   resume a stale reservation. An explicit external absence record requires owner
   review, executor exit and no action in flight. A fresh request and fresh approval
   are then necessary. Notifications carry enums and cannot change the result.

For rollback, stop new work, confirm the executor has exited and restore compatible
code only. Preserve the latest ledger and all intents. If the schema is unknown,
stay read-only. Minimize proof retention and keep the smallest durable duplicate
prevention record. The temporary simulation cleans its own root on normal exit.

## Adding adapters

Implement the protocols in `apply_harness/adapters` and test failure behavior first.
A fixed runner may use a reviewed executable and argument list with no shell, minimal
environment, bounded standard input, output and timeout. Reject extra fields and any
suggestion to act. Check the current page and each redirect against an approved origin.
Only safe, explicitly allowed fields may be filled. A key press, script, arbitrary
click or implicit submission is outside that capability.

Register a fixed, reviewed factory in code. Configuration must never load code. Start
with observation only. Verify synthetic contracts, malicious proposals, action drift,
storage failures, recovery and network isolation. A live port requires a separately
reviewed trusted human interface and a new authorization verifier. The current executor
accepts exactly the mock class and its local issuer. Never translate mock approval to
a live grant. The two live integration stubs remain disabled.
