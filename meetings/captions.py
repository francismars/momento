from __future__ import annotations

import re
from collections import Counter

import numpy as np

from meetings.audio import TARGET_RATE, rms

LATIN_LANGS = {
    "en", "pt", "es", "fr", "de", "it", "nl", "ro", "ca", "gl", "sv", "no", "da",
    "fi", "pl", "cs", "sk", "hu", "tr", "id", "ms", "vi", "tl", "sw",
}
CJK_LANGS = {"zh", "ja", "ko", "yue"}
NON_LATIN_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0400-\u04ff\u0600-\u06ff]")
LATIN_RE = re.compile(r"[A-Za-zÀ-ÿ]")
WORD_RE = re.compile(r"[A-Za-zÀ-ÿ0-9']{2,}")
CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
LOOP_RE = re.compile(r"\s+")


def normalize_language(language: str | None) -> str:
    text = str(language or "").strip().lower()
    if text.startswith("<|") and text.endswith("|>"):
        text = text[2:-2]
    if text in {"", "auto", "none"}:
        return "auto"
    return text.split("-", 1)[0]


def script_counts(text: str) -> tuple[int, int, int]:
    latin = cjk = other = 0
    for char in text or "":
        if not char.isalpha():
            continue
        if LATIN_RE.fullmatch(char):
            latin += 1
        elif NON_LATIN_RE.fullmatch(char):
            cjk += 1
        else:
            other += 1
    return latin, cjk, other


def majority_script(text: str) -> str:
    latin, cjk, other = script_counts(text)
    total = latin + cjk + other
    if total < 2:
        return "unknown"
    if cjk / total >= 0.45:
        return "cjk"
    if latin / total >= 0.55:
        return "latin"
    if other / total >= 0.45:
        return "other"
    return "mixed"


def unexpected_script(text: str, language: str | None) -> bool:
    lang = normalize_language(language)
    script = majority_script(text)
    if script in {"unknown", "mixed"}:
        return False
    if lang in LATIN_LANGS or lang == "auto":
        return script != "latin"
    if lang in CJK_LANGS:
        return script == "latin" and script_counts(text)[0] >= 8
    return False


