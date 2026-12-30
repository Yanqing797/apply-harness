# Contributing

Use synthetic fixtures, neutral metadata and redacted output only. Keep source files
UTF-8. Never attach screenshots, originals, local configuration or a private word list.
Review additions for compatibility with the MIT license. Preserve the notice and
obtain independent review of all authority, storage and release changes.

## Public pull requests and pushes

Use ordinary contribution metadata. The public workflow tests the checked-out
source and index, including a temporary synthetic privacy fixture. It does not
apply release identity checks to contributors or platform merge commits.
CI runs Python 3.9 on `ubuntu-22.04` and Python 3.11 and 3.14 on `ubuntu-latest`.
Test each version with pytest and Git under both `umask 022` and `umask 077`.
Disable plugin autoload and run the tests and demo offline. Install Node 18+
for the dashboard import tests. They skip when the node executable is unavailable.

~~~sh
python -B -W error -m pytest -q -p no:cacheprovider
python -B -m apply_harness demo --dry-run
python -B -m apply_harness demo
python -B scripts/privacy_audit.py --worktree --index
~~~

CI generates a fresh synthetic term at runtime. The clean scan must exit 0.
An isolated temporary repository containing the term must exit 1 with rule P00.
Never provide private terms to a pull request or shared worker.

## Anonymous release snapshot

Create a separate full repository from reviewed files only, with a single
parentless commit, UTC timestamps and the collective identity
`Apply Harness Contributors <contributors@example.com>`. Do not reuse a public
branch or its integration history. Audit the worktree, ignored files, index,
all reachable objects, references and tags with the strict policy.

~~~sh
python -B scripts/privacy_audit.py --worktree --index --history
~~~

Exit 0 means clear within scope, 1 means findings and 2 means incomplete.
Both nonzero outcomes block release. The mandatory `--release` check also
enforces the single root and compares the actual archive with the frozen tree.

Export only the reviewed file set at the archive root in
sorted USTAR order, mode 0644, zero timestamps and neutral ownership. Use gzip with
no name or time. Compare the archive digest before distribution. In an isolated,
trusted copy of the scanner run the following command with an external, owner-only
0600 file of literal terms in `APPLY_AUDIT_WORDS_FILE`. The alternative
`APPLY_AUDIT_WORDS` takes one term per line. A local `.privacy.local` requires
explicit selection, ignore rules and no history. Never supply private terms to
candidate code, test processes or shared CI.

~~~sh
python -I -B scripts/privacy_audit.py --release --repo "$CANDIDATE_ROOT" --artifact "$SOURCE_ARCHIVE"
~~~

The public workflow uses synthetic terms only. Check both streams for redaction.
Require independent approval of the frozen digest before any separate publication.
