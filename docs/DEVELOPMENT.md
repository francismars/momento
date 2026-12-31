# Development on Windows

Use Python 3.13 x64 and PowerShell from the repository root. Start in an empty profile.

```powershell
$env:MOMENTO_DATA = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-meetings.txt imageio-ffmpeg==0.6.0
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest tests_meetings tests_desktop tests_ui
.\.venv\Scripts\python.exe reliability_eval.py
```

The test suite mocks interactive devices. The embedding test skips until MiniLM is provisioned. Run Setup-Desktop.cmd for models before launching Momento-Meetings.cmd. Store user data outside a checkout whenever possible. See [architecture](ARCHITECTURE.md) and [release steps](RELEASING.md).

## Desktop regression checks

Use a synthetic recording with two speakers, a saved image, a note and a decision. At 780 × 560 and 1200 × 820, verify Library navigation, timestamp jumps, the first frame and light and dark themes. Switch between Focus and Ask during simulated capture. Verify Mark creates a note without a screenshot. Repeat with empty search results and confirm a scoped question never returns another recording. Check native display scaling and keyboard navigation on Windows before release.

Run `python ui_latency.py` from the provisioned environment in a fresh process for the synthetic reader and caption measurements. Use the same script for both versions, disable unrelated heavy workloads and compare repeated runs. This fixture uses no live sources.
