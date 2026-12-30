from __future__ import annotations

from pathlib import Path

from PIL import Image


OCR_LANGS = {
    "pt": "pt",
    "en": "en",
    "es": "es",
    "fr": "fr",
    "de": "de",
    "it": "it",
    "nl": "nl",
    "zh": "zh-Hans",
    "ja": "ja",
    "ko": "ko",
}


def ocr_language(language: str | None) -> str:
    from meetings.captions import normalize_language

    lang = normalize_language(language)
    if lang == "auto":
        return "en"
    return OCR_LANGS.get(lang, "en")


def content_region(image: Image.Image, video_like: bool = False) -> Image.Image:
    if not video_like:
        return image
    width, height = image.size
    left, top = 0, int(0.12 * height)
    right, bottom = max(1, int(0.78 * width)), height
    if right - left < 40 or bottom - top < 40:
        return image
    return image.crop((left, top, right, bottom))


def read_image_text(
    image: Image.Image | Path | str,
    language: str | None = "en",
    video_like: bool = False,
) -> str:
    try:
        import winocr
    except Exception:
        return ""
    try:
        if isinstance(image, (str, Path)):
            from meetings.vault import open_image

            with open_image(Path(image)) as opened:
                frame = opened.convert("RGB")
        else:
            frame = image.convert("RGB")
        frame = content_region(frame, video_like)
        if max(frame.size) > 1920:
            frame = frame.copy()
            frame.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
        result = winocr.recognize_pil_sync(frame, lang=ocr_language(language))
        if isinstance(result, dict):
            text = str(result.get("text") or "")
        else:
            text = str(getattr(result, "text", "") or "")
        return " ".join(text.split())
    except Exception:
        if ocr_language(language) != "en":
            return read_image_text(image, "en")
        return ""


def ocr_shot_files(
    folder: Path,
    shots: list[dict],
    language: str | None = "en",
    video_like: bool = False,
) -> list[dict]:
    updated = []
    for shot in shots:
        row = dict(shot)
        name = row.get("file") or ""
        path = folder / "screenshots" / name
        if name and path.exists() and not row.get("ocr"):
            row["ocr"] = read_image_text(path, language, video_like=video_like)
        updated.append(row)
    return updated


def ocr_status() -> str:
    try:
        import winocr  # noqa: F401
    except Exception as exc:
        return f"Windows OCR is unavailable ({exc})."
    from PIL import ImageDraw, ImageFont
    sample = Image.new("RGB", (460, 110), "white")
    ImageDraw.Draw(sample).text((24, 20), "Momento 123", fill="black", font=ImageFont.load_default(size=48))
    text = read_image_text(sample, "en")
    if "123" in text:
        return f"Windows OCR is ready. Sample read: {text}"
    return "OCR test failed. Check the Windows language pack."
