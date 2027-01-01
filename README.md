# Momento Desktop 1.0.0-rc.11

**Find what was said, what was on screen and what you wrote down.**

Momento records selected app audio and microphone input on Windows. Follow live captions, mark a decision, then search the conversation and see the frame that went with it. Speech recognition runs locally. Optional AI uses Ollama.

[Previous Windows preview and demos · 0.6.0](https://github.com/francismars/momento/releases/tag/v0.6.0) · [Live captions demo](https://github.com/francismars/momento/releases/download/v0.6.0/Momento-Captions.mp4) · [Library demo](https://github.com/francismars/momento/releases/download/v0.6.0/Momento-Library.mp4)

![Momento showing a synthetic conversation alongside a chart](docs/media/review-rc.png)

**Preview for Windows x64** · Python 3.13 x64 · GPL-3.0-only · Unsigned installer

Start with a short recording you control. Get consent first. Review names, numbers and speaker labels before sharing. Downloads include source and setup scripts. Model weights download separately.

[Try the latest changes](docs/CANDIDATE.md) · [Privacy](docs/PRIVACY.md) · [Models](docs/AI-MODELS.md) · [Benchmarks](docs/BENCHMARKS.md) · [Roadmap](docs/ROADMAP.md) · [History](docs/HISTORY.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [License](LICENSE)

## Try the 1.0.0-rc.11 build

The first launch after this update opens **Guide**. Choose a goal and select **Review recording setup**, or jump to **Library**. You can reopen **Guide** from the top bar. Future launches open **Library** once you leave the guide. Ctrl+L returns to the list, Ctrl+F finds text, Ctrl+K opens Ask and Ctrl+N opens recording setup. Choose **Settings → Privacy & appearance** for dark mode and save the change.

### Your first minute

Try **Guide → Video or class** with a video you control. The suggested setup uses app audio alone. Review your saved choices if they differ. Select the player window and use **Test levels** to sample sound for 2.5 seconds. Check **What will be used?** before Start. For slides, enable **Window** and **Auto screenshots**. Live screen context is a separate choice for each recording.

During recording open **What’s in use?** to see enabled sources, retention and current processing. You can still pause or stop. Try **Ask** to catch up. After saving, return to **Library** and use **Ask** to find that idea again. For optional AI, select **Check local AI** in Guide to check for the notes model, then **AI notes → Test notes** to try generation.

### More controls

1. **+ Record** goes directly to setup. **Auto** is selected by default on startup. The selected window title, application and audio sources suggest a preset. Auto preserves your current source switches. Confirm them before recording. Use a manual preset to override the suggestion.
2. In **Capture options**, set the maximum expected app speakers from one to eight or leave detection automatic. Microphone speech is separate. Add a project tag to group sessions.
3. Select **Correct speaker** during capture to rename or merge a live label. This changes every occurrence of that label. After decoding, Momento matches corrected voices by timestamp. Review short and overlapping turns under **Edit speakers**. Use **Remember voice** separately for future sessions with consent.
4. Watch the recording health message for quiet input, stalled captions or high volume. **Draft** indicates a pending second pass. **Check wording** marks retained wording when the second pass was empty or a revision failed the safeguards. These are review hints without probability estimates.
5. Use **Focus** for captions alone. **Mark** saves a timestamp without a screenshot. Right-click selected captions to save a note or request an explanation. In **Assistant**, ask a question or select a shortcut for the current capture type. Enable Live screen context before recording to ask about the selected window. Smart frames skip peripheral changes in browser videos. Optional frame descriptions prioritize bookmarks and distinct scenes.
6. **Time machine** starts off. Enable 30, 60 or 120 seconds in Capture options. During recording, **Save last …** exports available audio since Start or the latest Resume as a separate unencrypted WAV. Only the marker is saved to the Library. The WAV survives deletion of the recording.
7. Open a recording in **Library**, then select **Learn → Tutorial** to see instruction excerpts with links to nearby frames or **Study cards** to reveal missing words. Screen review and Lecture open these views automatically when examples exist. Up to 24 examples are extracted from the transcript. Instructions work best in English.
8. Select **Ask** in the Library list to search across saved recordings. In a recording, Ask starts with that recording selected. It ranks the entire eligible Library by wording and optional local embeddings, shows up to 30 matches and uses up to 15 excerpts for local AI. Check the quotes. Open a source to jump to its timestamp. **Ask results** remains limited to filtered results.
9. Use **Today’s digest** in Library or choose any date in Ask. In **Follow-ups**, choose **Project timeline** and a tag to see decisions, actions, findings and notes across dates. Use Organize to change tags. Digests are assembled locally on demand. In Ask, choose **Compare last two** and select a project to see both sets of source-linked highlights. Enable encrypted search vectors in Settings for faster repeated questions.

Long transcripts open in parts. Search covers the entire recording. Press Escape to cancel opening a recording. In Ask, read the matching passages immediately or select **Stop waiting** to keep them without waiting for local generation.

During playback, use **Follow speech** to control scrolling and the chapter selector to jump. With two or more screenshots, open a later frame and select **Compare with previous frame**. In the live Assistant, select a suggested action or decision to save it as a timestamped note.

## Start here

This is an unsigned test candidate. [Test checklist and remaining gaps](docs/CANDIDATE.md) · [Measured comparisons](docs/BENCHMARKS.md)

Enable launch checks under Settings to check GitHub for newer stable releases. Installation remains manual.

**Existing workspace** — run Momento-Meetings.cmd. Quit the old tray process first. Keep using this launcher to see the same library. There is no need to run an installer to use the edited project.

**New installation** — use Windows x64. If Python 3.13 x64 is missing, interactive setup offers to install it for your account via WinGet when available. You can also install it yourself with the py launcher. Run Momento-Setup.exe for a per-user installation, or extract Momento-Desktop.zip into a new writable folder and run **Start-Momento.cmd** there. Use Setup-Desktop.cmd for repairs. Setup downloads packages, FFmpeg if needed, and the Whisper, WeSpeaker and MiniLM models. It can take several minutes. Windows speech synthesis creates a local benchmark sample if none exists. Use the same setup command to repair missing dependencies. The installer is unsigned and needs internet for setup. It adds Momento Desktop to Start after successful setup.

Local AI is optional. Run Ollama with qwen3.5:9b installed for enhanced notes, live analysis and Ask. For faster vision and live analysis, also install qwen3.5:2b with `ollama pull qwen3.5:2b`. Momento automatically prefers it for these tasks when available. Passive analysis can skip a frame while speech decoding is busy. The app contacts its local endpoint at 127.0.0.1 port 11434. Simple notes still work without it. Enable Offline only in Settings after provisioning to block speech model downloads. A separate faster-whisper CPU fallback needs its own locally cached weights when offline.

## Finding a conversation

In Library choose **By meaning** to find paraphrases. Try “car repair” for a note about fixing an automobile. The local [MiniLM model](https://huggingface.co/Xenova/all-MiniLM-L6-v2) adds about 24 MB. Run `python -m meetings.semantic` from the project environment to repair it. The first search can take longer. Long recordings are sampled, and results are strongest in English.

**Conversation** groups speech, notes, highlights and screenshots by time. **Summary & notes** opens the written review. Ask uses timestamped sources, including your notes and saved screen descriptions or recognized text. Nearby events may be unrelated. Confirm important statements against the source.

## Live screen context

Enable Screen and check Live screen context for each capture. Momento samples the selected window, reads visible text and asks local Ollama to describe changed scenes at most once every 25 seconds. Screen pairs the observation with nearby captions. Save screen note keeps that text in Marked moments. Assistant includes up to eight recent screen observations. Ask screen reads a fresh frame and recent captions. Leave the question blank for an explanation.

Screen observations stay in memory until Pause or Stop, except when explicitly saved. The separate automatic screenshot setting can still store images. Text and visual descriptions can be wrong or include private details. Timing alone does not establish who is speaking.

## Ask live and review a recording

- With captions on, open **Ask live** during recording. Type a question or choose Catch me up, Explain that or Next steps. The first two use the latest 90 seconds of captions. Longer conversations use selected excerpts for other questions. Check the source text before saving an answer to Marked moments. If local AI is unavailable, Momento can show matching caption excerpts.
- Open a capture in **Library**. Filter the timeline to see chapters, highlights, screenshots or marked moments. Click a frame to enlarge it. Select a timestamped card to jump to the transcript and play from that point if replay exists. Highlight selection combines cited AI output and transcript cues. It keeps up to ten spaced highlights. After transcript edits, regenerate notes to refresh chapters and highlights.
- **Related recordings** lists up to three other captures with related wording or meaning from titles, tags, speech, moments and image descriptions. The local index is rebuilt from the Library as needed. Select a link to open its recording or **Ask across these** to compare up to 45 selected excerpts across the group. Similar wording can cause false matches.
- **Settings → Notes** controls your default AI style and focus. Override the style for one recording in Capture options or choose a style when regenerating notes. Options include meeting minutes, study notes, research brief and video recap. AI notes require local Ollama. With automatic selection, the recording mode guides the format.
- **Settings → Screenshots** lets you disable smart filtering. It skips recently repeated scenes and small movements before automatic images are saved. It can miss subtle changes. Manual screenshots always bypass the filter.

## Remember a speaker with permission

During a recording with automatic speaker labels, app audio and live captions enabled, wait for three consistent samples. In Transcript select **Remember voice** and confirm the numbered speaker and their permission. This feature is unavailable in One narrator mode. For each later capture, enable **Match saved voices** under Capture options only with permission. The question mark marks a tentative name. Review it before sharing.

Voice profiles contain a name and a numeric voice signature. They are stored separately in voice-profiles.dat under the data folder using Windows account protection. They persist after recordings are deleted and stay out of portable exports. **Settings → Manage saved voices** lets you forget a profile. Suggested names already in captions, notes, exports and previous revisions remain. Capture text and screenshots follow the library protection setting.

## Which capture should I use?

| Preset | Use it for |
| --- | --- |
| Meeting | Team calls with decisions and follow-ups |
| Interview | Conversations with questions and answers |
| Lecture | Classes, videos and webinars. For YouTube, select App audio and turn off Microphone. |
| Voice note | Dictation with a microphone and no window |
| Screen review | A walkthrough where visual changes matter. Screenshots are checked more often. |

Presets remember your source switches. Check them before each recording. Screen enables window preview and manual screenshots. Screenshots enables automatic frames. Videos can include several speakers. For a single presenter, select Capture options → One narrator. The setting applies to app audio only. Overlap, background sound and short remarks can still confuse automatic labels.

Leave the title blank and enable Write AI notes after Stop for a local AI title. A manual title takes precedence. Assistant → Live recap and reminders follows the current chapter. Choose Everything so far to catch up or an earlier timestamp to review. Save recap adds a marked moment. Local excerpts appear while AI is unavailable. The final chapter list uses the saved transcript. Library → More → Regenerate notes and chapters updates an older capture while keeping its title.

Open a saved screenshot to describe one image with local Ollama. Library → More → Describe screenshots processes remaining images. Settings can automatically describe up to six frames per new capture after Stop. This is off by default and adds processing time. Descriptions can be inaccurate. Search includes both descriptions and recognized screen text.

Setup downloads the unmodified [Alkd ONNX export](https://huggingface.co/Alkd/speaker-embedding-onnx) of [pyannote WeSpeaker ResNet34](https://huggingface.co/pyannote/wespeaker-voxceleb-resnet34-LM) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The model is used locally. If unavailable, basic voice estimates are used. Run `python -m meetings.voices` in the project environment to repair the download.

## Before your first meeting

1. Open Settings. Choose your audio retention, shortcut keys, captions, screenshot text recognition and local AI preferences. Save settings. Device tests are optional and can access the microphone and the selected app. Use a test window you control. The speech benchmark uses a local speech file.
2. Try a short Voice note. Enable replay to check the sound. In Library select a timestamp to play from that point. With replay off, timestamp links navigate to the text.
3. Choose a capture mode, sources and window. The selected app's process tree may include multiple tabs or windows. If app audio fails, choose another target or turn app audio off. Protected windows may produce blank frames. Obtain permission from everyone before recording.
4. During recording use Transcript, Screen, Assistant and My notes. Ctrl+Shift+S saves a frame, R saves a recap, P pauses, X stops, all with Ctrl+Shift. Shortcuts are active during capture. Close hides active work in the tray. Use the tray menu to quit after work finishes.
5. Review the saved transcript. Speaker labels are estimates. AI claims include source links. Verify names, numbers, dates and decisions. Ask results uses up to 45 selected excerpts across the first 12 matches. Check the original transcript if an answer is incomplete. Reminders notify only while the app runs.

## Storage, recovery and sharing

- Portable data defaults to this folder. Set MOMENTO_DATA before running to use a separate writable profile. Installed versions share %LOCALAPPDATA%\Momento\data. Each profile has its own captures directory, preferences and reminders. The app does not automatically move an older library. Existing legacy web journal files are separate and do not ship with Desktop.
- Audio is temporarily written to disk during capture for all policies. The default removes it after transcription, even if speech recognition fails. Interrupted private recordings are cleaned on restart. Choose replay to keep audio, or opt into 24-hour recovery when replay is off. That interval starts at recording start. Cleanup occurs on the next available timer check or launch, so audio can stay longer while closed, busy, or locked by another process. Imports keep the external source unchanged and follow the replay setting. Recovery does not guarantee every sample survives a crash.
- Saved transcripts, notes, screenshots, and reminders are protected with your Windows account when **Protect saved transcripts** is on. The SQLite search index is built in memory. Older builds may have left unprotected text in captures/_catalog.sqlite3. Quit all versions and remove that obsolete index and its journal files if present. ZIP exports are decrypted for sharing and remain unencrypted. Audio deletion is ordinary filesystem deletion. Trash is recoverable. Reminders and exported files remain independent. Store the profile on a protected drive.
- More in Library includes edit, regenerate, revision history and Trash. Retranscription produces a preview. Replacing it may change speaker names or notes. Older revisions stay in the local capture folder. ZIP export includes the current transcript, notes, metadata, saved images and opted-in replay audio. Temporary recovery audio, prior revisions, thumbnails and reminders are excluded. Export notes or a transcript separately for a smaller copy. Restore only trusted Momento exports.
- Before moving or updating, quit from the tray, back up the entire profile and verify the copy. A setup installation uses a new version folder. Launch an earlier version from %LOCALAPPDATA%\Momento\versions to roll back application files. Keep a separate profile backup from before an upgrade. To migrate portable data, copy captures and the momento-*.json files to a new empty profile while both applications are closed. Verify your counts and a sample recording before retiring the original. Never merge by overwriting another library.
- Startup errors are recorded in desktop-errors.log without transcript contents. Restart the app to rebuild the in-memory search index.

## Development

Run .venv\Scripts\python.exe -m unittest tests_meetings tests_desktop tests_ui from the desktop source directory. Use a disposable MOMENTO_DATA when running diagnostics. The GUI test mocks audio, microphone, window capture, transcription and hotkeys. Real calls, protected windows, live device changes, suspend/resume and installation on another PC need separate checks.

In the development workspace run .venv\Scripts\python.exe build_desktop.py to create the allowlisted distribution under dist. This requires the Windows .NET Framework 4.x C# compiler. The build tests the extracted sources and validates the embedded archive. It does not install the application.
