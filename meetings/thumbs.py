from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image

THUMB_WIDTH = 320


def thumb_path(path: Path) -> Path:
    return path.parent / ".thumbs" / f"{path.stem}.jpg"


def ensure_thumb(path: Path, width: int = THUMB_WIDTH) -> Path:
    dest = thumb_path(path)
    if dest.exists() and dest.stat().st_mtime >= path.stat().st_mtime:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    from meetings.vault import open_image, write_bytes

    with open_image(path) as image:
        preview = image.convert("RGB")
        preview.thumbnail((width, max(1, int(width * 9 / 16))))
        data=BytesIO()
        preview.save(data, "JPEG", quality=76, optimize=True)
    write_bytes(dest, data.getvalue())
    return dest


def ensure_thumbs(paths: list[Path]) -> list[Path]:
    return [ensure_thumb(path) for path in paths if path.exists()]
