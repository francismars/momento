# Security and privacy reports

Use [private vulnerability reporting](https://github.com/francismars/momento/security/advisories/new) for sensitive reports. Include the release, Windows version, affected component and minimal synthetic reproduction. Keep real recordings, personal names, tokens and machine paths out of reports. If private reporting is unavailable, request a private contact in an issue without technical details.

The current preview receives fixes on main. Verify release checksums and install into a writable location under your own account. The installer is unsigned. Restore only trusted archives.

## Review scope for 0.6.0

Reviewed tracked paths, brand metadata, credential patterns, network endpoints, archive allowlists, profile storage and the search index. The index was moved to memory. Package checks cover the locally installed Python environment. [Pillow ImageMath](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) was flagged for Pillow 13.0.0. No direct ImageMath calls were found in Momento. Track updates in [issue 8](https://github.com/francismars/momento/issues/8).

This review does not certify third-party binaries, transitive runtime behavior or model outputs. See [data handling](docs/PRIVACY.md).
