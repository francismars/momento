# Momento 1.0 test candidate

Use a disposable test recording. Keep your existing portable directory intact. Installed and portable copies have separate libraries.

1. Choose **+ Record** and verify all four source switches. Leave replay off for a deletion test. For a playback test choose retention in Capture options.
2. With consent, record two distinct voices. Switch between two slides while announcing a subject change. Check for extra speakers and missing words, especially amounts and negations.
3. Mark a moment without taking a screenshot. Save two frames separately. Ask for a recap and check the quotes. Pause and confirm recording has stopped before resuming.
4. Stop. Open the Library item. With replay enabled seek forward and back across chapter boundaries. Inspect the active frame. Compare the second frame to its predecessor.
5. Give two recordings the same project tag. In Ask choose Compare last two and check timestamps. Test a scoped question against a different recording containing similar words.
6. Restart and check settings, then try offline mode. Report the build, Windows version, audio device type and reproducible steps. Keep private captures out of reports.

## Responsiveness checks for RC3

- Open a long recording. Press Escape while it loads, then open a different one. Results from the first request must never replace your choice.
- Use Previous and Next for long transcripts. Search near the end, press Enter to jump, then clear the filter. With Follow speech enabled, playback changes parts. Paging manually during playback turns following off.
- In Ask, open an excerpt while generation runs. Stop waiting keeps returned sources and discards late answers. A model call already running may still finish internally.
- Save a recording and browse another. Check that the open view stays in place. During export, check that unrelated recordings remain accessible.

## Verification history

[Clean setup for RC1](https://github.com/francismars/momento/actions/runs/52831380059) passed on both Windows runners. RC2 fixes a playback callback discovered by testing a real Qt player with a synthetic WAV. [Compare the two candidates](https://github.com/francismars/momento/compare/v1.0.0-rc.1...v1.0.0-rc.2). See [measurement notes](BENCHMARKS.md) for each milestone since the redesign.

## Release gates still open

- No signing identity was available. Verify the installer on a disposable physical Windows machine. Test Bluetooth reconnects, unplugging, sleep and multi-hour recording in real time.
- The public trials do not cover all overlap. Full speaker error rate and word error rate remain unmeasured. The capped-voice regression covers synthetic embeddings. A general improvement in recognition is unproven.
- The interface uses Widgets with selected Qt Quick components. Chapter recovery uses corroborated phrases and saved descriptions. Project comparison shows highlights, without inferring contradictions or completed tasks.
- The isolated dependency audit reported [Pillow CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) in 13.0.0 and listed no fixed version. The desktop source has no direct ImageMath calls. Track a fixed version and repeat the audit before stable release.
- Installation requires Python and first-run downloads. Only release notifications are automated. No in-place upgrade or automatic data migration is included.
