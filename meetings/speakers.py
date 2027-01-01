from __future__ import annotations

import numpy as np

from meetings.audio import TARGET_RATE, rms


def label_speaker(mic: np.ndarray, meeting: np.ndarray, tracker: "SpeakerTracker | None" = None) -> str:
    tracker = tracker or SpeakerTracker()
    return tracker.label(mic, meeting)


def simple_speaker(mic: np.ndarray, meeting: np.ndarray) -> str:
    mic_level = rms(mic)
    meet_level = rms(meeting)
    if mic_level < 0.006 and meet_level < 0.006:
        return "Silence"
    if mic_level > meet_level * 1.35:
        return "You"
    if meet_level > mic_level * 1.35:
        return "Meeting"
    return "You and meeting"


class SpeakerTracker:
    def __init__(
        self,
        max_speakers: int = 4,
        split_score: float = 0.74,
        min_split_seconds: float = 1.0,
        narrator: bool = False,
    ) -> None:
        self._centroids: list[np.ndarray] = []
        self._counts: list[int] = []
        self.max_speakers = max(1, int(max_speakers))
        self.split_score = float(split_score)
        self.min_split_samples = int(max(0.6, float(min_split_seconds)) * TARGET_RATE)
        self.narrator = bool(narrator)
        self.net = None
        self.templates = {}
        self.last = 0
        self.candidate = None

    @classmethod
    def for_capture(cls, mode: str = "Meeting", window_title: str = "", mic_quiet: bool = False) -> "SpeakerTracker":
        from meetings.modes import profile_for

        profile = profile_for(mode, window_title)
        narrator = bool(profile.get("video_like")) or mode in {"Lecture", "Screen review"} or mic_quiet
        max_speakers = int(profile.get("max_speakers") or 4)
        if narrator and mode in {"Lecture","Screen review"}:
            max_speakers = min(max_speakers, 2)
        tracker = cls(
            max_speakers=max_speakers,
            split_score=float(profile.get("split_score") or 0.74),
            min_split_seconds=float(profile.get("min_split_seconds") or 1.0),
            narrator=narrator,
        )

        from .voices import model
        tracker.net = model()
        return tracker

    def label(self, mic: np.ndarray, meeting: np.ndarray) -> str:
        mic_level = rms(mic)
        meet_level = rms(meeting)
        if max(mic_level,meet_level)<.006:
            from .vad import has_speech
            if not has_speech(meeting if meet_level>=mic_level else mic):
                return "Silence"
            if meet_level > mic_level*1.35:
                from .vad import lift_quiet
                meeting = lift_quiet(meeting)
                meet_level = rms(meeting)
        if mic_level > meet_level * 1.35:
            return "You"
        remote = self._remote_label(meeting) if meet_level >= 0.006 else ""
        if self.templates and self.net is not None and remote.startswith("Speaker "):
            from .profiles import match
            index = int(remote.split()[-1])-1
            if index < len(self._counts) and self._counts[index] >= 2:
                name = match(self._centroids[index], self.templates)
                if name:
                    remote += f" ({name}?)"
        if meet_level > mic_level * 1.35:
            return remote or "Other person"
        if remote:
            return f"You and {remote}"
        return "You and other person"

    def label_range(self, mic: np.ndarray, meeting: np.ndarray, start: int, end: int) -> str:
        votes: dict[str, int] = {}
        step = 3 * TARGET_RATE
        cursor = max(0, start)
        limit = max(cursor, end)
        while cursor < limit:
            piece_end = min(limit, cursor + step)
            label = self.label(_slice(mic, cursor, piece_end), _slice(meeting, cursor, piece_end))
            if label != "Silence":
                votes[label] = votes.get(label, 0) + piece_end - cursor
            cursor = piece_end
        if not votes:
            return self.label(_slice(mic, start, end), _slice(meeting, start, end))
        return max(votes, key=votes.get)

    def _remote_label(self, samples: np.ndarray) -> str:
        if self.max_speakers == 1:
            return "Speaker 1"
        if self.net is not None:
            from .voices import embed
            if samples.size < TARGET_RATE * .85:
                return f"Speaker {self.last + 1}"
            try:
                vector = embed(self.net, samples)
                if hasattr(self,"observations"):
                    self.observations.append(vector)
            except Exception:
                return f"Speaker {self.last + 1}"
            if not self._centroids:
                self._centroids.append(vector)
                self._counts.append(1)
                return "Speaker 1"
            scores = np.array([v @ vector for v in self._centroids])
            best = int(scores.argmax())
            # Require a second matching observation for ambiguous splits.
            if scores[best] < (.33 if self.narrator else .39):
                confirmed = self.candidate is not None and self.candidate @ vector > .45
                if len(scores) >= self.max_speakers:
                    # Do not train on uncertain speech. Prefer a distinct match over recency.
                    self.candidate = None
                    if scores[best] >= .30 and np.count_nonzero(scores >= scores[best]-.12)==1:
                        self.last = best
                    return f"Speaker {self.last + 1}"
                if (not confirmed and
                        (samples.size < 2 * TARGET_RATE or scores[best] > .18)):
                    self.candidate = vector
                    return f"Speaker {self.last + 1}"
                best = len(scores)
                self._centroids.append(vector)
                self._counts.append(1)
            elif scores[best] > .5:
                updated = self._centroids[best] * min(12, self._counts[best]) + vector
                self._centroids[best] = updated / np.linalg.norm(updated)
                self._counts[best] += 1
            self.candidate = None
            self.last = best
            return f"Speaker {best + 1}"
        embedding = voice_embedding(samples)
        if embedding is None:
            return "Speaker 1" if self._centroids else "Other person"
        if not self._centroids:
            self._centroids.append(embedding)
            self._counts.append(1)
            return "Speaker 1"
        scores = [float(np.dot(embedding, centroid)) for centroid in self._centroids]
        best = int(np.argmax(scores))
        # Crude local embeddings drift, so prefer an existing speaker unless the voice is clearly different.
        if (
            scores[best] >= self.split_score
            or len(self._centroids) >= self.max_speakers
            or samples.size < self.min_split_samples
            or (self.narrator and scores[best] >= self.split_score - 0.08)
        ):
            count = self._counts[best]
            updated = (self._centroids[best] * count + embedding) / (count + 1)
            norm = float(np.linalg.norm(updated)) or 1.0
            self._centroids[best] = updated / norm
            self._counts[best] = count + 1
            return f"Speaker {best + 1}"
        self._centroids.append(embedding)
        self._counts.append(1)
        return f"Speaker {len(self._centroids)}"


