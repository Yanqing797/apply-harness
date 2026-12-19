# Reporting a safety issue

Use the hosting platform's private vulnerability reporting channel. If unavailable,
wait for a private channel before sending details. Never post private data, credentials,
original receipts, screenshots, local paths or raw logs in a public issue.

Provide a synthetic reproduction, affected version, rule identifiers and counts.
Freeze any suspect release. Revoke exposed credentials, rotate them, rebuild from a
clean source and audit the complete history again. Removing a file in a later
commit leaves earlier objects reachable.

The demo trusts local code and a private account on one machine. It has no live
submission adapter. A clear scan covers only its implemented rules. Independent
human review of the exact source archive and its metadata is required.