def token_count(text: str) -> int:
    latin = WORD_RE.findall(text or "")
    cjk = CJK_CHAR_RE.findall(text or "")
    return len(latin) + (len(cjk) // 2)


def looping_text(text: str, previous: list[str] | None = None) -> bool:
    cleaned = LOOP_RE.sub(" ", (text or "").strip())
    if not cleaned:
        return False
    words = cleaned.split()
    if len(words) >= 6 and len(set(word.casefold() for word in words)) <= 2:
        return True
    recent = [LOOP_RE.sub(" ", item.strip()).casefold() for item in (previous or []) if item.strip()]
    if recent.count(cleaned.casefold()) >= 2:
        return True
    return False


def clean_caption(text: str, language: str | None, previous: list[str] | None = None) -> str:
    cleaned = LOOP_RE.sub(" ", (text or "").strip())
    if not cleaned:
        return ""
    if unexpected_script(cleaned, language) or looping_text(cleaned, previous):
        return ""
    return cleaned


def _speech_like_clip(clip: np.ndarray, rate: int) -> bool:
    if clip.size < rate // 2 or rms(clip) < 0.006:
        return False
    window = clip * np.hanning(clip.size)
    spectrum = np.abs(np.fft.rfft(window)) ** 2
    freqs = np.fft.rfftfreq(clip.size, 1.0 / rate)
    total = float(spectrum.sum()) + 1e-12
    speech_band = float(spectrum[(freqs >= 280) & (freqs <= 3600)].sum()) / total
    low = float(spectrum[freqs < 140].sum()) / total
    high = float(spectrum[freqs > 5000].sum()) / total
    signs = np.signbit(clip)
    zcr = float(np.mean(signs[1:] != signs[:-1])) if clip.size > 1 else 0.0
    frame = max(1, rate // 50)
    envelope = np.array(
        [rms(clip[start : start + frame]) for start in range(0, clip.size - frame + 1, frame)],
        dtype=np.float32,
    )
    if envelope.size < 8:
        return False
    modulation = float(envelope.std() / (float(envelope.mean()) + 1e-9))
    centered = envelope - float(envelope.mean())
    env_spec = np.abs(np.fft.rfft(centered * np.hanning(centered.size))) ** 2
    env_freqs = np.fft.rfftfreq(centered.size, frame / rate)
    env_total = float(env_spec.sum()) + 1e-12
    syllable = float(env_spec[(env_freqs >= 2.0) & (env_freqs <= 8.5)].sum()) / env_total
    return (
        speech_band >= 0.42
        and low <= 0.58
        and high <= 0.28
        and 0.015 <= zcr <= 0.28
        and modulation >= 0.16
        and (syllable >= 0.12 or modulation >= 0.35)
    )


def speech_like(samples: np.ndarray, rate: int = TARGET_RATE) -> bool:
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if audio.size < rate // 2 or rms(audio) < 0.006:
        return False
    if audio.size <= rate * 3:
        return _speech_like_clip(audio, rate)
    window = rate * 2
    hop = rate
    for start in range(0, audio.size - rate // 2, hop):
        if _speech_like_clip(audio[start : start + window], rate):
            return True
    return False


class LanguageLock:
    def __init__(self, requested: str | None = "auto") -> None:
        self.requested = normalize_language(requested)
        self.pinned = None if self.requested == "auto" else self.requested
        self._votes: Counter[str] = Counter()
        self._seen: list[str] = []

    def current(self) -> str:
        return self.pinned or self.requested

    def observe(self, detected: str | None, text: str) -> str:
        if self.pinned:
            return self.pinned
        lang = normalize_language(detected)
        cleaned = clean_caption(text, lang if lang != "auto" else "auto", self._seen)
        if lang in CJK_LANGS:
            cleaned = LOOP_RE.sub(" ", (text or "").strip())
            if looping_text(cleaned, self._seen):
                return self.current()
        if not cleaned or lang == "auto" or token_count(cleaned) < 4:
            return self.current()
        if unexpected_script(cleaned, lang):
            return self.current()
        if lang in CJK_LANGS and looping_text(cleaned, self._seen):
            return self.current()
        self._votes[lang] += 1
        self._seen.append(cleaned)
        self._seen = self._seen[-6:]
        if self._votes[lang] >= 2:
            self.pinned = lang
        return self.current()


def filter_segments(segments: list[dict], language: str | None) -> list[dict]:
    lang = normalize_language(language)
    kept: list[dict] = []
    previous: list[str] = []
    latin_votes = 0
    other_votes = 0
    for row in segments:
        script = majority_script(row.get("text") or "")
        if script == "latin":
            latin_votes += 1
        elif script in {"cjk", "other"}:
            other_votes += 1
    if lang == "auto" and latin_votes >= 2 and latin_votes > other_votes:
        lang = "en"
    elif lang == "auto" and other_votes >= 2 and other_votes > latin_votes:
        lang = "zh"
    for row in segments:
        text = clean_caption(row.get("text") or "", lang, previous)
        if not text:
            continue
        item = dict(row)
        item["text"] = text
        kept.append(item)
        previous.append(text)
    return kept


def line_time(line: str) -> int:
    match = re.match(r"^\[(\d+):(\d+)\]", str(line or "").strip())
    if not match:
        return 0
    return int(match.group(1)) * 60 + int(match.group(2))


def trim_overlap(previous, current):
    """Only collapse overlap at a decoder boundary, preserving punctuation."""
    left, right = previous.split(), current.split()
    def tokens(words):
        return [re.sub(r"[^\w']", "", w.casefold()) for w in words]
    for count in range(min(14,len(left),len(right)),1,-1):
        if tokens(left[-count:]) == tokens(right[:count]):
            return " ".join(right[count:])
    return current


def safe_revision(drafts, corrected):
    if not drafts:
        return corrected
    old = " ".join(line.partition(": ")[2] for line in drafts)
    new = " ".join(line.partition(": ")[2] for line in corrected)
    if len(new.split()) < .55*len(old.split()):
        return drafts
    # Avoid rewriting a clear draft into an unrelated sentence or changing its polarity.
    if len(old.split())>=6:
        words = set(WORD_RE.findall(old.casefold()))
        updated = set(WORD_RE.findall(new.casefold()))
        if len(words & updated) < .3*len(words):
            return drafts
    def critical(text):
        value = text.casefold().replace("’", "'")
        polarity = re.findall(r"\b(?:no|not|never|cannot|não|nunca|sem|without|\w+n't)\b",value)
        numbers = re.findall(r"[-+]?\d+(?:[.,:]\d+)*%?",value)
        return polarity,numbers
    if critical(old) != critical(new):
        return drafts
    return corrected


def replace_span(lines: list[str], start: float, end: float, replacement: list[str]) -> list[str]:
    kept = [line for line in lines if not (start <= line_time(line) < end)]
    drafts = [line for line in lines if start <= line_time(line) < end]
    updated = safe_revision(drafts,[line for line in replacement if line.strip()])
    merged = sorted(kept + updated,key=line_time)
    result = []
    for line in merged:
        before, _, text = line.partition(": ")
        if result and start <= line_time(line) < end and line_time(line)-line_time(result[-1])<=6:
            prev, _, previous = result[-1].partition(": ")
            if prev.partition("] ")[2]==before.partition("] ")[2]:
                text = trim_overlap(previous,text)
                if not text:
                    continue
                line = before+": "+text
        result.append(line)
    return result

def vocabulary(text):
    pairs={}
    for line in text.splitlines():
        if not line.strip():
            continue
        left,sep,right=line.partition("=")
        left,right=left.strip(),right.strip()
        if not sep or not left or not right or max(len(left),len(right))>80 or len(pairs)>=100:
            raise ValueError("Use up to 100 lines of heard phrase = correct spelling, 80 characters per side.")
        pairs[left.casefold()]=right
    return pairs


def apply_vocabulary(rows,text):
    pairs=vocabulary(text)
    if pairs:
        choices="|".join(re.escape(k) for k in sorted(pairs,key=len,reverse=True))
        pattern=re.compile(r"(?<!\w)(?:"+choices+r")(?!\w)",re.I)
        for row in rows:
            old=row["text"]
            updated=pattern.sub(lambda m:pairs.get(m[0].casefold(),m[0]),old)
            if updated!=old:
                row["original_text"]=old
                row["text"]=updated
    return rows