def voice_embedding(samples: np.ndarray) -> np.ndarray | None:
    if samples.size < TARGET_RATE // 4 or rms(samples) < 0.006:
        return None
    audio = samples.astype(np.float32, copy=False)
    audio = audio - 0.97 * np.concatenate(([0.0], audio[:-1]))
    frame = 512
    hop = 256
    if audio.size < frame:
        return None
    window = np.hanning(frame).astype(np.float32)
    spectra = []
    for start in range(0, audio.size - frame + 1, hop):
        piece = audio[start : start + frame] * window
        if rms(piece) < 0.008:
            continue
        spectra.append(np.abs(np.fft.rfft(piece)))
    if len(spectra) < 3:
        return None
    mean = np.mean(np.stack(spectra), axis=0)
    bands = np.array([band.mean() for band in np.array_split(np.log1p(mean), 32)], dtype=np.float32)
    delta = np.diff(bands, prepend=bands[0])
    features = np.concatenate([bands, delta]).astype(np.float32)
    features -= float(features.mean())
    norm = float(np.linalg.norm(features)) or 1.0
    return features / norm


def label_import(path, segments):
    import wave
    tracker = SpeakerTracker.for_capture()
    rows = []
    with wave.open(str(path)) as stream:
        for row in segments:
            start = max(0, int(row["start"] * TARGET_RATE))
            stream.setpos(min(start, stream.getnframes()))
            frames = max(0, int(row["end"] * TARGET_RATE) - start)
            x = np.frombuffer(stream.readframes(frames), dtype="<i2").astype("f") / 32768
            label = tracker.label_range(np.zeros_like(x), x, 0, len(x)) if x.size else ""
            rows.append(dict(row, speaker=label if label != "Silence" else ""))
    return rows


def label_wav_segments(folder, segments, meta, templates=None):
    """Read only one turn per track, even for long recordings."""
    import wave
    tracker = SpeakerTracker.for_capture(meta.get("mode", "Meeting"), meta.get("window", ""))
    tracker.templates = templates or {}
    from .companion import configure
    configure(tracker, meta)
    observations=[]
    labeled = []
    with wave.open(str(folder / "microphone.wav")) as mic, wave.open(str(folder / "meeting.wav")) as app:
        for segment in segments:
            start = max(0, int(segment["start"] * TARGET_RATE))
            end = max(start + TARGET_RATE // 2, int(segment.get("end", 0) * TARGET_RATE))
            tracks = []
            for stream in (mic, app):
                stream.setpos(min(start, stream.getnframes()))
                tracks.append(np.frombuffer(stream.readframes(end - start), dtype="<i2").astype(np.float32)/32768)
            tracker.observations=[]
            observations.append(tracker.observations)
            label = (tracker.label_range(*tracks, 0, end - start) if meta.get("speaker_labels", True)
                     else simple_speaker(*tracks))
            labeled.append(dict(segment, speaker=label if label != "Silence" else "Unknown"))
    return refine_turns(labeled,observations,tracker._centroids)


def assign_segment_speakers(
    segments: list[dict],
    mic: np.ndarray,
    meeting: np.ndarray,
    tracker: SpeakerTracker | None = None,
) -> list[dict]:
    tracker = tracker or SpeakerTracker()
    labeled = []
    for segment in segments:
        start = int(float(segment.get("start") or 0.0) * TARGET_RATE)
        end = int(float(segment.get("end") or segment.get("start") or 0.0) * TARGET_RATE)
        row = dict(segment)
        row["speaker"] = tracker.label_range(mic, meeting, start, max(end, start + TARGET_RATE // 2))
        labeled.append(row)
    return labeled


def _slice(samples: np.ndarray, start: int, end: int) -> np.ndarray:
    if samples.size == 0:
        return np.zeros(0, dtype=np.float32)
    start = max(0, min(start, samples.size))
    end = max(start, min(end, samples.size))
    return samples[start:end]

def refine_turns(rows, observations, centroids):
    """Revisit early, ambiguous turns using final clusters without retaining voice samples."""
    for row,vectors in zip(rows,observations):
        label=row.get("speaker","")
        if label.startswith("You and ") or label=="Unknown":
            row["review_voice"]=True
        if not vectors or not label.startswith("Speaker ") or not label[8:].isdigit() or len(centroids)<2:
            continue
        scores=np.asarray(vectors)@np.asarray(centroids).T
        best=np.argmax(scores,axis=1)
        if len(set(best))>1:
            row["review_voice"]=True
            continue
        k=int(best[0])
        means=scores.mean(axis=0)
        if means[k]<.52 or means[k]-max(np.delete(means,k))<.16:
            row["review_voice"]=True
        elif label!=f"Speaker {k+1}":
            row["original_speaker"]=label
            row["speaker"]=f"Speaker {k+1}"
    return rows
