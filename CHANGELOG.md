# Changelog

## 0.6.0

First public preview of Momento Desktop for Windows x64. Requires Python 3.13 x64 and internet for setup.

- Capture app audio, microphone and selected-window context with optional replay.
- Review live caption revisions, estimated speakers, marked moments and timestamped screenshots.
- Search by meaning locally and ask questions across related recordings.
- Keep the full-text search index in memory. Older builds can leave an unprotected SQLite index. See [privacy guidance](https://github.com/francismars/momento/blob/main/docs/PRIVACY.md).
- Add Windows CI, package verification and accelerated crash recovery checks.

The installer is unsigned. Overlapping speakers, names, inferred chart labels and device changes need careful review. See [open issues](https://github.com/francismars/momento/issues).
