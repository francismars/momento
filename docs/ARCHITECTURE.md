# Inside a capture

1. The Qt shell in `meetings/app.py` selects sources and starts a `MeetingSession`. The session owns pause, stop, background work and publication of results.
2. `audio.py` reads microphone and application tracks. `vad.py` checks for speech. `transcribe.py` decodes rolling audio. `captions.py` reconciles overlapping drafts, while `speakers.py` and `voices.py` estimate who spoke.
3. `screen.py`, `ocr.py` and `context.py` sample the selected window. Live observations are temporary. Saved images and notes have timestamps relative to capture start.
4. `inference.py` schedules local requests. `insights.py` aligns sources and selects highlights. `enrich.py` generates titles, outlines and image descriptions.
5. `store.py` manages profile folders. `vault.py` protects selected payloads before writing. `catalog.py` builds an in-memory SQLite index. `semantic.py` caches vectors in process memory. `workspace.py` assembles sources for review and questions.

Keep timestamps and speaker labels when changing transcript formats. Exercise pause, cancellation, restore and interrupted writes before changing storage. See [privacy](PRIVACY.md) for what persists.

## Desktop layout

The Qt Widgets shell in `design.py` handles navigation, theme, list painting and responsive layouts. `SignalStrip.qml` is a small Qt Quick component for recent levels and a seekable chart of transcript coverage. The latter uses timestamps and works without retained audio. If Qt Quick cannot load the component, native meters and timestamp links remain available.

The Library list and reader occupy separate pages of one stack. The reader moves the first frame into a context column at 1030 logical pixels. The live Assistant docks at 1060. Ask routes live questions to `review.py` and saved questions to `explore.py`. In `memory.py`, None allows all eligible folders and an empty selection allows none.
