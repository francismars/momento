import tempfile
import unittest
import unittest.mock
from pathlib import Path

import numpy as np
from PIL import Image

from meetings.audio import mix_tracks, resample_to_16k, rms, write_wav, read_wav
from meetings.edits import rename_speaker, save_capture_segments
from meetings.modes import profile_for
from meetings.benchmark import recommend_devices
from meetings.live_mind import LiveMind, build_thoughts, build_topics, render_scope
from meetings.moments import clean_caption_text, local_action_text, recent_caption_lines
from meetings.notes import extract_note_sections, fallback_notes
from meetings.ocr import read_image_text
from meetings.screen import preview_frame, prune_dense_shots
from meetings.timeline import build_chapters, collapse_repeats, organize_transcript, segments_from_text, split_sentences
from meetings.captions import LanguageLock, clean_caption, filter_segments, replace_span, speech_like
from meetings.transcribe import caption_samples, drop_repeated_prefix, speech_ratio
from meetings.screen import ScreenshotKeeper, compact_screenshots, is_blank, list_shot_files
from meetings.settings import DEFAULTS, load_settings, save_settings
from meetings.speakers import SpeakerTracker, assign_segment_speakers, simple_speaker
from meetings.store import delete_meeting, safe_title, search_meetings
from meetings.thumbs import ensure_thumb, thumb_path
from meetings.transcribe import device_order
from meetings.windows import WindowInfo, _looks_like_meeting


