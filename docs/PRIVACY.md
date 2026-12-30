# What leaves a recording behind

Ask everyone for permission before recording or saving voice signatures. An app's process tree can include several tabs. Review the selected window and audio meters. Disable the microphone or screen when unnecessary.

| Data | Handling |
| --- | --- |
| Audio | Temporary files exist even with replay off. Ordinary deletion after transcription or a later recovery pass can leave recoverable bytes. Replay keeps audio. |
| Screen | Window text can include unrelated tabs or private messages. Saved images, descriptions and OCR may remain in the capture. |
| Library | Selected text and image formats use Windows account protection when enabled. Audio, folder names, exports and general settings are outside this protection. Programs acting as the same user may read protected files. |
| Search | The search index lives in memory. Optional **Keep encrypted search vectors** saves derived vectors and block hashes in each recording’s `.momento-vectors` under Windows account protection, even if general protection is disabled. Switching it off stops reads and writes. Existing files stay with recordings, including in Trash, until permanently deleted. No raw passage text is saved in this cache. Previous versions may leave readable text in `captures/_catalog.sqlite3`. After quitting all instances, remove that obsolete database and its SQLite sidecars. |
| Voices | Named signatures persist separately until forgotten in Settings. Deleting a profile leaves names in old transcripts and exports. |
| Sharing | Exported ZIP files contain readable data. Review the contents before sending. Trash and revision history can retain earlier material. |

Setup and missing-model downloads contact package and model hosts. Optional AI requests send text and sometimes pixels to the configured local Ollama service on loopback. Use trusted local models. Offline mode controls speech downloads. For strict network isolation enforce it at the operating system level. External benchmark scripts fetch public samples only when invoked.

Use a protected disk. Back up profiles under the same Windows account. Test recovery before migration. Never attach a real profile, screenshot, voice signature or diagnostic archive to a public issue.

## Time machine and Memory

Time machine is opt-in per session and only works during active recording. The rolling buffer extends up to about two minutes in memory. An explicit export creates a separate unprotected WAV file. Pausing cuts off access to earlier samples on resume. The usual temporary audio handling still applies.

Ask searches the scope selected in the dialog. Daily digests and comparisons use their own project and date filters. Project tags limit its scope. Search uses local embeddings if available. A question can send the selected excerpts to local Ollama. A digest runs without a model. Copying results includes their source excerpts on the system clipboard.

Manual update checks and optional launch checks contact the public GitHub releases API. GitHub receives normal request metadata including the IP address. No recording data is included. Offline mode suppresses these checks. Momento never executes an update automatically.
