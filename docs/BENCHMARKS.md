# Momento Desktop 0.6.0 verification

## Speech

Live caption correction now advances through overlapping windows once, preserves drafts on empty corrections, trims repeated boundary phrases and checks longer revisions for changed numbers, negation and major omissions. These checks can retain a wrong draft. A synthetic speech trial still misheard a name. Word error rate on real recordings remains unmeasured.

Video sources now permit several voices unless One narrator is selected. Quieter voices can pass the speech gate. The tracker still sometimes merges different people or splits a single voice.

### Public audio trials

Run `python speech_eval.py` with the provisioned environment and network access. No user recordings were evaluated. The AMI reader depends on the current layout of the public dataset.

| Source | Sample | Result |
|---|---|---|
| [AMI EN2002b](https://huggingface.co/datasets/diarizers-community/ami) with [word-time labels](https://github.com/BUTSpeechFIT/AMI-diarization-setup/blob/main/only_words/rttms/test/EN2002b.rttm) | First 6 minutes, four speakers | 14/37 before quiet speech adjustment, 29/37 after. Majority baseline 19/37. |
| [Tamil-English podcast 01](https://huggingface.co/datasets/Rangasuthan/tamil-english-podcast-diarization) | First 8 minutes, two speakers | 132/132. Majority baseline 80/132. |
| [CORAAL interview](https://huggingface.co/datasets/zsayers/CORAAL) ATL_se0_ag1_f_01_1 | 15 qualifying clips of 2–3 seconds | Three clusters of 5, 3 and 7 clips. No verified identities, so accuracy is unknown. |

The Meeting tracker processes consecutive three-second windows. Scoring requires at least 1.5 seconds of speech by the dominant speaker and under 0.35 seconds by others. The best global one-to-one label assignment determines the count. Missing labels count as errors. These scores exclude much overlapping dialogue and do not measure full diarization error rate. The interview used the Interview preset.

## Local AI and retrieval

A synthetic chart took 42.31 seconds to describe with Qwen 3.5 9B and 11.51 seconds with 2B. Follow-ups took 34.72 and 0.97 seconds respectively. Model loading varied between trials. With the new prompt and a warm model, a concurrent run took 0.35 seconds for speech, 0.94 for the description and 0.87 for the follow-up. Cold speech startup took 19.77 seconds. The final answer linked the rising bars to a simulated remark. Missing chart labels still limit interpretation. Background work yields to busy inference and screen text remains a fallback. These single trials cannot establish a timeout rate.

The [local MiniLM export](https://huggingface.co/Xenova/all-MiniLM-L6-v2) ranked “fixing a broken automobile” at 0.72 for “car repair” and “recipe for apple pie” at −0.036. Long transcripts are sampled. The new Conversation view aligns saved screen evidence and notes with speech. Highlights prioritize decisions, commitments and findings while filtering repeated lines, sound checks and conditional actions. These heuristics need broader multilingual evaluation.

## Reliability and packaging

Run `python reliability_eval.py` in the workspace. Two simulated concurrent input streams each produced two hours of samples in accelerated time. The test covered a read failure, bounded recent audio, track and mix lengths, abrupt child exit with an incomplete sample, caption and audio recovery, private audio cleanup and a second restart. Physical unplugging, Bluetooth reconnects, sleep/resume and a real-time multi-hour desktop session remain unverified.

All 68 tests passed in the provisioned workspace after adding the in-memory search check. The extracted package skipped one model-dependent check. Installer payload bytes matched the ZIP. Interactive installer verification remains separate.

[Captions](media/captions-06.png) · [Library](media/library-06.png)

## 0.9.0 compared with 0.8.0

Synthetic caption checks passed 4/4 versus 1/4. The capped two-speaker vector sequence A, B, weak A now returns A, B, A instead of A, B, B. The regression test also checks speech priority. These fixtures do not measure word or diarization error on real audio. 82 tests passed.

Public speech rerun matched the recorded reference for both labeled trials. AMI scored 29/37 and the podcast scored 132/132. No measured improvement on those trials.

## 0.10.0 compared with 0.9.0

A mocked one-chapter response on a two-subject example previously kept one chapter and omitted the pricing slide from the prompt. Now the corroborated spoken transition produces two chapters at 0 and 60 seconds. Added a check for uncertain and repeated suggestions. 84 tests passed. The 0.9 CORAAL rerun grouped 15 clips into 5, 3 and 7, with no identity labels for scoring.

## 0.11.0 compared with 0.10.0

The 0.10 reader pinned the first frame and had no chapter selector. The new synthetic test visits 0, 19, 24 and 4 seconds, verifying the correct chapter and frame in both directions. Checked compact and wide previews. 85 tests passed.

## 0.12.0 compared with 0.11.0

For the same 25-row fixture, a repeat Ask with persistence enabled made 6 vector calls versus 11 in 0.11. This counts calls with a mocked encoder, not elapsed time. Tests verify changed blocks are recomputed, corrupt files recover and project comparisons exclude other projects. 87 tests passed.

## 1.0.0-rc.1 compared with 0.12.0

0.12 required separate setup and launch steps and did not generate a checksum manifest. The candidate combines first setup and launch on Windows with Python 3.13 installed. Update notifications are off by default. Added release ordering and malformed tag tests. 88 local tests passed. No stable certification is implied.

## 1.0.0-rc.2 compared with 1.0.0-rc.1

RC1 passed clean portable setup on Windows Server 2022 and 2025, but a separate muted playback test raised AttributeError on state changes. RC2 played a synthetic 31-second WAV, sought to 18 seconds, selected the second chapter and frame, and paused with the correct button label and no callback exception.

## 1.0.0-rc.3 compared with 1.0.0-rc.2

One paired run on the development PC using ui_latency.py, with a hidden 1200 × 820 Qt window, mocked devices and a synthetic two-hour transcript containing 2,400 lines and 600 cards. The same script loaded the exported RC2 source first and then RC3. Times include Qt event processing. The reader-ready measurement includes an extra event pass. These are sample timings, not guaranteed maximums.

| Measure | RC2 | RC3 |
|---|---:|---:|
| Open through first event pass | 6,400 ms | 10 ms |
| Reader ready | 7,657 ms | 293 ms |
| Transcript cards constructed | 600 | 12 |
| Initial bulk caption render | 247 ms | 202 ms |
| Next two visible caption updates | 209 / 232 ms | 16 / 16 ms |
| Playback at 0, 3,600 and 7,100 seconds | 464 / 772 / 347 ms | 80 / 48 / 48 ms |
| Find one sentence | 27 ms | 14 ms |

A separate ZIP check used 8 MiB of random bytes with an M4A extension as an incompressible payload. Elapsed time went from 249 to 23 ms and peak Python allocations measured by tracemalloc from 29.6 to 0.3 MiB. The extracted payload matched. This does not measure total process memory or audio decoding.

A separate synthetic startup check with 120 protected records reduced recovery plus window construction from 1,234 to 600 ms by reusing metadata. This excludes imports, hardware and model preparation. The Library becomes available only after recovery. Physical device startup, model generation, highly illustrated recordings, full transcript editing and some explicit refreshes after edits may still take longer. 95 tests passed locally.

## 1.0.0-rc.4 compared with 1.0.0-rc.3

RC3 used only forward cluster assignments. The new synthetic test reassigns an early mislabel, preserves a clear match and flags a mixed segment. Run quality_eval.py on Windows for a local SAPI trial. Small and Medium both made 0 errors on 22 synthetic words, taking 4.59 and 17.58 seconds including setup on this PC. No real-world accuracy gain is claimed.

## 1.0.0-rc.5 compared with 1.0.0-rc.4

RC4 allowed 75 seconds for passive vision reads. RC5 limits these reads to 18 seconds and delays passive requests after errors or slow calls. A simulated failure deferred the next passive request while an interactive request could run. Manual batch interruption is cooperative between frames. These are client timeouts, not guarantees of server cancellation.

## 1.0.0-rc.6 compared with 1.0.0-rc.5

RC5 used only the last 70 caption lines for scene context. Timestamp lookup now finds the nearest earlier captions for any of the 32 buffered scenes. A visual search fixture retrieved an OCR-only match even with a description, excluded a speech-only mention and respected empty scope. Visual similarity uses existing text embeddings, not image embeddings.

## 1.0.0-rc.7 compared with 1.0.0-rc.6

RC6 could retain a generic chapter after a single-section model response. With synthetic orthogonal topic vectors RC7 splits at 60 seconds and leaves the uniform control intact. The optional encoder is bounded to 96 windows. Interview, voice note and screen review defaults respect manual styles.

## 1.0.0-rc.8 compared with 1.0.0-rc.7

RC7 compared two recordings. Meeting prep now links up to eight, with exact date-change cues on otherwise identical wording and explicit reminders. A two-session fixture found divergent launch dates and retained the reminder link. Collections group highlights. Masking is heuristic and requires review.

## 1.0.0-rc.9 compared with 1.0.0-rc.8

Two-hour synthetic fixture, single local runs. RC8 and RC9 reached reader ready in 333 and 279 ms, search took 26 and 15 ms, playback jumps to 3600 and 7100 seconds took 76 and 76 ms versus 44 and 30 ms. First caption update varied from 135 to 145 ms. RC9 creates viewport delegates instead of twelve widget cards. The regression checks both displays, search and seeking.

## 1.0.0-rc.10 compared with 1.0.0-rc.9

RC9 required a preinstalled Python launcher for first setup. Interactive setup now detects the default per-user interpreter and can offer WinGet. The unattended path skips that offer. Tests cover storage categories, a declined backup, a missing frame and a successful archive round trip. Physical Windows installation without Python remains unverified.

## 1.0.0-rc.11 compared with 1.0.0-rc.10

RC10 opened Library and hid the capture plan. RC11 starts with a guide, shows the plan before recording and reads session settings during recording. Offscreen tests at 780 × 560 and 1200 × 820 check five goal choices, saved preferences, screen dependencies, settings navigation, model detection and a nonmodal activity panel. Tests mock sources and model status. First-time user comprehension still needs a usability trial.
