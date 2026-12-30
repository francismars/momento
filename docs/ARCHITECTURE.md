# Inside a capture

1. The Qt shell in `meetings/app.py` selects sources and starts a `MeetingSession`. The session owns pause, stop, background work and publication of results.
2. `audio.py` reads microphone and application tracks. `vad.py` checks for speech. `transcribe.py` decodes rolling audio. `captions.py` reconciles overlapping drafts, while `speakers.py` and `voices.py` estimate who spoke.
3. `screen.py`, `ocr.py` and `context.py` sample the selected window. Live observations are temporary. Saved images and notes have timestamps relative to capture start.
4. `inference.py` schedules local requests. `insights.py` aligns sources and selects highlights. `enrich.py` generates titles, outlines and image descriptions.
5. `store.py` manages profile folders. `vault.py` protects selected payloads before writing. `catalog.py` builds an in-memory SQLite index. `semantic.py` caches vectors in process memory. `workspace.py` assembles sources for review and questions.

Keep timestamps and speaker labels when changing transcript formats. Exercise pause, cancellation, restore and interrupted writes before changing storage. See [privacy](PRIVACY.md) for what persists.
