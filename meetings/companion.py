"""Capture decisions and corrections. No device or network access."""
from bisect import bisect_right
import re
from .timeline import parse_live_lines


def suggest(title, exe="", mic_only=False):
    if mic_only:
        return "Voice note"
    text = (title+" "+exe).casefold()
    for mode, cues in [
        ("Interview", ("interview", "podcast", "entrevista", "fireside chat")),
        ("Meeting", ("zoom", "teams", "meet.google", "google meet", "discord", "jitsi", "signal")),
        ("Screen review", ("tutorial", "how to ", "walkthrough", "demo ", "visual studio", "code.exe", "figma")),
        ("Lecture", ("lecture", "course", "webinar", "youtube", "vimeo", "classroom", "aula")),
    ]:
        if any(cue in text for cue in cues):
            return mode
    return "Meeting"


def configure(tracker, options):
    limit = 1 if options.get("single_voice") else options.get("expected_speakers")
    if type(limit) is int and 1 <= limit <= 8:
        tracker.max_speakers = limit
        tracker.narrator = limit == 1


def renamed(lines, names):
    if not names:
        return list(lines)
    def replace(match):
        return match[1]+names.get(match[2], match[2])+": "
    return [re.sub(r"^(\[[0-9:]+\] )([^:]+): ", replace, s, count=1) for s in lines]


def carry_names(rows, raw_lines, names):
    # The offline clustering starts from scratch. Match corrected time spans,
    # never assume that the same cluster ID denotes the same voice on both passes.
    turns = parse_live_lines("\n".join(raw_lines))
    starts = [t["start"] for t in turns]
    for row in rows:
        at = (row["start"]+row.get("end",row["start"]))/2
        i = bisect_right(starts,at)-1
        if i >= 0 and at-starts[i] <= 6 and turns[i]["speaker"] in names:
            row["speaker"] = names[turns[i]["speaker"]]
            row["corrected_live"] = True


def health(session, warning, peak, quiet_seconds):
    if session.paused:
        return "Paused", False
    if warning:
        return warning, True
    if quiet_seconds >= 8:
        return "Quiet for 8+ seconds · check audio sources", True
    if peak >= .99:
        return "High input level · check volume", True
    if not session.options.get("live_captions",True):
        return "Recording · captions off", False
    lag = int(session._pending_live_samples()/16000)
    if lag >= 8:
        return f"Captions {lag}s behind · close other AI workloads", True
    if not session.live_lines:
        return "Listening for speech", False
    return ("Draft captions · check names and numbers" if session._draft_lines
            else "Captions reviewed by the second pass"), False
