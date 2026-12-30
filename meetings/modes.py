from __future__ import annotations

MODE_PROFILES = {
    "Meeting": {
        "shot_interval": 8.0,
        "video_interval": 12.0,
        "shot_loop": 2.0,
        "hash_distance": 14,
        "mean_delta": 9.0,
        "video_mean_delta": 16.0,
        "notes": "meeting",
        "max_speakers": 4,
        "split_score": 0.70,
        "min_split_seconds": 1.2,
        "keep_ui_changes": True,
    },
    "Interview": {
        "shot_interval": 10.0,
        "video_interval": 14.0,
        "shot_loop": 2.0,
        "hash_distance": 16,
        "mean_delta": 10.0,
        "video_mean_delta": 18.0,
        "notes": "interview",
        "max_speakers": 3,
        "split_score": 0.68,
        "min_split_seconds": 1.4,
        "keep_ui_changes": True,
    },
    "Lecture": {
        "shot_interval": 4.0,
        "video_interval": 10.0,
        "shot_loop": 1.5,
        "hash_distance": 12,
        "mean_delta": 8.0,
        "video_mean_delta": 14.0,
        "notes": "lecture",
        "max_speakers": 2,
        "split_score": 0.62,
        "min_split_seconds": 1.8,
        "keep_ui_changes": True,
    },
    "Voice note": {
        "shot_interval": 0.0,
        "video_interval": 0.0,
        "shot_loop": 2.0,
        "hash_distance": 12,
        "mean_delta": 8.0,
        "video_mean_delta": 16.0,
        "notes": "voice",
        "max_speakers": 1,
        "split_score": 0.60,
        "min_split_seconds": 2.0,
        "keep_ui_changes": False,
    },
    "Screen review": {
        "shot_interval": 2.0,
        "video_interval": 6.0,
        "shot_loop": 1.2,
        "hash_distance": 10,
        "mean_delta": 7.0,
        "video_mean_delta": 14.0,
        "notes": "screen",
        "max_speakers": 2,
        "split_score": 0.66,
        "min_split_seconds": 1.4,
        "keep_ui_changes": True,
    },
}


def profile_for(mode: str | None, window_title: str = "") -> dict:
    profile = dict(MODE_PROFILES.get(mode or "Meeting") or MODE_PROFILES["Meeting"])
    title = (window_title or "").lower()
    if any(token in title for token in ("youtube", "vimeo", "netflix", "twitch")):
        profile["video_like"] = True
        profile["shot_interval"] = max(float(profile["shot_interval"]), float(profile["video_interval"]))
        # Video sites can carry multi-person interviews and panel discussions.
        profile["split_score"] = min(float(profile["split_score"]), 0.64)
        profile["notes"] = "lecture" if profile["notes"] == "meeting" else profile["notes"]
    else:
        profile["video_like"] = False
    profile["mode"] = mode or "Meeting"
    return profile


def notes_kind(mode: str | None, window_title: str = "") -> str:
    return str(profile_for(mode, window_title).get("notes") or "meeting")
