# Changelog

## 1.0.0-rc.11 · preview

Guide first launch by goal and show recording permissions and processing activity. Preview five setups, configure defaults, check local AI and see which sources are selected. New profiles start with app audio only. Existing saved presets take priority.

## 1.0.0-rc.10 · preview

Add verified recording backups, storage reporting and optional Python setup. Use More to save an unencrypted recording ZIP or Diagnostics to check storage. WinGet requires consent when Python is missing.

## 1.0.0-rc.9 · preview

Add a continuous transcript for long recordings. Search, follow playback and open frames without paging. Select Pages for the existing layout with inline thumbnails.

## 1.0.0-rc.8 · preview

Build project preparation briefs, connected follow-ups, highlight collections and editable redacted copies.

## 1.0.0-rc.7 · preview

Use semantic chapter fallback, inline tutorial images and specialized capture summaries.

## 1.0.0-rc.6 · preview

Browse visual history with scoped frame search and revisit recent screen observations.

## 1.0.0-rc.5 · preview

Add processing diagnostics, adaptive AI backoff and resumable image batches.

## 1.0.0-rc.4 · preview

Recheck uncertain speaker assignments using final clusters. Flag mixed voices and support encrypted, explicit dictionary substitutions while retaining original wording.

## 1.0.0-rc.3 · preview

- Open recordings, scan windows, recover interrupted captures, connect devices and export on worker threads.
- Keep 12 transcript cards visible at a time. Search and seek across the full recording. Reuse existing cards for compatible speaker layouts.
- Update only the changed caption suffix. Delay related-recording analysis until Summary and decode thumbnails in the background.
- Show saving time without pulling you away from other recordings. Ask shows sources before local generation completes and lets you stop waiting.

## 1.0.0-rc.2 · preview

Correct the play, pause and stop state callback for the pinned PySide6 version. Add regression coverage for all three transitions.

## 1.0.0-rc.1 · preview

Add a portable setup-and-launch command, optional stable release notifications and SHA256SUMS. Test release only, unsigned.

## 0.12.0 · preview

Compare the two latest project recordings with timestamps and quotes. Optionally reuse encrypted passage vectors across sessions with Windows account protection.

## 0.11.0 · preview

Use the chapter selector to jump to a topic. Follow speech scrolls during playback. The wide reader follows saved frames and shows a keyboard-seekable Qt Quick playhead.

## 0.10.0 · preview

Use nearby saved scene descriptions when planning chapters. Compare adjacent screenshots in the viewer. Offer a timestamped note for a recent decision or commitment in Assistant after draft checks.

## 0.9.0 · preview

Protect short drafts from changed numbers and negation. Prefer a distinct voice match at the speaker limit. Defer background vision immediately during active speech decoding and throttle unavailable model probes.

## 0.8.0 · local preview

- Open directly in Library. Browse recordings, open a dedicated reader and jump from decisions, notes and screen evidence to the transcript.
- Start with source controls and Auto, with advanced capture options tucked away. Preserve saved sources on launch.
- Use Focus, a docked or tabbed Assistant, keyboard navigation and a draggable recording bar. Mark a time without saving a frame.
- Ask about the active recording, filtered results or all recordings in one dialog. Explain selected captions during capture.
- Switch to dark appearance, browse settings by section and view audio levels and speech activity.

## 0.7.0 · local preview

- Select an automatic recording preset, limit expected voices and correct speakers live.
- Use one contextual Assistant, recording health warnings and caption review flags.
- Prioritize distinct screenshots and align them with the nearest spoken passage.
- Export recent audio during recording with opt-in Time machine.
- Review linked tutorials and study cards, search the full Library and explore daily or project updates.

## 0.6.0

First public preview of Momento Desktop for Windows x64. Requires Python 3.13 x64 and internet for setup.

- Capture app audio, microphone and selected-window context with optional replay.
- Review live caption revisions, estimated speakers, marked moments and timestamped screenshots.
- Search by meaning locally and ask questions across related recordings.
- Keep the full-text search index in memory. Older builds can leave an unprotected SQLite index. See [privacy guidance](https://github.com/francismars/momento/blob/main/docs/PRIVACY.md).
- Add Windows CI, package verification and accelerated crash recovery checks.

The installer is unsigned. Overlapping speakers, names, inferred chart labels and device changes need careful review. See [open issues](https://github.com/francismars/momento/issues).