class MeetingHelpersTest(unittest.TestCase):
    def test_resample_and_mix(self):
        tone = np.sin(np.linspace(0, 40, 48000, dtype=np.float32))
        stereo = np.stack([tone, tone * 0.5], axis=1)
        mono = resample_to_16k(stereo, 48000)
        self.assertEqual(mono.ndim, 1)
        self.assertAlmostEqual(len(mono) / 16000, 1.0, places=2)
        mixed = mix_tracks(mono, mono * 0.2)
        self.assertEqual(len(mixed), len(mono))
        self.assertGreater(rms(mixed), 0)

    def test_wav_roundtrip(self):
        samples = np.linspace(-0.2, 0.2, 1600, dtype=np.float32)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "clip.wav"
            write_wav(path, samples)
            loaded, rate = read_wav(path)
            self.assertEqual(rate, 16000)
            self.assertEqual(len(loaded), len(samples))

    def test_blank_and_keeper(self):
        blank = Image.new("RGB", (40, 40), "black")
        busy = Image.new("RGB", (40, 40), "white")
        self.assertTrue(is_blank(blank))
        self.assertFalse(is_blank(busy))
        with tempfile.TemporaryDirectory() as folder:
            keeper = ScreenshotKeeper(Path(folder), started_at=0)
            (Path(folder) / "screenshots").mkdir()
            self.assertIsNone(keeper.consider(blank, "change"))
            first = keeper.consider(busy, "change")
            self.assertIsNotNone(first)
            again = keeper.consider(busy, "change")
            self.assertIsNone(again)
            changed = Image.new("RGB", (40, 40), "navy")
            self.assertIsNotNone(keeper.consider(changed, "change"))
            marked = keeper.bookmark(busy)
            self.assertIsNotNone(marked)
            self.assertTrue(first.path.suffix == ".jpg")
            self.assertLess(first.bytes, 20_000)

    def test_fallback_notes_and_window_hints(self):
        text = fallback_notes(
            {"title": "Standup", "started": "today", "duration_label": "10 min", "window": "Signal"},
            "We agreed to ship on Friday.",
            [{"time": 12, "reason": "bookmark", "file": "0012_bookmark.png"}],
        )
        self.assertIn("Standup", text)
        self.assertIn("Friday", text)
        self.assertIn("Important facts", text)
        self.assertIn("Reusable briefing", text)
        sections = extract_note_sections(text)
        self.assertIn("Friday", sections["facts"])
        self.assertIn("Friday", sections["briefing"])
        window = WindowInfo(1, "Weekly sync | Jitsi Meet", 2, "chrome.exe")
        self.assertTrue(_looks_like_meeting(window))
        youtube = WindowInfo(5, "Talk - YouTube - Google Chrome", 6, "chrome.exe")
        self.assertTrue(_looks_like_meeting(youtube))
        self.assertIn("chrome.exe", youtube.label)
        minimized = WindowInfo(7, "Inbox", 8, "chrome.exe", minimized=True)
        self.assertIn("minimized", minimized.label)
        discord = WindowInfo(3, "Standup", 4, "Discord.exe")
        self.assertTrue(_looks_like_meeting(discord))
        self.assertIsInstance(search_meetings(""), list)
        youtube = safe_title("(467) I Investigated the Teen Peptide Epidemic... - YouTube - Google Chrome")
        self.assertFalse(youtube.endswith(" "))
        self.assertFalse(youtube.endswith("."))
        self.assertNotIn(":", youtube)
        self.assertTrue(youtube)

    def test_transcript_organization(self):
        text = "Hello there. Hello there. Hello there. Can you hear me? Yes."
        self.assertEqual(split_sentences(text)[0], "Hello there.")
        self.assertEqual(split_sentences("Both Dr. Tatum spoke. Yes.")[0], "Both Dr. Tatum spoke.")
        collapsed = collapse_repeats(split_sentences(text))
        self.assertEqual(collapsed[0]["count"], 3)
        organized = organize_transcript(text)
        self.assertIn("×3", organized)
        self.assertIn("Can you hear me?", organized)
        segments = segments_from_text(text, 30)
        self.assertGreaterEqual(len(segments), 2)
        self.assertEqual(segments[0]["start"], 0)
        chapters = build_chapters(
            {
                "segments": segments,
                "shots": [{"time": 1.0, "file": "0001.png"}, {"time": 20.0, "file": "0020.png"}],
            }
        )
        self.assertTrue(chapters)
        self.assertEqual(sum(len(chapter["shots"]) for chapter in chapters), 2)

    def test_delete_meeting_stays_in_library(self):
        with tempfile.TemporaryDirectory() as folder:
            outsider = Path(folder)
            try:
                delete_meeting(outsider)
            except ValueError:
                pass
            else:
                self.fail("delete_meeting should refuse folders outside the library")

    def test_speaker_labels_you_and_remote_voices(self):
        rate = 16000
        t = np.linspace(0, 1.2, int(rate * 1.2), dtype=np.float32)
        you = 0.2 * np.sin(2 * np.pi * 180 * t)
        remote_a = 0.2 * np.sin(2 * np.pi * 420 * t) + 0.08 * np.sin(2 * np.pi * 840 * t)
        remote_b = 0.2 * np.sin(2 * np.pi * 260 * t) + 0.08 * np.sin(2 * np.pi * 1300 * t)
        silence = np.zeros_like(t)
        tracker = SpeakerTracker()
        self.assertEqual(tracker.label(you, silence), "You")
        first = tracker.label(silence, remote_a)
        again = tracker.label(silence, remote_a)
        other = tracker.label(silence, remote_b)
        self.assertEqual(first, "Speaker 1")
        self.assertEqual(again, "Speaker 1")
        self.assertEqual(other, "Speaker 2")
        labeled = assign_segment_speakers(
            [{"start": 0.0, "end": 1.2, "speaker": "", "text": "Hello"}],
            silence,
            remote_a,
        )
        self.assertEqual(labeled[0]["speaker"], "Speaker 1")
        self.assertEqual(simple_speaker(you, silence), "You")
        self.assertEqual(simple_speaker(silence, remote_a), "Meeting")

    def test_settings_and_device_order(self):
        self.assertEqual(device_order(live=True, choice="auto")[0], "NPU")
        self.assertEqual(device_order(live=False, choice="auto")[0], "GPU.0")
        self.assertEqual(device_order(live=True, choice="CPU")[0], "CPU")
        self.assertIn("GPU.0", device_order(live=True, choice="CPU"))
        stored = load_settings()
        for key in DEFAULTS:
            self.assertIn(key, stored)
        save_settings(stored)

    def test_thumbnail_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "shot.png"
            Image.new("RGB", (640, 360), "navy").save(path)
            thumb = ensure_thumb(path)
            self.assertEqual(thumb, thumb_path(path))
            self.assertTrue(thumb.exists())
            self.assertLess(thumb.stat().st_size, path.stat().st_size)
            again = ensure_thumb(path)
            self.assertEqual(again, thumb)

    def test_caption_helpers_and_compact(self):
        previous = "we should see what it tastes like"
        current = "what it tastes like should we try the broth"
        self.assertEqual(drop_repeated_prefix(previous, current), "should we try the broth")
        quiet = np.zeros(16000, dtype=np.float32)
        loud = np.ones(16000, dtype=np.float32) * 0.05
        self.assertLess(speech_ratio(quiet), 0.12)
        self.assertGreater(speech_ratio(loud), 0.8)
        t = np.arange(32000) / 16000
        env = 0.35 + 0.65 * (0.5 * (1 + np.sin(2 * np.pi * 4.2 * t)))
        speech = (env * (0.07 * np.sin(2 * np.pi * 520 * t) + 0.04 * np.sin(2 * np.pi * 1480 * t))).astype(np.float32)
        tone = (0.05 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        self.assertTrue(speech_like(speech))
        self.assertFalse(speech_like(quiet))
        self.assertFalse(speech_like(tone))
        self.assertEqual(clean_caption("我会在你身边", "auto"), "")
        self.assertEqual(clean_caption("Você partiu meu coração", "pt"), "Você partiu meu coração")
        lock = LanguageLock("auto")
        self.assertEqual(lock.observe("zh", "我会在你身边"), "auto")
        lock.observe("pt", "Você partiu meu coração agora")
        self.assertEqual(lock.observe("pt", "Mas meu amor não tem problema"), "pt")
        kept = filter_segments(
            [
                dict(start=0, end=1, text="我会在你身边", speaker=""),
                dict(start=1, end=2, text="做出更好的事情", speaker=""),
                dict(start=24, end=30, text="Você partiu meu coração", speaker=""),
                dict(start=30, end=36, text="Mas meu amor não tem problema", speaker=""),
            ],
            "auto",
        )
        self.assertEqual([row["text"] for row in kept], ["Você partiu meu coração", "Mas meu amor não tem problema"])
        self.assertEqual(
            replace_span(
                ["[00:02] Speaker 1: So I", "[00:12] Speaker 1: later draft"],
                0,
                10,
                ["[00:02] Speaker 2: Você partiu meu coração"],
            ),
            ["[00:02] Speaker 2: Você partiu meu coração", "[00:12] Speaker 1: later draft"],
        )
        chosen = caption_samples(quiet, loud, loud)
        self.assertGreater(float(np.mean(np.abs(chosen))), 0.01)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shots = root / "screenshots"
            shots.mkdir()
            png = shots / "0001_change.png"
            Image.new("RGB", (800, 450), "navy").save(png)
            mapping = compact_screenshots(root)
            self.assertEqual(mapping["0001_change.png"], "0001_change.jpg")
            self.assertFalse(png.exists())
            self.assertEqual(len(list_shot_files(root)), 1)

    def test_mode_profiles_and_ocr(self):
        meeting = profile_for("Meeting", "Weekly sync | Jitsi Meet")
        video = profile_for("Meeting", "Talk - YouTube - Google Chrome")
        lecture = profile_for("Lecture")
        self.assertGreater(meeting["shot_interval"], lecture["shot_interval"])
        self.assertTrue(video["video_like"])
        self.assertGreaterEqual(video["shot_interval"], meeting["shot_interval"])
        image = Image.new("RGB", (320, 80), "white")
        text = read_image_text(image, "en")
        self.assertIsInstance(text, str)

    def test_notes_sections_and_transcript_edit(self):
        sections = extract_note_sections(
            "# Standup\n\n## Summary\nShip Friday.\n\n## Decisions\nUse JPEG.\n\n## Action items\n- Ana: send notes\n\n## Transcript\nHello"
        )
        self.assertIn("Ship Friday.", sections["summary"])
        self.assertIn("Use JPEG.", sections["decisions"])
        self.assertIn("Ana", sections["actions"])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "meeting.json").write_text('{"title": "Standup", "duration_seconds": 12}', encoding="utf-8")
            save_capture_segments(
                root,
                [{"start": 0, "end": 4, "speaker": "Speaker 1", "text": "Hello there."}],
            )
            rename_speaker(root, "Speaker 1", "Ana")
            from meetings.store import read_text

            saved = read_text(root / "transcript.txt")
            self.assertIn("Ana:", saved)

    def test_dense_screenshot_prune(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shots = root / "screenshots"
            shots.mkdir()
            records = []
            for index in range(12):
                name = f"{index:04d}_change.jpg"
                Image.new("RGB", (80, 45), (20 + index, 40, 80)).save(shots / name, "JPEG")
                records.append({"time": float(index * 2), "reason": "change", "file": name})
            (root / "meeting.json").write_text(
                '{"mode": "Meeting", "title": "Talk - YouTube", "window": "Talk - YouTube", "duration_seconds": 24, "screenshots": '
                + __import__("json").dumps(records)
                + "}",
                encoding="utf-8",
            )
            removed = prune_dense_shots(root, "Meeting", "Talk - YouTube")
            self.assertGreater(removed, 0)
            kept = list((shots).glob("*.jpg"))
            self.assertLess(len(kept), 12)

    def test_live_moment_actions(self):
        lines = [
            "[00:10] Speaker 1: How was your weekend?",
            "[00:40] Speaker 1: The launch date is 12 March and Ana owns the brief.",
        ]
        self.assertEqual(recent_caption_lines(lines, 1), [lines[-1]])
        cleaned = clean_caption_text(lines)
        self.assertIn("12 March", cleaned)
        prompt = local_action_text("prompt", lines)
        self.assertIn("source material", prompt)
        self.assertIn("Ana owns the brief", prompt)
        remembered = local_action_text("remember", lines, "0012_bookmark.jpg")
        self.assertIn("Saved for later.", remembered)
        self.assertIn("0012_bookmark.jpg", remembered)
        captions = local_action_text("captions", lines)
        self.assertIn("How was your weekend?", captions)
        mixed = extract_note_sections(
            "# Call\n\n## Summary\nProject date is Friday.\n\n## Important facts\nLaunch Friday.\n\n## Personal or side talk\nWeekend chat.\n\n## Marked moments\n- keep this\n\n## Transcript\nHello"
        )
        self.assertIn("Launch Friday.", mixed["facts"])
        self.assertIn("Weekend chat.", mixed["personal"])
        self.assertNotIn("keep this", mixed["personal"])

    def test_benchmark_recommendation_and_sources(self):
        choice = recommend_devices(
            {"NPU": 0.55, "GPU.0": 0.40, "CPU": 2.4},
            {"GPU.0": 1.2, "NPU": 2.1, "CPU": 8.0},
        )
        self.assertEqual(choice["live"], "NPU")
        self.assertEqual(choice["final"], "GPU.0")
        stored = load_settings()
        self.assertIn("capture_mic", stored)
        self.assertIn("capture_app", stored)
        self.assertIn("capture_screen", stored)
        self.assertIn("live_ai", stored)

    def test_live_mind_scopes_and_topics(self):
        lines = [
            "[00:04] You: How was your weekend?",
            "[00:08] Speaker 1: Pretty quiet, just stayed home.",
            "[00:22] Speaker 1: Anyway, the launch date is 12 March and Ana owns the brief.",
            "[00:28] You: Need to send the budget on Friday.",
            "[00:50] Speaker 1: Another thing, the website copy is still missing the pricing page.",
            "[1 min 4 s] You: Please keep Friday as the send date.",
        ]
        thoughts = build_thoughts(lines)
        self.assertEqual(thoughts[-1]["start"], 64)
        self.assertGreaterEqual(len(thoughts), 3)
        self.assertTrue(thoughts[0]["beats"])
        topics = build_topics(thoughts)
        self.assertGreaterEqual(len(topics), 2)
        mind = LiveMind()
        state = mind.ingest(lines)
        thought = render_scope(state, "thought", "organized")
        topic = render_scope(state, "topic", "organized")
        whole = render_scope(state, "whole", "organized")
        brief = render_scope(state, "whole", "brief")
        detailed = render_scope(state, "topic", "detailed", 0)
        self.assertIn("Friday", thought)
        self.assertIn("website copy", topic + whole)
        self.assertIn("12 March", whole)
        self.assertTrue(brief)
        self.assertIn("[00:04]", detailed)
        self.assertIn("Ana owns the brief", render_scope(state, "topic", "brief", 1) + whole)
        self.assertIn("pricing page", whole)

    def test_speech_language_ocr_and_vault(self):
        from meetings.ocr import content_region, ocr_language
        from meetings.vad import has_speech
        from meetings.vault import read_text, write_text
        from meetings.history import startup_recovery
        from meetings import store

        self.assertEqual(ocr_language("pt"), "pt")
        self.assertEqual(ocr_language("auto"), "en")
        image = Image.new("RGB", (400, 200), "white")
        cropped = content_region(image, True)
        self.assertLess(cropped.size[0], image.size[0])
        self.assertFalse(has_speech(np.zeros(16000, dtype=np.float32)))
        video = profile_for("Meeting", "Talk - YouTube - Google Chrome")
        self.assertEqual(video["max_speakers"], profile_for("Meeting")["max_speakers"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "transcript.txt"
            write_text(path, "Protected transcript")
            self.assertEqual(read_text(path), "Protected transcript")
            self.assertNotEqual(path.read_bytes()[:8], b"Protecte")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            captures = root / "captures"
            meeting = captures / "interrupted"
            meeting.mkdir(parents=True)
            (meeting / "screenshots").mkdir()
            store.write_json(
                meeting / "meeting.json",
                {"schema": 2, "state": "recording", "keep_audio": False, "live_captions": ["[00:01] Speaker 1: Keep this line."]},
            )
            with unittest.mock.patch.object(store, "MEETINGS_DIR", captures):
                messages = startup_recovery()
            self.assertTrue(any("partial transcript" in message.lower() for message in messages))
            self.assertIn("Keep this line.", store.read_text(meeting / "transcript.txt"))

    def test_preview_frame_downscales(self):
        image = Image.new("RGB", (1920, 1080), "white")
        frame = preview_frame(image, 640)
        self.assertLessEqual(max(frame.size), 640)
        self.assertEqual(image.size, (1920, 1080))


if __name__ == "__main__":
    unittest.main()
